import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from html import unescape

import requests

from collector.common import (
    canonicalize_url,
    has_banned_content,
    is_blocked_url,
    make_post,
    passes_relevance_gate,
    strip_html,
    trim_snippet,
)

logger = logging.getLogger(__name__)

USER_AGENT = "CommunityDataCollector/1.0 (https://github.com/moinwp/community-data-collecting)"
SUBREDDITS_CACHE_PATH = "cache/tiers-subreddits.csv"
MAX_ITEMS_PER_SUB = 5
REQUEST_DELAY = 3


def collect(rules, keywords, subreddits):
    platform_rules = rules.get("reddit", {})
    posts = []
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": []}

    if not subreddits:
        logger.warning("No subreddits configured, skipping Reddit")
        report["errors"].append("No subreddits configured")
        return posts, report

    for i, sub in enumerate(subreddits):
        if i > 0:
            time.sleep(REQUEST_DELAY)

        name = sub["name"]
        try:
            items = _fetch_rss(name)
        except _RedditBlocked as e:
            logger.warning("Reddit returned %s for r/%s, skipping Reddit entirely", e.status, name)
            report["errors"].append(f"Reddit returned HTTP {e.status}, skipped")
            return posts, report
        except Exception as e:
            logger.warning("Failed to fetch r/%s RSS: %s", name, e)
            report["errors"].append(f"r/{name}: {e}")
            continue

        report["fetched"] += len(items)

        for item in items:
            reason = _filter_item(item, keywords, platform_rules)
            if reason:
                report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
                continue

            post = _to_post(item, keywords)
            if post:
                posts.append(post)
                report["kept"] += 1

    return posts, report


class _RedditBlocked(Exception):
    def __init__(self, status):
        self.status = status


def _fetch_rss(subreddit):
    url = f"https://www.reddit.com/r/{subreddit}/top/.rss?t=day"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15)

    if resp.status_code in (403, 404, 429):
        raise _RedditBlocked(resp.status_code)
    resp.raise_for_status()

    return _parse_rss(resp.text, subreddit)


def _parse_rss(xml_text, subreddit):
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.warning("Failed to parse RSS for r/%s: %s", subreddit, e)
        return []

    items = []
    for entry in root.findall("atom:entry", ns)[:MAX_ITEMS_PER_SUB]:
        title_el = entry.find("atom:title", ns)
        link_el = entry.find("atom:link", ns)
        content_el = entry.find("atom:content", ns)
        updated_el = entry.find("atom:updated", ns)
        author_el = entry.find("atom:author/atom:name", ns)
        category_el = entry.find("atom:category", ns)

        title = title_el.text if title_el is not None and title_el.text else ""
        link = link_el.get("href", "") if link_el is not None else ""
        content_html = content_el.text if content_el is not None and content_el.text else ""
        updated = updated_el.text if updated_el is not None and updated_el.text else ""
        author = author_el.text if author_el is not None and author_el.text else ""
        if author.startswith("/u/"):
            author = author[3:]

        rank = len(items) + 1

        items.append({
            "title": unescape(title),
            "url": link,
            "content_html": content_html,
            "updated": updated,
            "author": author,
            "subreddit": subreddit,
            "feed_rank": rank,
        })

    return items


def _filter_item(item, keywords, rules):
    title = item.get("title", "")

    if len(title) < 25:
        return "title_too_short"

    if has_banned_content(title, keywords):
        return "banned_content"

    url = item.get("url", "")
    if is_blocked_url(url, keywords):
        return "blocked_domain"

    title_lower = title.lower()

    for pattern in keywords.get("reddit_help_patterns", []):
        if re.search(pattern, title_lower):
            return "help_request"

    for pattern in keywords.get("reddit_selfpromo_patterns", []):
        if re.search(pattern, title_lower):
            return "self_promotion"

    for pattern in keywords.get("reddit_drama_patterns", []):
        if re.search(pattern, title_lower):
            return "rant_drama"

    snippet_text = strip_html(item.get("content_html", ""))[:300]
    relevance_text = f"{title} {snippet_text}"
    relevant, _ = passes_relevance_gate(relevance_text, keywords)
    if not relevant:
        return "not_relevant"

    return None


def _to_post(item, keywords):
    url = item.get("url", "")
    canonical = canonicalize_url(url)
    title = item.get("title", "")
    rank = item.get("feed_rank", 5)

    snippet_text = strip_html(item.get("content_html", ""))
    snippet = trim_snippet(snippet_text)

    author = item.get("author", "")
    subreddit = item.get("subreddit", "")

    relevance_text = f"{title} {snippet_text[:300]}"
    _, matched = passes_relevance_gate(relevance_text, keywords)

    return make_post(
        platform="reddit",
        post_url=url,
        canonical_url=canonical,
        title=title,
        snippet=snippet,
        author_name=author,
        author_handle=f"u/{author}" if author else "",
        author_url=f"https://www.reddit.com/user/{author}" if author else "",
        author_tier="B",
        author_kind="person",
        posted_at=item.get("updated", ""),
        engagement={
            "primary": 6 - rank,
            "comments": None,
            "likes": None,
            "shares": None,
            "views": None,
        },
        matched_keywords=matched,
        extra={"subreddit": subreddit, "feed_rank": rank},
    )


def load_subreddits(rules):
    url = os.environ.get("TIER_SUBREDDITS_CSV_URL", "")

    if url and url.startswith("https://"):
        try:
            import csv
            import io

            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            content = resp.text

            os.makedirs(os.path.dirname(SUBREDDITS_CACHE_PATH), exist_ok=True)
            with open(SUBREDDITS_CACHE_PATH, "w", encoding="utf-8") as f:
                f.write(content)

            reader = csv.DictReader(io.StringIO(content))
            subs = []
            for row in reader:
                cleaned = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
                if cleaned.get("approve", "").lower() == "yes":
                    name = cleaned.get("subreddit", "").strip().lstrip("r/")
                    if name:
                        subs.append({"name": name})
            if subs:
                return subs
            logger.info("CSV had no approved subreddits, falling back to rules.yaml")
        except Exception as e:
            logger.warning("Failed to fetch subreddits CSV: %s, using rules.yaml", e)

    fallback = rules.get("reddit", {}).get("subreddits", [])
    return [{"name": s} for s in fallback]

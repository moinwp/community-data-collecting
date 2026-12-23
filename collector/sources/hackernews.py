import logging
from datetime import datetime, timezone, timedelta

import requests

from collector.common import (
    canonicalize_url,
    has_banned_content,
    is_blocked_url,
    is_english,
    make_post,
    passes_relevance_gate,
)

logger = logging.getLogger(__name__)

ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search"


def collect(rules, keywords):
    platform_rules = rules.get("hackernews", {})
    min_points_story = platform_rules.get("min_points_story", 50)
    min_points_show = platform_rules.get("min_points_show_hn", 20)
    min_comments = platform_rules.get("min_comments", 15)
    max_age_days = platform_rules.get("max_age_days", 7)

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    cutoff_ts = int(cutoff.timestamp())

    posts = []
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": []}

    for query_tag in ["story", "show_hn"]:
        try:
            items = _search_hn(query_tag, cutoff_ts, keywords)
            report["fetched"] += len(items)
        except Exception as e:
            logger.error("HN search failed for %s: %s", query_tag, e)
            report["errors"].append(f"{query_tag}: {e}")
            continue

        min_points = min_points_show if query_tag == "show_hn" else min_points_story

        for item in items:
            reason = _filter_item(item, min_points, min_comments, cutoff, keywords)
            if reason:
                report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
                continue

            post = _to_post(item, query_tag, keywords)
            if post:
                posts.append(post)
                report["kept"] += 1

    return posts, report


def _search_hn(query_tag, cutoff_ts, keywords):
    all_items = []

    tags = "story" if query_tag == "story" else "show_hn"

    ai_terms = keywords.get("ai_terms", [])[:8]
    search_terms = [t for t in ai_terms if len(t) >= 2]

    for term in search_terms:
        try:
            params = {
                "query": term,
                "tags": tags,
                "numericFilters": f"created_at_i>{cutoff_ts}",
                "hitsPerPage": 50,
            }
            resp = requests.get(ALGOLIA_SEARCH_URL, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            hits = data.get("hits", [])
            all_items.extend(hits)
        except Exception as e:
            logger.warning("HN search for '%s' (%s) failed: %s", term, tags, e)

    seen = set()
    unique = []
    for item in all_items:
        oid = item.get("objectID")
        if oid and oid not in seen:
            seen.add(oid)
            unique.append(item)
    return unique


def _filter_item(item, min_points, min_comments, cutoff, keywords):
    title = item.get("title", "")
    points = item.get("points") or 0
    num_comments = item.get("num_comments") or 0

    if points < min_points:
        return "low_points"
    if num_comments < min_comments:
        return "low_comments"

    if not is_english(title):
        return "not_english"

    if has_banned_content(title, keywords):
        return "banned_content"

    relevant, _ = passes_relevance_gate(title, keywords)
    if not relevant:
        return "not_relevant"

    url = item.get("url", "")
    story_url = f"https://news.ycombinator.com/item?id={item.get('objectID', '')}"
    if is_blocked_url(url, keywords) or is_blocked_url(story_url, keywords):
        return "blocked_domain"

    title_lower = title.lower()
    if "ask hn" in title_lower and ("hiring" in title_lower or "looking for" in title_lower):
        return "hiring_thread"

    return None


def _to_post(item, query_tag, keywords=None):
    object_id = item.get("objectID", "")
    title = item.get("title", "")
    author = item.get("author", "")
    points = item.get("points") or 0
    num_comments = item.get("num_comments") or 0
    created_at = item.get("created_at", "")
    linked_url = item.get("url", "")

    post_url = f"https://news.ycombinator.com/item?id={object_id}"
    canonical_url = canonicalize_url(post_url)

    if linked_url:
        linked_url = canonicalize_url(linked_url)

    story_type = "show_hn" if query_tag == "show_hn" else "story"

    kw = keywords or {"ai_terms": [], "product_terms": [], "known_tools": []}
    _, matched = passes_relevance_gate(title, kw)

    return make_post(
        platform="hackernews",
        post_url=post_url,
        canonical_url=canonical_url,
        title=title,
        snippet="",
        author_name=author,
        author_handle=author,
        author_url=f"https://news.ycombinator.com/user?id={author}" if author else "",
        author_tier="B",
        author_kind="person",
        posted_at=created_at,
        engagement={"primary": points, "comments": num_comments, "likes": None, "shares": None, "views": None},
        language="en",
        matched_keywords=matched,
        linked_url=linked_url or None,
        extra={"story_type": story_type},
    )

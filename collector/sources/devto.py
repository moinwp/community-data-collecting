import logging
import time
from datetime import datetime, timezone, timedelta

import requests

from collector.common import (
    canonicalize_url,
    has_banned_content,
    is_blocked_url,
    is_listicle_title,
    make_post,
    passes_relevance_gate,
    trim_snippet,
)

logger = logging.getLogger(__name__)

DEVTO_API = "https://dev.to/api"


def collect(rules, keywords):
    platform_rules = rules.get("devto", {})
    tags = platform_rules.get("tags", ["ai", "llm", "agents", "saas", "productivity"])
    required_tags = set(platform_rules.get("required_tags", ["ai", "llm", "agents"]))
    max_age_days = platform_rules.get("max_age_days", 14)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    posts = []
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": []}

    all_articles = []
    seen_ids = set()

    for i, tag in enumerate(tags):
        if i > 0:
            time.sleep(1.5)
        try:
            articles = _fetch_tag(tag)
            for a in articles:
                aid = a.get("id")
                if aid and aid not in seen_ids:
                    seen_ids.add(aid)
                    all_articles.append(a)
        except Exception as e:
            logger.warning("Dev.to fetch for tag '%s' failed: %s", tag, e)
            report["errors"].append(f"tag:{tag}: {e}")

    report["fetched"] = len(all_articles)

    for article in all_articles:
        reason = _filter_article(article, cutoff, platform_rules, keywords, required_tags)
        if reason:
            report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
            continue

        post = _to_post(article, keywords)
        if post:
            posts.append(post)
            report["kept"] += 1

    return posts, report


def _fetch_tag(tag, page=1, per_page=50):
    params = {
        "tag": tag,
        "top": 14,
        "per_page": per_page,
        "page": page,
    }
    try:
        resp = requests.get(f"{DEVTO_API}/articles", params=params, timeout=15)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 10))
            logger.info("Dev.to 429 for tag '%s', waiting %ds", tag, retry_after)
            time.sleep(retry_after)
            resp = requests.get(f"{DEVTO_API}/articles", params=params, timeout=15)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        logger.warning("Dev.to API failed for tag '%s': %s", tag, e)
        raise


def _filter_article(article, cutoff, rules, keywords, required_tags):
    published = article.get("published_at", "")
    if published:
        try:
            dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
            if dt < cutoff:
                return "too_old"
        except ValueError:
            pass

    tag_list = article.get("tag_list", [])
    if isinstance(tag_list, str):
        tag_list = [t.strip() for t in tag_list.split(",")]
    tag_set = {t.lower() for t in tag_list}
    if not tag_set.intersection(required_tags):
        return "missing_required_tag"

    reactions = article.get("positive_reactions_count", 0) or article.get("public_reactions_count", 0)
    min_reactions = rules.get("min_reactions", 30)
    if reactions < min_reactions:
        return "low_reactions"

    comments = article.get("comments_count", 0)
    min_comments = rules.get("min_comments", 5)
    if comments < min_comments:
        return "low_comments"

    reading_time = article.get("reading_time_minutes", 0)
    min_reading_time = rules.get("min_reading_time", 3)
    if reading_time < min_reading_time:
        return "short_article"

    title = article.get("title", "")
    description = article.get("description", "")
    combined = f"{title} {description}"

    if has_banned_content(combined, keywords):
        return "banned_content"

    if is_listicle_title(title, keywords):
        listicle_min = rules.get("listicle_min_reactions", 150)
        if reactions < listicle_min:
            return "listicle_low_reactions"

    url = article.get("url", "")
    if is_blocked_url(url, keywords):
        return "blocked_domain"

    relevant, _ = passes_relevance_gate(combined, keywords)
    if not relevant:
        return "not_relevant"

    return None


def _to_post(article, keywords):
    url = article.get("url", "")
    canonical_url = canonicalize_url(url)
    title = article.get("title", "")
    description = article.get("description", "")

    user = article.get("user", {})
    author_name = user.get("name", "")
    author_handle = user.get("username", "")

    reactions = article.get("positive_reactions_count", 0) or article.get("public_reactions_count", 0)
    comments = article.get("comments_count", 0)

    _, matched = passes_relevance_gate(f"{title} {description}", keywords)

    return make_post(
        platform="devto",
        post_url=url,
        canonical_url=canonical_url,
        title=title,
        snippet=trim_snippet(description),
        author_name=author_name,
        author_handle=f"@{author_handle}" if author_handle else "",
        author_url=f"https://dev.to/{author_handle}" if author_handle else "",
        author_tier="B",
        author_kind="person",
        posted_at=article.get("published_at", ""),
        engagement={
            "primary": reactions,
            "comments": comments,
            "likes": reactions,
            "shares": None,
            "views": None,
        },
        matched_keywords=matched,
    )

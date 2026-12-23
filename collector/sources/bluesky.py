import logging
import os
import re
from datetime import datetime, timezone, timedelta

import requests

from collector.common import (
    canonicalize_url,
    has_banned_content,
    is_blocked_url,
    is_english,
    make_post,
    passes_relevance_gate,
    strip_html,
    trim_snippet,
)
from collector.tiers import is_tier_a_bluesky

logger = logging.getLogger(__name__)

BSKY_API = "https://public.api.bsky.app/xrpc"
BSKY_AUTH_API = "https://bsky.social/xrpc"


def collect(rules, keywords, tier_a_people):
    platform_rules = rules.get("bluesky", {})
    max_age_days = platform_rules.get("max_age_days", 7)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    posts = []
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": []}

    session = _try_login()

    tier_a_handles = [p["bluesky_handle"] for p in tier_a_people if p.get("bluesky_handle")]
    for handle in tier_a_handles:
        try:
            author_posts = _get_author_feed(handle, session)
            report["fetched"] += len(author_posts)
            for item in author_posts:
                reason = _filter_post(item, cutoff, keywords, platform_rules, tier_a_people, session)
                if reason:
                    report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
                    continue
                post = _to_post(item, tier_a_people, keywords, platform_rules)
                if post:
                    posts.append(post)
                    report["kept"] += 1
        except Exception as e:
            logger.warning("Bluesky author feed failed for %s: %s", handle, e)
            report["errors"].append(f"author_feed:{handle}: {e}")

    try:
        search_posts = _search(keywords, session)
        report["fetched"] += len(search_posts)
        for item in search_posts:
            reason = _filter_post(item, cutoff, keywords, platform_rules, tier_a_people, session)
            if reason:
                report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
                continue
            post = _to_post(item, tier_a_people, keywords, platform_rules)
            if post:
                posts.append(post)
                report["kept"] += 1
    except Exception as e:
        logger.warning("Bluesky search failed: %s", e)
        report["errors"].append(f"search: {e}")

    seen_uids = set()
    unique_posts = []
    for p in posts:
        if p["uid"] not in seen_uids:
            seen_uids.add(p["uid"])
            unique_posts.append(p)

    report["kept"] = len(unique_posts)
    return unique_posts, report


def _try_login():
    handle = os.environ.get("BSKY_HANDLE", "")
    password = os.environ.get("BSKY_APP_PASSWORD", "")
    if not handle or not password:
        return None

    try:
        resp = requests.post(
            f"{BSKY_AUTH_API}/com.atproto.server.createSession",
            json={"identifier": handle, "password": password},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        return {"accessJwt": data["accessJwt"]}
    except Exception as e:
        logger.warning("Bluesky login failed: %s. Using public endpoints.", e)
        return None


def _api_get(url, params=None, session=None):
    headers = {}
    if session:
        headers["Authorization"] = f"Bearer {session['accessJwt']}"
    resp = requests.get(url, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _get_author_feed(handle, session):
    did = handle
    if not handle.startswith("did:"):
        did = _resolve_handle(handle, session)
        if not did:
            return []

    try:
        data = _api_get(
            f"{BSKY_API}/app.bsky.feed.getAuthorFeed",
            params={"actor": did, "limit": 30, "filter": "posts_no_replies"},
            session=session,
        )
        return _parse_feed_items(data.get("feed", []))
    except Exception as e:
        logger.warning("Failed to get author feed for %s: %s", handle, e)
        return []


def _resolve_handle(handle, session):
    try:
        data = _api_get(
            f"{BSKY_API}/com.atproto.identity.resolveHandle",
            params={"handle": handle if "." in handle else f"{handle}.bsky.social"},
            session=session,
        )
        return data.get("did")
    except Exception as e:
        logger.warning("Failed to resolve handle %s: %s", handle, e)
        return None


def _search(keywords, session):
    ai_terms = keywords.get("ai_terms", [])[:5]
    product_terms = keywords.get("product_terms", [])[:3]

    queries = []
    for ai in ai_terms[:3]:
        for prod in product_terms[:2]:
            queries.append(f"{ai} {prod}")
    queries = queries[:6]

    all_items = []
    for query in queries:
        try:
            data = _api_get(
                f"{BSKY_API}/app.bsky.feed.searchPosts",
                params={"q": query, "limit": 25, "lang": "en"},
                session=session,
            )
            items = _parse_search_items(data.get("posts", []))
            all_items.extend(items)
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 401 and not session:
                logger.info("Bluesky search requires login, skipping (no credentials)")
                return []
            logger.warning("Bluesky search for '%s' failed: %s", query, e)
        except Exception as e:
            logger.warning("Bluesky search for '%s' failed: %s", query, e)

    seen = set()
    unique = []
    for item in all_items:
        uri = item.get("uri")
        if uri and uri not in seen:
            seen.add(uri)
            unique.append(item)
    return unique


def _parse_feed_items(feed):
    items = []
    for entry in feed:
        post = entry.get("post", {})
        if entry.get("reason"):
            continue
        parsed = _parse_post(post)
        if parsed:
            items.append(parsed)
    return items


def _parse_search_items(posts_list):
    items = []
    for post in posts_list:
        parsed = _parse_post(post)
        if parsed:
            items.append(parsed)
    return items


def _parse_post(post):
    record = post.get("record", {})
    if record.get("$type") != "app.bsky.feed.post":
        return None

    if record.get("reply"):
        return None

    author = post.get("author", {})
    uri = post.get("uri", "")

    parts = uri.split("/")
    rkey = parts[-1] if len(parts) > 2 else ""
    did = author.get("did", "")
    handle = author.get("handle", "")

    post_url = f"https://bsky.app/profile/{handle}/post/{rkey}" if handle and rkey else ""

    likes = post.get("likeCount", 0)
    reposts = post.get("repostCount", 0)
    replies = post.get("replyCount", 0)

    return {
        "uri": uri,
        "text": record.get("text", ""),
        "created_at": record.get("createdAt", ""),
        "author_did": did,
        "author_handle": handle,
        "author_name": author.get("displayName", handle),
        "post_url": post_url,
        "likes": likes,
        "reposts": reposts,
        "replies": replies,
    }


def _get_follower_count(handle, session):
    try:
        data = _api_get(
            f"{BSKY_API}/app.bsky.actor.getProfile",
            params={"actor": handle},
            session=session,
        )
        return data.get("followersCount", 0)
    except Exception:
        return 0


def _filter_post(item, cutoff, keywords, rules, tier_a_people, session=None):
    text = item.get("text", "")
    created = item.get("created_at", "")

    if created:
        try:
            dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
            if dt < cutoff:
                return "too_old"
        except ValueError:
            pass

    if not is_english(text):
        return "not_english"

    if has_banned_content(text, keywords):
        return "banned_content"

    post_url = item.get("post_url", "")
    if is_blocked_url(post_url, keywords):
        return "blocked_domain"

    handle = item.get("author_handle", "")
    is_tier_a = is_tier_a_bluesky(handle, tier_a_people)

    relevance_text = text[:200] if is_tier_a else text
    relevant, _ = passes_relevance_gate(relevance_text, keywords, ai_only=is_tier_a)
    if not relevant:
        return "not_relevant"
    likes = item.get("likes", 0)
    reposts = item.get("reposts", 0)

    if is_tier_a:
        item["_follower_count"] = 0
    else:
        followers = _get_follower_count(handle, session)
        item["_follower_count"] = followers
        if followers >= rules.get("tier_b_min_followers", 2000):
            if likes < rules.get("tier_b_min_likes", 40) or reposts < rules.get("tier_b_min_reposts", 8):
                return "low_engagement_tier_b"
        else:
            if likes < rules.get("tier_c_min_likes", 150):
                return "low_engagement_tier_c"

    return None


def _to_post(item, tier_a_people, keywords=None, rules=None):
    handle = item.get("author_handle", "")
    text = item.get("text", "")
    post_url = item.get("post_url", "")
    canonical_url = canonicalize_url(post_url)

    is_tier_a = is_tier_a_bluesky(handle, tier_a_people)
    if is_tier_a:
        tier = "A"
    else:
        follower_min = (rules or {}).get("tier_b_min_followers", 2000)
        if item.get("_follower_count", 0) >= follower_min:
            tier = "B"
        else:
            tier = "C"

    kw = keywords or {"ai_terms": [], "product_terms": [], "known_tools": []}
    _, matched = passes_relevance_gate(text, kw)

    title_text = trim_snippet(text, 120)

    clean = strip_html(text).strip()
    clean = re.sub(r"\s+", " ", clean)
    title_base = title_text.rstrip("\u2026").rstrip()
    rest = clean[len(title_base):].strip()
    rest = re.sub(r"^[.!?,;:\s]+", "", rest)
    snippet_text = trim_snippet(rest) if rest else ""

    return make_post(
        platform="bluesky",
        post_url=post_url,
        canonical_url=canonical_url,
        title=title_text,
        snippet=snippet_text,
        author_name=item.get("author_name", handle),
        author_handle=f"@{handle}" if handle else "",
        author_url=f"https://bsky.app/profile/{handle}" if handle else "",
        author_tier=tier,
        author_kind="person",
        posted_at=item.get("created_at", ""),
        engagement={
            "primary": item.get("likes"),
            "comments": item.get("replies"),
            "likes": item.get("likes"),
            "shares": item.get("reposts"),
            "views": None,
        },
        matched_keywords=matched,
    )

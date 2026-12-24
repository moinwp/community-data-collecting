import json
import logging
import os
import re
from datetime import datetime, timezone, timedelta

import requests

from collector.common import (
    canonicalize_url,
    first_sentence,
    has_banned_content,
    is_blocked_url,
    make_post,
    passes_relevance_gate,
)
from collector.tiers import is_tier_a_youtube

logger = logging.getLogger(__name__)

API_BASE = "https://www.googleapis.com/youtube/v3"
CHANNEL_CACHE_PATH = "cache/youtube-channels.json"


def collect(rules, keywords, tier_a_youtube_channels):
    api_key = os.environ.get("YOUTUBE_API_KEY", "")
    if not api_key:
        logger.warning("No YOUTUBE_API_KEY set, skipping YouTube")
        return [], {"fetched": 0, "kept": 0, "rejected": {}, "errors": ["No YOUTUBE_API_KEY"], "quota_used": 0}

    platform_rules = rules.get("youtube", {})
    quota_budget = platform_rules.get("quota_budget_per_run", 1500)

    quota = {"used": 0}
    posts = []
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [], "quota_used": 0}

    channel_cache = _load_channel_cache()

    tier_a_videos = _collect_tier_a(
        api_key, tier_a_youtube_channels, channel_cache, quota, quota_budget, platform_rules
    )
    report["fetched"] += len(tier_a_videos)

    discovery_videos = _collect_discovery(
        api_key, keywords, quota, quota_budget, platform_rules
    )
    report["fetched"] += len(discovery_videos)

    _save_channel_cache(channel_cache)

    all_video_ids = set()
    all_videos = []
    for v in tier_a_videos + discovery_videos:
        vid = v.get("video_id")
        if vid and vid not in all_video_ids:
            all_video_ids.add(vid)
            all_videos.append(v)

    if not all_videos:
        report["quota_used"] = quota["used"]
        return posts, report

    enriched = _enrich_videos(api_key, all_videos, quota, quota_budget)

    tier_a_handles = {c["handle"] for c in tier_a_youtube_channels}

    for video in enriched:
        reason = _filter_video(video, platform_rules, keywords, tier_a_handles)
        if reason:
            report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
            continue

        post = _to_post(video, tier_a_handles, platform_rules, keywords)
        if post:
            posts.append(post)
            report["kept"] += 1

    report["quota_used"] = quota["used"]
    return posts, report


def _collect_tier_a(api_key, channels, channel_cache, quota, budget, rules):
    videos = []
    max_age = timedelta(days=rules.get("max_age_days", 30))
    cutoff = datetime.now(timezone.utc) - max_age

    for channel in channels:
        if quota["used"] >= budget:
            break

        handle = channel["handle"]
        playlist_id = channel_cache.get(handle)

        if not playlist_id:
            playlist_id = _get_uploads_playlist(api_key, handle, quota)
            if playlist_id:
                channel_cache[handle] = playlist_id
            else:
                continue

        try:
            params = {
                "part": "snippet",
                "playlistId": playlist_id,
                "maxResults": 10,
                "key": api_key,
            }
            resp = requests.get(f"{API_BASE}/playlistItems", params=params, timeout=15)
            quota["used"] += 1
            resp.raise_for_status()
            data = resp.json()

            for item in data.get("items", []):
                snippet = item.get("snippet", {})
                published = snippet.get("publishedAt", "")
                if published:
                    pub_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
                    if pub_dt < cutoff:
                        continue

                video_id = snippet.get("resourceId", {}).get("videoId")
                if video_id:
                    videos.append({
                        "video_id": video_id,
                        "title": snippet.get("title", ""),
                        "channel_handle": handle,
                        "is_tier_a": True,
                    })
        except Exception as e:
            logger.warning("Failed to get playlist items for %s: %s", handle, e)

    return videos


def _collect_discovery(api_key, keywords, quota, budget, rules):
    videos = []
    max_age = timedelta(days=rules.get("max_age_days", 30))
    published_after = (datetime.now(timezone.utc) - max_age).strftime("%Y-%m-%dT%H:%M:%SZ")
    num_searches = min(rules.get("discovery_searches", 6), 8)

    search_queries = keywords.get("youtube_search_queries", [])[:num_searches]

    for query in search_queries:
        if quota["used"] + 100 > budget:
            logger.info("YouTube quota budget reached, stopping discovery searches")
            break

        try:
            params = {
                "part": "snippet",
                "q": query,
                "type": "video",
                "publishedAfter": published_after,
                "relevanceLanguage": "en",
                "videoDuration": "medium",
                "maxResults": 25,
                "key": api_key,
            }
            resp = requests.get(f"{API_BASE}/search", params=params, timeout=15)
            quota["used"] += 100
            resp.raise_for_status()
            data = resp.json()

            for item in data.get("items", []):
                video_id = item.get("id", {}).get("videoId")
                snippet = item.get("snippet", {})
                if video_id:
                    videos.append({
                        "video_id": video_id,
                        "title": snippet.get("title", ""),
                        "channel_handle": "",
                        "is_tier_a": False,
                    })
        except Exception as e:
            logger.warning("YouTube search for '%s' failed: %s", query, e)

    return videos


def _enrich_videos(api_key, videos, quota, budget):
    enriched = []
    video_ids = [v["video_id"] for v in videos]
    video_map = {v["video_id"]: v for v in videos}

    for i in range(0, len(video_ids), 50):
        if quota["used"] + 2 > budget:
            break

        batch = video_ids[i:i + 50]
        try:
            params = {
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
                "key": api_key,
            }
            resp = requests.get(f"{API_BASE}/videos", params=params, timeout=15)
            quota["used"] += 1
            resp.raise_for_status()
            data = resp.json()

            channel_ids_needed = set()
            for item in data.get("items", []):
                channel_ids_needed.add(item["snippet"]["channelId"])

            channel_subs = _get_channel_subscribers(api_key, list(channel_ids_needed), quota, budget)

            for item in data.get("items", []):
                vid = item["id"]
                original = video_map.get(vid, {})
                snippet = item.get("snippet", {})
                stats = item.get("statistics", {})
                content = item.get("contentDetails", {})

                channel_id = snippet.get("channelId", "")
                channel_title = snippet.get("channelTitle", "")
                custom_url = snippet.get("customUrl", "")

                thumbs = snippet.get("thumbnails", {})
                thumb_url = (thumbs.get("medium") or thumbs.get("high") or {}).get("url", "")
                if thumb_url and not thumb_url.startswith("https://i.ytimg.com/"):
                    thumb_url = ""

                enriched.append({
                    "video_id": vid,
                    "title": snippet.get("title", ""),
                    "description": snippet.get("description", ""),
                    "published_at": snippet.get("publishedAt", ""),
                    "channel_id": channel_id,
                    "channel_title": channel_title,
                    "channel_handle": original.get("channel_handle") or custom_url.lstrip("@").lower(),
                    "is_tier_a": original.get("is_tier_a", False),
                    "views": int(stats.get("viewCount", 0)),
                    "likes": int(stats.get("likeCount", 0)),
                    "comments": int(stats.get("commentCount", 0)) if "commentCount" in stats else None,
                    "duration_iso": content.get("duration", ""),
                    "subscriber_count": channel_subs.get(channel_id, 0),
                    "language": snippet.get("defaultLanguage") or snippet.get("defaultAudioLanguage", ""),
                    "thumbnail_url": thumb_url,
                })
        except Exception as e:
            logger.warning("Failed to enrich video batch: %s", e)

    return enriched


def _get_channel_subscribers(api_key, channel_ids, quota, budget):
    subs = {}
    for i in range(0, len(channel_ids), 50):
        if quota["used"] + 1 > budget:
            break
        batch = channel_ids[i:i + 50]
        try:
            params = {
                "part": "statistics",
                "id": ",".join(batch),
                "key": api_key,
            }
            resp = requests.get(f"{API_BASE}/channels", params=params, timeout=15)
            quota["used"] += 1
            resp.raise_for_status()
            data = resp.json()
            for item in data.get("items", []):
                cid = item["id"]
                count = int(item.get("statistics", {}).get("subscriberCount", 0))
                subs[cid] = count
        except Exception as e:
            logger.warning("Failed to get channel stats: %s", e)
    return subs


def _parse_duration(iso_duration):
    if not iso_duration:
        return 0
    match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_duration)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


_PROMO_MARKERS = [
    "sponsor", "sponsored", "use code", "affiliate", "discount",
    "join my newsletter", "subscribe", "patreon", "merch",
    "check out", "sign up", "coupon", "try it free",
]


def _clean_description(description):
    if not description:
        return ""
    lines = description.split("\n")
    clean = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if re.search(r"https?://", stripped):
            continue
        if "\U0001f449" in stripped:
            continue
        lower = stripped.lower()
        if any(m in lower for m in _PROMO_MARKERS):
            continue
        clean.append(stripped)
    return " ".join(clean)


def _is_clickbait_title(title, keywords, subscriber_count):
    for word in keywords.get("youtube_clickbait_caps", []):
        if re.search(r"\b" + re.escape(word) + r"\b", title):
            return True

    title_lower = title.lower()
    for phrase in keywords.get("youtube_clickbait_phrases", []):
        if phrase.lower() in title_lower:
            return True

    max_subs = keywords.get("youtube_review_reject_max_subs", 100000)
    if subscriber_count < max_subs and re.search(r"\bReview\s*$", title, re.IGNORECASE):
        return True

    return False


def _filter_video(video, rules, keywords, tier_a_handles):
    duration_secs = _parse_duration(video.get("duration_iso", ""))
    min_duration = rules.get("min_duration_seconds", 240)
    if duration_secs < min_duration:
        return "too_short"

    title = video.get("title", "")
    description = video.get("description", "")
    handle = video.get("channel_handle", "").lower()
    is_tier_a = video.get("is_tier_a") or handle in tier_a_handles

    if has_banned_content(f"{title} {description[:300]}", keywords):
        return "banned_content"

    if is_blocked_url(f"https://www.youtube.com/watch?v={video['video_id']}", keywords):
        return "blocked_domain"

    if is_tier_a:
        relevance_text = f"{title} {description[:200]}"
    else:
        relevance_text = f"{title} {description[:300]}"
    relevant, _ = passes_relevance_gate(relevance_text, keywords, ai_only=is_tier_a)
    if not relevant:
        return "not_relevant"

    views = video.get("views", 0)
    likes = video.get("likes", 0)
    comments = video.get("comments")
    subs = video.get("subscriber_count", 0)

    if not is_tier_a and _is_clickbait_title(title, keywords, subs):
        return "clickbait_title"

    if is_tier_a:
        if views < rules.get("tier_a_min_views", 5000):
            return "low_views_tier_a"
    elif subs >= rules.get("tier_b_min_subscribers", 100000):
        if views < rules.get("tier_b_min_views", 20000):
            return "low_views_tier_b"
    else:
        if views < rules.get("tier_c_min_views", 200000):
            return "low_views_tier_c"

    if is_tier_a:
        min_like_ratio = rules.get("tier_a_min_like_ratio", 0.015)
    else:
        min_like_ratio = rules.get("min_like_ratio", 0.02)
    if views > 0 and (likes / views) < min_like_ratio:
        return "low_like_ratio"

    min_comments = rules.get("min_comments", 50)
    if comments is not None and comments < min_comments:
        return "low_comments"

    max_age = timedelta(days=rules.get("max_age_days", 30))
    cutoff = datetime.now(timezone.utc) - max_age
    published = video.get("published_at", "")
    if published:
        try:
            pub_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
            if pub_dt < cutoff:
                return "too_old"
        except ValueError:
            pass

    return None


def _to_post(video, tier_a_handles, rules=None, keywords=None):
    video_id = video["video_id"]
    post_url = f"https://www.youtube.com/watch?v={video_id}"
    canonical_url = canonicalize_url(post_url)
    handle = video.get("channel_handle", "")

    is_tier_a = video.get("is_tier_a") or handle.lower() in tier_a_handles
    subs = video.get("subscriber_count", 0)
    tier_b_subs = (rules or {}).get("tier_b_min_subscribers", 100000)

    if is_tier_a:
        tier = "A"
    elif subs >= tier_b_subs:
        tier = "B"
    else:
        tier = "C"

    cleaned_desc = _clean_description(video.get("description", ""))
    snippet = first_sentence(cleaned_desc) if cleaned_desc else ""

    desc_raw = video.get("description", "")
    relevance_text = f"{video.get('title', '')} {desc_raw[:300]}"
    kw = keywords or {"ai_terms": [], "product_terms": [], "known_tools": []}
    _, matched = passes_relevance_gate(relevance_text, kw)

    return make_post(
        platform="youtube",
        post_url=post_url,
        canonical_url=canonical_url,
        title=video.get("title", ""),
        snippet=snippet,
        author_name=video.get("channel_title", ""),
        author_handle=f"@{handle}" if handle else "",
        author_url=f"https://www.youtube.com/@{handle}" if handle else "",
        author_tier=tier,
        author_kind="person",
        posted_at=video.get("published_at", ""),
        engagement={
            "primary": video.get("views"),
            "comments": video.get("comments"),
            "likes": video.get("likes"),
            "shares": None,
            "views": video.get("views"),
        },
        matched_keywords=matched,
        extra={"thumbnail_url": video.get("thumbnail_url", "")},
    )


def _get_uploads_playlist(api_key, handle, quota):
    try:
        params = {
            "part": "contentDetails",
            "forHandle": handle,
            "key": api_key,
        }
        resp = requests.get(f"{API_BASE}/channels", params=params, timeout=15)
        quota["used"] += 1
        resp.raise_for_status()
        data = resp.json()
        items = data.get("items", [])
        if items:
            return items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    except Exception as e:
        logger.warning("Failed to get uploads playlist for @%s: %s", handle, e)
    return None


def _load_channel_cache():
    try:
        with open(CHANNEL_CACHE_PATH, "r") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_channel_cache(cache):
    os.makedirs(os.path.dirname(CHANNEL_CACHE_PATH), exist_ok=True)
    with open(CHANNEL_CACHE_PATH, "w") as f:
        json.dump(cache, f, indent=2)

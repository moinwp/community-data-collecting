import csv
import io
import logging
import os
from datetime import datetime, timezone, timedelta

import requests

from collector.common import (
    canonicalize_url,
    is_blocked_url,
    make_post,
    trim_snippet,
)

logger = logging.getLogger(__name__)

WINDOW_DAYS = 14


def collect(rules, keywords, tier_a_people=None, tier_a_youtube=None):
    url = os.environ.get("PULSE_APPROVED_CSV_URL", "")
    report = {"fetched": 0, "kept": 0, "rejected": {}, "errors": []}

    if not url or not url.startswith("https://"):
        logger.info("PULSE_APPROVED_CSV_URL not set, skipping sheet_picks")
        report["errors"].append("PULSE_APPROVED_CSV_URL not configured")
        return [], report

    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        logger.warning("Failed to fetch sheet_picks CSV: %s", e)
        report["errors"].append(f"fetch failed: {e}")
        return [], report

    rows = _parse_csv(resp.text)
    report["fetched"] = len(rows)

    cutoff = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    posts = []

    for row in rows:
        reason = _filter_row(row, keywords, cutoff)
        if reason:
            report["rejected"][reason] = report["rejected"].get(reason, 0) + 1
            continue

        post = _to_post(row, keywords, tier_a_people or [], tier_a_youtube or [])
        if post:
            posts.append(post)
            report["kept"] += 1

    return posts, report


def _parse_csv(content):
    if not content:
        return []
    reader = csv.DictReader(io.StringIO(content))
    rows = []
    for row in reader:
        cleaned = {}
        for k, v in row.items():
            if k is not None:
                cleaned[k.strip().lower()] = (v or "").strip()
        rows.append(cleaned)
    return rows


def _parse_date(date_str):
    date_str = date_str.strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y",
    ):
        try:
            dt = datetime.strptime(date_str, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _filter_row(row, keywords, cutoff):
    if not row.get("post_url"):
        return "no_url"
    if not row.get("title"):
        return "no_title"

    approved_at = row.get("approved_at", "")
    if not approved_at:
        return "no_approved_at"
    try:
        dt = _parse_date(approved_at)
        if dt < cutoff:
            return "old_approval"
    except (ValueError, TypeError):
        return "bad_date"

    if is_blocked_url(row.get("post_url", ""), keywords):
        return "blocked_domain"

    return None


def _determine_tier(author_handle, tier_a_people, tier_a_youtube):
    handle = (author_handle or "").lstrip("@").lower()
    if not handle:
        return "B"
    for person in tier_a_people:
        if handle == person.get("x_handle", ""):
            return "A"
        if handle == person.get("bluesky_handle", ""):
            return "A"
    for channel in tier_a_youtube:
        if handle == channel.get("handle", ""):
            return "A"
    return "B"


def _to_post(row, keywords, tier_a_people, tier_a_youtube):
    url = row.get("post_url", "")
    canonical = canonicalize_url(url)
    platform = row.get("platform", "web")
    title = row.get("title", "")
    snippet = trim_snippet(row.get("snippet", ""))

    author_handle = row.get("author_handle", "")
    tier = _determine_tier(author_handle, tier_a_people, tier_a_youtube)

    matched_tools_str = row.get("matched_tools", "")
    matched_tools = [t.strip() for t in matched_tools_str.split(",") if t.strip()] if matched_tools_str else []

    extra = {
        "editor_pick": True,
        "matched_tools": matched_tools,
        "inbox_id": row.get("id", ""),
        "engagement_percentile": 0.8,
    }
    if platform == "web" and row.get("site_name"):
        extra["site_name"] = row["site_name"]

    return make_post(
        platform=platform,
        post_url=url,
        canonical_url=canonical,
        title=title,
        snippet=snippet,
        author_name=row.get("author_name", ""),
        author_handle=author_handle,
        author_url=row.get("author_url", ""),
        author_tier=tier,
        author_kind="person",
        posted_at=row.get("posted_at", ""),
        engagement={
            "primary": None,
            "comments": None,
            "likes": None,
            "shares": None,
            "views": None,
        },
        matched_keywords=matched_tools,
        extra=extra,
    )

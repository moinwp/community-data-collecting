import csv
import io
import logging
import os
import shutil

import requests

logger = logging.getLogger(__name__)

CACHE_DIR = "cache"
PEOPLE_CACHE = os.path.join(CACHE_DIR, "tiers-people.csv")
YOUTUBE_CACHE = os.path.join(CACHE_DIR, "tiers-youtube.csv")


def _fetch_csv(url, cache_path):
    if not url or not url.startswith("https://"):
        logger.warning("No valid CSV URL configured for %s, using cache", cache_path)
        return _read_cache(cache_path)

    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        content = resp.text

        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            f.write(content)

        return content
    except Exception as e:
        logger.warning("Failed to fetch CSV from %s: %s. Using cache.", url, e)
        return _read_cache(cache_path)


def _read_cache(cache_path):
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        logger.warning("No cached CSV at %s", cache_path)
        return ""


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


def load_tier_a_people(url=None):
    if url is None:
        url = os.environ.get("TIER_PEOPLE_CSV_URL", "")
    content = _fetch_csv(url, PEOPLE_CACHE)
    rows = _parse_csv(content)

    people = []
    for row in rows:
        if row.get("approve", "").lower() != "yes":
            continue
        people.append({
            "name": row.get("name", ""),
            "category": row.get("category", ""),
            "x_handle": row.get("x_handle", "").lstrip("@").lower(),
            "linkedin_url": row.get("linkedin_url", ""),
            "bluesky_handle": row.get("bluesky_handle", "").lstrip("@").lower(),
        })
    return people


def load_tier_a_youtube(url=None):
    if url is None:
        url = os.environ.get("TIER_YOUTUBE_CSV_URL", "")
    content = _fetch_csv(url, YOUTUBE_CACHE)
    rows = _parse_csv(content)

    channels = []
    for row in rows:
        if row.get("approve", "").lower() != "yes":
            continue
        handle = row.get("handle", "").lstrip("@").lower()
        if handle:
            channels.append({
                "channel": row.get("channel", ""),
                "handle": handle,
            })
    return channels


def get_tier_a_bluesky_handles(people):
    return {p["bluesky_handle"] for p in people if p.get("bluesky_handle")}


def get_tier_a_youtube_handles(youtube_channels):
    return {c["handle"] for c in youtube_channels}


def is_tier_a_bluesky(handle, people):
    if not handle:
        return False
    handle_clean = handle.lstrip("@").lower()
    return handle_clean in get_tier_a_bluesky_handles(people)


def is_tier_a_youtube(channel_handle, youtube_channels):
    if not channel_handle:
        return False
    handle_clean = channel_handle.lstrip("@").lower()
    return handle_clean in get_tier_a_youtube_handles(youtube_channels)

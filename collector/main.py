import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from collector.common import load_keywords, load_rules
from collector.tiers import load_tier_a_people, load_tier_a_youtube
from collector.sources import hackernews, youtube, bluesky, devto, reddit, sheet_picks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

OUTPUT_DIR = "output"
POSTS_PATH = os.path.join(OUTPUT_DIR, "posts.json")
REPORT_PATH = os.path.join(OUTPUT_DIR, "run-report.json")


def run():
    start = datetime.now(timezone.utc)
    run_id = f"gh-{os.environ.get('GITHUB_RUN_ID', 'local')}"

    rules = load_rules()
    keywords = load_keywords()

    tier_a_people = load_tier_a_people()
    tier_a_youtube = load_tier_a_youtube()

    logger.info("Loaded %d Tier A people, %d Tier A YouTube channels", len(tier_a_people), len(tier_a_youtube))

    all_posts = []
    source_reports = {}
    any_succeeded = False

    # Sheet picks (collected first so they win URL dedup against other sources)
    try:
        logger.info("Collecting sheet_picks...")
        sp_posts, sp_report = sheet_picks.collect(rules, keywords, tier_a_people, tier_a_youtube)
        all_posts.extend(sp_posts)
        source_reports["sheet_picks"] = sp_report
        if sp_report["kept"] > 0:
            any_succeeded = True
        logger.info("Sheet picks: %d kept / %d fetched", sp_report["kept"], sp_report["fetched"])
    except Exception as e:
        logger.error("Sheet picks source failed completely: %s", e)
        source_reports["sheet_picks"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)]}

    # Hacker News
    try:
        logger.info("Collecting Hacker News...")
        hn_posts, hn_report = hackernews.collect(rules, keywords)
        all_posts.extend(hn_posts)
        source_reports["hackernews"] = hn_report
        any_succeeded = True
        logger.info("HN: %d kept / %d fetched", hn_report["kept"], hn_report["fetched"])
    except Exception as e:
        logger.error("Hacker News source failed completely: %s", e)
        source_reports["hackernews"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)]}

    # YouTube
    try:
        logger.info("Collecting YouTube...")
        yt_posts, yt_report = youtube.collect(rules, keywords, tier_a_youtube)
        all_posts.extend(yt_posts)
        source_reports["youtube"] = yt_report
        if not yt_report.get("errors") or yt_report["kept"] > 0:
            any_succeeded = True
        logger.info("YT: %d kept / %d fetched, quota: %d", yt_report["kept"], yt_report["fetched"], yt_report.get("quota_used", 0))
    except Exception as e:
        logger.error("YouTube source failed completely: %s", e)
        source_reports["youtube"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)], "quota_used": 0}

    # Bluesky
    try:
        logger.info("Collecting Bluesky...")
        bs_posts, bs_report = bluesky.collect(rules, keywords, tier_a_people)
        all_posts.extend(bs_posts)
        source_reports["bluesky"] = bs_report
        if not bs_report.get("errors") or bs_report["kept"] > 0:
            any_succeeded = True
        logger.info("Bluesky: %d kept / %d fetched", bs_report["kept"], bs_report["fetched"])
    except Exception as e:
        logger.error("Bluesky source failed completely: %s", e)
        source_reports["bluesky"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)]}

    # Dev.to
    try:
        logger.info("Collecting Dev.to...")
        dt_posts, dt_report = devto.collect(rules, keywords)
        all_posts.extend(dt_posts)
        source_reports["devto"] = dt_report
        any_succeeded = True
        logger.info("Dev.to: %d kept / %d fetched", dt_report["kept"], dt_report["fetched"])
    except Exception as e:
        logger.error("Dev.to source failed completely: %s", e)
        source_reports["devto"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)]}

    # Reddit
    if rules.get("reddit", {}).get("enabled", True):
        try:
            logger.info("Collecting Reddit...")
            reddit_subs = reddit.load_subreddits(rules)
            rd_posts, rd_report = reddit.collect(rules, keywords, reddit_subs)
            all_posts.extend(rd_posts)
            source_reports["reddit"] = rd_report
            if not rd_report.get("errors") or rd_report["kept"] > 0:
                any_succeeded = True
            logger.info("Reddit: %d kept / %d fetched", rd_report["kept"], rd_report["fetched"])
        except Exception as e:
            logger.error("Reddit source failed completely: %s", e)
            source_reports["reddit"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": [str(e)]}
    else:
        logger.info("Reddit source disabled in rules.yaml, skipping")
        source_reports["reddit"] = {"fetched": 0, "kept": 0, "rejected": {}, "errors": ["disabled"]}

    # Deduplicate by uid
    seen = set()
    unique_posts = []
    for post in all_posts:
        if post["uid"] not in seen:
            seen.add(post["uid"])
            unique_posts.append(post)

    # Apply rolling window
    window_default = rules.get("window_days", {}).get("default", 14)
    window_youtube = rules.get("window_days", {}).get("youtube", 30)
    unique_posts = _apply_window(unique_posts, window_default, window_youtube)

    # Apply per-author cap
    max_per_author = rules.get("max_per_author", 2)
    unique_posts = _apply_author_cap(unique_posts, max_per_author)

    # Count per platform
    counts = {}
    for post in unique_posts:
        p = post["platform"]
        counts[p] = counts.get(p, 0) + 1

    finish = datetime.now(timezone.utc)
    duration_secs = (finish - start).total_seconds()

    # Write output
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    if any_succeeded and unique_posts:
        output = {
            "schema_version": 1,
            "generated_at": finish.isoformat().replace("+00:00", "Z"),
            "run_id": run_id,
            "window_days": {"default": window_default, "youtube": window_youtube},
            "counts": counts,
            "posts": unique_posts,
        }
        with open(POSTS_PATH, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        logger.info("Wrote %d posts to %s", len(unique_posts), POSTS_PATH)
    elif any_succeeded:
        logger.info("No posts passed all filters; keeping existing posts.json")
    else:
        logger.error("All sources failed. Not overwriting posts.json.")

    report = {
        "run_id": run_id,
        "started_at": start.isoformat().replace("+00:00", "Z"),
        "finished_at": finish.isoformat().replace("+00:00", "Z"),
        "duration_seconds": round(duration_secs, 1),
        "total_posts": len(unique_posts),
        "sources": source_reports,
        "youtube_quota_used": source_reports.get("youtube", {}).get("quota_used", 0),
        "tier_a_people_count": len(tier_a_people),
        "tier_a_youtube_count": len(tier_a_youtube),
    }
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    logger.info("Run report written to %s (%.1fs)", REPORT_PATH, duration_secs)

    return unique_posts, report


def _apply_author_cap(posts, max_per_author):
    if max_per_author <= 0:
        return posts
    groups = defaultdict(list)
    no_handle = []
    for post in posts:
        handle = (post.get("author_handle") or "").strip().lower()
        if not handle:
            no_handle.append(post)
            continue
        key = (handle, post["platform"])
        groups[key].append(post)

    result = list(no_handle)
    for key, group in groups.items():
        ranked = sorted(group, key=lambda p: p["engagement"].get("primary") or 0, reverse=True)
        result.extend(ranked[:max_per_author])
    return result


def _apply_window(posts, default_days, youtube_days):
    now = datetime.now(timezone.utc)
    result = []
    for post in posts:
        if post.get("extra", {}).get("editor_pick"):
            result.append(post)
            continue
        days = youtube_days if post["platform"] == "youtube" else default_days
        cutoff = now - timedelta(days=days)

        posted_at = post.get("posted_at", "")
        if posted_at:
            try:
                dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        result.append(post)
    return result


if __name__ == "__main__":
    run()

# AI First SaaS Community — Social Collector

Collects public posts about AI SaaS from free APIs and writes `output/posts.json` for the WordPress plugin to import.

**Sources:** Hacker News, YouTube, Bluesky, Dev.to, Sheet Picks (editor-approved posts from any platform)  
**Not auto-collected:** X/Twitter, Reddit, LinkedIn (added manually via Sheet Picks or Quick Add), Product Hunt (competitor — blocked)

Runs on GitHub Actions every 12 hours. Zero cost.

---

## Setup

### 1. Publish your Tier A lists as CSV

Open the Google Sheet with your trusted sources. For each tab you use (People, YouTube):

1. Go to **File > Share > Publish to web**
2. Pick the tab, choose **CSV**, click **Publish**
3. Copy the URL

### 2. Get a YouTube Data API key

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project (or use an existing one)
3. Enable **YouTube Data API v3**
4. Create an **API key** and restrict it to YouTube Data API v3 only

### 3. Configure this repository

Go to your repo's **Settings > Secrets and variables > Actions**.

**Secrets** (Settings > Secrets > Actions > New repository secret):

| Name | Required | Value |
|------|----------|-------|
| `YOUTUBE_API_KEY` | Yes (without it YouTube is skipped) | Your YouTube Data API v3 key |
| `BSKY_HANDLE` | Optional | Your Bluesky handle (e.g. `yourname.bsky.social`) |
| `BSKY_APP_PASSWORD` | Optional | A Bluesky App Password (Settings > App Passwords) |

**Variables** (Settings > Variables > Actions > New repository variable):

| Name | Required | Value |
|------|----------|-------|
| `TIER_PEOPLE_CSV_URL` | Optional (without it, everyone is Tier B/C) | Published CSV URL for the People tab |
| `TIER_YOUTUBE_CSV_URL` | Optional (without it, no Tier A YouTube channels) | Published CSV URL for the YouTube tab |
| `TIER_SUBREDDITS_CSV_URL` | Optional (Reddit is disabled; for future use) | Published CSV URL for the Subreddits tab |
| `PULSE_APPROVED_CSV_URL` | Optional (without it, no editor picks) | Published CSV URL for the Approved Picks sheet (columns: id, platform, site_name, title, snippet, author_name, author_handle, author_url, post_url, posted_at, score, matched_tools, approved_at) |

### 4. Enable GitHub Actions

Go to **Actions** tab and enable workflows if prompted.

### 5. Run it

Click **Actions > Collect social posts > Run workflow** to test. The workflow also runs automatically at 00:17 and 12:17 UTC.

### 6. Tell WordPress where to find posts.json

In your WordPress admin, go to **Community > Settings > Social feed** and paste:

```
https://raw.githubusercontent.com/moinwp/community-data-collecting/main/output/posts.json
```

---

## Tuning

All thresholds live in `config/rules.yaml`. You can edit it directly in GitHub's web editor — no code changes needed.

Keyword lists (AI terms, product terms, banned words, known tools, blocked domains) are in `config/keywords.yaml`.

---

## How it works

1. Fetches posts from each source's free API
2. Applies relevance rules (must mention AI + product term, or a known tool)
3. Filters by engagement thresholds, language, banned content
4. Drops posts linking to blocked domains
5. Writes qualifying posts to `output/posts.json`
6. Commits changes (if any) back to the repo

WordPress pulls this file every 12 hours (offset by 1 hour).

---

## Repository structure

```
.github/workflows/collect.yml   — GitHub Actions workflow
collector/
  main.py                       — orchestrator
  common.py                     — shared utilities
  tiers.py                      — Tier A list loader
  sources/
    hackernews.py               — Hacker News (Algolia API)
    youtube.py                  — YouTube (Data API v3)
    bluesky.py                  — Bluesky (AT Protocol)
    devto.py                    — Dev.to (public API)
    reddit.py                   — Reddit RSS (disabled; blocked by Reddit)
    sheet_picks.py              — Editor-approved picks from Google Sheet
config/
  rules.yaml                   — all thresholds
  keywords.yaml                — keyword lists
cache/                          — cached tier lists, YouTube channel IDs
output/
  posts.json                   — the feed WordPress reads
  run-report.json              — stats from the last run
tests/                          — test suite
```

---

## Important notes

- This repo must be **public** so WordPress can read `posts.json` without a token
- The collector never calls X/Twitter, Reddit, or LinkedIn APIs (editor picks for those platforms come from the Approved Picks sheet)
- Product Hunt is blocked everywhere (competitor)
- If a source fails, the others still run
- If all sources fail, the previous `posts.json` is kept untouched
- YouTube quota budget: max 1,500 units per run (3,000/day out of the 10,000 free limit)

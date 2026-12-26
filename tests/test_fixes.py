import json
import os
import sys
import time
from unittest.mock import patch, MagicMock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")

from collector.common import load_keywords, load_rules, passes_relevance_gate


def _load_fixture(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return json.load(f)


def _default_keywords():
    return load_keywords(os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "keywords.yaml"))


def _default_rules():
    return load_rules(os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "rules.yaml"))


class TestPerAuthorCap:
    def test_cap_keeps_top_two(self):
        from collector.main import _apply_author_cap

        posts = [
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 100}},
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 300}},
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 200}},
            {"author_handle": "@bob", "platform": "hackernews", "engagement": {"primary": 50}},
        ]

        result = _apply_author_cap(posts, 2)
        alice_posts = [p for p in result if p["author_handle"] == "@alice"]
        assert len(alice_posts) == 2
        primaries = sorted([p["engagement"]["primary"] for p in alice_posts], reverse=True)
        assert primaries == [300, 200]

        bob_posts = [p for p in result if p["author_handle"] == "@bob"]
        assert len(bob_posts) == 1

    def test_cap_per_platform(self):
        from collector.main import _apply_author_cap

        posts = [
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 100}},
            {"author_handle": "@alice", "platform": "youtube", "engagement": {"primary": 200}},
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 300}},
            {"author_handle": "@alice", "platform": "youtube", "engagement": {"primary": 400}},
            {"author_handle": "@alice", "platform": "hackernews", "engagement": {"primary": 50}},
        ]

        result = _apply_author_cap(posts, 2)
        hn = [p for p in result if p["platform"] == "hackernews"]
        yt = [p for p in result if p["platform"] == "youtube"]
        assert len(hn) == 2
        assert len(yt) == 2

    def test_cap_no_handle_not_grouped(self):
        from collector.main import _apply_author_cap

        posts = [
            {"author_handle": "", "platform": "hackernews", "engagement": {"primary": 10}},
            {"author_handle": "", "platform": "hackernews", "engagement": {"primary": 20}},
            {"author_handle": "", "platform": "hackernews", "engagement": {"primary": 30}},
        ]

        result = _apply_author_cap(posts, 2)
        assert len(result) == 3

    def test_max_per_author_in_rules(self):
        rules = _default_rules()
        assert rules.get("max_per_author") == 2


class TestYouTubeRelevance:
    def test_irrelevant_video_rejected(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_goodbye",
            "title": "goodbye.",
            "description": "I have an important announcement about the future.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT18M30S",
            "views": 85000,
            "likes": 4000,
            "comments": 620,
            "subscriber_count": 500000,
            "channel_handle": "liamottley",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason == "not_relevant"

    def test_relevant_video_passes(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_good",
            "title": "How to Build an AI SaaS Product with LangChain",
            "description": "Build an AI-powered SaaS application using LangChain and OpenAI.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT22M15S",
            "views": 250000,
            "likes": 12000,
            "comments": 180,
            "subscriber_count": 500000,
            "channel_handle": "aiedu",
            "is_tier_a": False,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason is None


class TestYouTubeClickbait:
    def test_all_caps_stop(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("STOP Using ChatGPT Wrong!", keywords, 50000) is True

    def test_all_caps_never(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("You Should NEVER Do This With AI", keywords, 50000) is True

    def test_all_caps_free(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("FREE AI Tool That Replaces Everything", keywords, 50000) is True

    def test_the_only(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("The ONLY AI Tool You Need?", keywords, 50000) is True

    def test_insane(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("This Insane AI Agent Builds Apps", keywords, 50000) is True

    def test_in_seconds(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("Build an AI App in Seconds", keywords, 50000) is True

    def test_game_changer(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("This AI Tool is a Game Changer", keywords, 50000) is True

    def test_review_under_100k_subs(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("Claude AI Detailed Review", keywords, 50000) is True

    def test_review_over_100k_subs_passes(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("Claude AI Detailed Review", keywords, 200000) is False

    def test_normal_title_passes(self):
        from collector.sources.youtube import _is_clickbait_title
        keywords = _default_keywords()
        assert _is_clickbait_title("How to Build an AI SaaS Product", keywords, 50000) is False

    def test_clickbait_rejected_in_filter(self):
        from collector.sources.youtube import _filter_video
        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_cb",
            "title": "STOP Using ChatGPT Wrong! The ONLY AI Tool You Need?",
            "description": "AI SaaS tool for automation that will change everything.",
            "published_at": "2026-12-19T08:00:00Z",
            "duration_iso": "PT12M00S",
            "views": 500000,
            "likes": 20000,
            "comments": 300,
            "subscriber_count": 50000,
            "channel_handle": "clickbaiter",
            "is_tier_a": False,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason == "clickbait_title"

    def test_tier_a_bypasses_clickbait(self):
        from collector.sources.youtube import _filter_video
        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_tiera_cb",
            "title": "STOP Using AI Wrong - Game Changer tool",
            "description": "AI SaaS tool for automation.",
            "published_at": "2026-12-19T08:00:00Z",
            "duration_iso": "PT12M00S",
            "views": 10000,
            "likes": 500,
            "comments": 60,
            "subscriber_count": 500000,
            "channel_handle": "trusted",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason is None


class TestRelevanceTightening:
    def test_claude_alone_needs_product_term(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("Claude is amazing", keywords)
        assert relevant is False

    def test_openai_alone_needs_product_term(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("OpenAI released something", keywords)
        assert relevant is False

    def test_claude_with_product_term_passes(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("Claude launched a new API feature", keywords)
        assert relevant is True

    def test_chatgpt_as_known_tool_passes_alone(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("How to use ChatGPT for coding", keywords)
        assert relevant is True

    def test_claude_code_as_known_tool_passes(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("Claude Code makes development faster", keywords)
        assert relevant is True

    def test_cursor_as_known_tool_passes(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate("Cursor is better than expected", keywords)
        assert relevant is True

    def test_deepmind_in_ai_terms(self):
        keywords = _default_keywords()
        assert "DeepMind" in keywords["ai_terms"]
        assert "DeepMind" not in keywords.get("known_tools", [])

    def test_anthropic_in_ai_terms(self):
        keywords = _default_keywords()
        assert "Anthropic" in keywords["ai_terms"]
        assert "Anthropic" not in keywords.get("known_tools", [])

    def test_model_names_not_in_known_tools(self):
        keywords = _default_keywords()
        known = keywords.get("known_tools", [])
        for name in ["Claude", "Gemini", "OpenAI", "Anthropic"]:
            assert name not in known, f"{name} should not be in known_tools"


class TestDevToRetry:
    def test_429_retry_with_retry_after(self):
        from collector.sources import devto

        call_count = {"n": 0}

        def mock_get(url, params=None, timeout=None):
            call_count["n"] += 1
            resp = MagicMock()
            if call_count["n"] == 1:
                resp.status_code = 429
                resp.headers = {"Retry-After": "1"}
                resp.raise_for_status.side_effect = None
            else:
                resp.status_code = 200
                resp.headers = {}
                resp.raise_for_status = MagicMock()
                resp.json.return_value = [
                    {
                        "id": 1,
                        "title": "AI SaaS Agent Tutorial",
                        "description": "Build AI agents for SaaS automation",
                        "url": "https://dev.to/test/ai-saas",
                        "published_at": "2026-12-20T10:00:00Z",
                        "tag_list": ["ai", "llm"],
                        "positive_reactions_count": 50,
                        "comments_count": 10,
                        "reading_time_minutes": 5,
                        "user": {"name": "Test", "username": "test"},
                    }
                ]
            return resp

        with patch("collector.sources.devto.requests.get", side_effect=mock_get), \
             patch("collector.sources.devto.time.sleep") as mock_sleep:
            articles = devto._fetch_tag("ai")

        assert call_count["n"] == 2
        mock_sleep.assert_called_once_with(1)
        assert len(articles) == 1

    def test_rate_limit_between_tags(self):
        from collector.sources import devto

        keywords = _default_keywords()
        rules = _default_rules()
        rules["devto"]["tags"] = ["ai", "llm"]

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            resp.json.return_value = []
            return resp

        with patch("collector.sources.devto.requests.get", side_effect=mock_get), \
             patch("collector.sources.devto.time.sleep") as mock_sleep:
            devto.collect(rules, keywords)

        mock_sleep.assert_called_once_with(1.5)


class TestTierARelaxedRelevance:
    def test_tier_a_needs_only_ai_term(self):
        keywords = _default_keywords()
        relevant, matched = passes_relevance_gate(
            "What the Hell Is Anthropic Doing?", keywords, ai_only=True
        )
        assert relevant is True
        assert "Anthropic" in matched

    def test_tier_a_still_rejects_no_ai_term(self):
        keywords = _default_keywords()
        relevant, _ = passes_relevance_gate("goodbye.", keywords, ai_only=True)
        assert relevant is False

    def test_non_tier_a_still_needs_product_term(self):
        keywords = _default_keywords()
        relevant, _ = passes_relevance_gate(
            "What the Hell Is Anthropic Doing?", keywords, ai_only=False
        )
        assert relevant is False

    def test_matthew_berman_tier_a_youtube(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_berman",
            "title": "What the Hell Is Anthropic Doing?",
            "description": "Let's talk about Anthropic and their latest moves in AI.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT20M00S",
            "views": 150000,
            "likes": 8000,
            "comments": 400,
            "subscriber_count": 800000,
            "channel_handle": "matthewberman",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason is None

    def test_liam_ottley_goodbye_still_rejected(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules()

        video = {
            "video_id": "vid_goodbye",
            "title": "goodbye.",
            "description": "I have an important announcement about the future.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT18M30S",
            "views": 85000,
            "likes": 4000,
            "comments": 620,
            "subscriber_count": 500000,
            "channel_handle": "liamottley",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules.get("youtube", {}), keywords, set())
        assert reason == "not_relevant"

    def test_bluesky_tier_a_relaxed(self):
        from collector.sources.bluesky import _filter_post
        from collector.tiers import is_tier_a_bluesky

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        tier_a_people = [
            {"name": "AI Builder", "bluesky_handle": "aibuilder.bsky.social"},
        ]

        item = {
            "text": "Anthropic just announced something huge",
            "post_url": "https://bsky.app/profile/aibuilder.bsky.social/post/abc",
            "author_handle": "aibuilder.bsky.social",
            "created_at": "2026-12-22T10:00:00Z",
            "likes": 20,
            "reposts": 5,
        }

        from datetime import datetime, timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)

        reason = _filter_post(item, cutoff, keywords, rules, tier_a_people)
        assert reason is None


class TestYouTubeTieredLikeRatio:
    def test_tier_a_uses_lower_like_ratio(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_tier_a_ratio",
            "title": "My deep dive into OpenAI's latest model",
            "description": "OpenAI released a new model and I tested it.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT25M00S",
            "views": 200000,
            "likes": 3500,
            "comments": 300,
            "subscriber_count": 1000000,
            "channel_handle": "tier_a_channel",
            "is_tier_a": True,
        }
        assert video["likes"] / video["views"] == 0.0175
        reason = _filter_video(video, rules, keywords, set())
        assert reason is None

    def test_discovery_uses_higher_like_ratio(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_disc_ratio",
            "title": "New AI SaaS tool for automation",
            "description": "AI SaaS product launch review.",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT20M00S",
            "views": 50000,
            "likes": 900,
            "comments": 60,
            "subscriber_count": 200000,
            "channel_handle": "discovery_channel",
        }
        assert video["likes"] / video["views"] == 0.018
        reason = _filter_video(video, rules, keywords, set())
        assert reason == "low_like_ratio"


class TestBlueskyTierC:
    def test_low_follower_gets_tier_c(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        item = {
            "text": "AI SaaS tool for workflow automation",
            "post_url": "https://bsky.app/profile/newuser.bsky.social/post/abc",
            "author_handle": "newuser.bsky.social",
            "author_name": "New User",
            "author_did": "did:plc:new",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 160,
            "reposts": 20,
            "replies": 5,
            "_follower_count": 500,
        }

        post = _to_post(item, [], keywords, rules)
        assert post["author_tier"] == "C"

    def test_high_follower_gets_tier_b(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        item = {
            "text": "AI SaaS tool for workflow automation",
            "post_url": "https://bsky.app/profile/popular.bsky.social/post/def",
            "author_handle": "popular.bsky.social",
            "author_name": "Popular User",
            "author_did": "did:plc:popular",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 50,
            "reposts": 15,
            "replies": 10,
            "_follower_count": 5000,
        }

        post = _to_post(item, [], keywords, rules)
        assert post["author_tier"] == "B"

    def test_tier_a_gets_tier_a(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        tier_a_people = [
            {"name": "AI Builder", "bluesky_handle": "aibuilder.bsky.social"},
        ]

        item = {
            "text": "AI SaaS tool for workflow automation",
            "post_url": "https://bsky.app/profile/aibuilder.bsky.social/post/xyz",
            "author_handle": "aibuilder.bsky.social",
            "author_name": "AI Builder",
            "author_did": "did:plc:abc",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 20,
            "reposts": 5,
            "replies": 3,
            "_follower_count": 0,
        }

        post = _to_post(item, tier_a_people, keywords, rules)
        assert post["author_tier"] == "A"


class TestBlueskyMatchedKeywords:
    def test_matched_keywords_populated(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        item = {
            "text": "AI SaaS tool for workflow automation with ChatGPT",
            "post_url": "https://bsky.app/profile/test.bsky.social/post/abc",
            "author_handle": "test.bsky.social",
            "author_name": "Tester",
            "author_did": "did:plc:test",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 160,
            "reposts": 20,
            "replies": 5,
            "_follower_count": 500,
        }

        post = _to_post(item, [], keywords, rules)
        assert len(post["matched_keywords"]) > 0

    def test_hn_matched_keywords_populated(self):
        from collector.sources.hackernews import _to_post

        keywords = _default_keywords()

        item = {
            "objectID": "12345",
            "title": "Show HN: AI-powered SaaS tool for automation",
            "author": "testuser",
            "points": 100,
            "num_comments": 50,
            "created_at": "2026-12-20T10:00:00Z",
            "url": "",
        }

        post = _to_post(item, "show_hn", keywords)
        assert len(post["matched_keywords"]) > 0


class TestYouTubeMatchedKeywords:
    def test_youtube_matched_keywords_populated(self):
        from collector.sources.youtube import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_test",
            "title": "How to Build an AI SaaS Product",
            "description": "Learn to build AI-powered SaaS apps with LangChain.",
            "published_at": "2026-12-18T14:00:00Z",
            "channel_id": "ch_test",
            "channel_title": "Test Channel",
            "channel_handle": "testchannel",
            "is_tier_a": False,
            "views": 250000,
            "likes": 12000,
            "comments": 180,
            "subscriber_count": 500000,
        }

        post = _to_post(video, set(), rules, keywords)
        assert len(post["matched_keywords"]) > 0


class TestYouTubeTierThresholds:
    def test_tier_b_requires_100k_subs(self):
        from collector.sources.youtube import _to_post

        rules = _default_rules().get("youtube", {})
        keywords = _default_keywords()

        video_90k = {
            "video_id": "vid_90k",
            "title": "AI SaaS Automation Tool",
            "description": "AI SaaS tool for developers.",
            "channel_handle": "midchannel",
            "is_tier_a": False,
            "subscriber_count": 90000,
            "views": 100000, "likes": 5000, "comments": 100,
        }

        video_120k = {
            "video_id": "vid_120k",
            "title": "AI SaaS Automation Tool",
            "description": "AI SaaS tool for developers.",
            "channel_handle": "bigchannel",
            "is_tier_a": False,
            "subscriber_count": 120000,
            "views": 100000, "likes": 5000, "comments": 100,
        }

        post_90k = _to_post(video_90k, set(), rules, keywords)
        post_120k = _to_post(video_120k, set(), rules, keywords)

        assert post_90k["author_tier"] == "C"
        assert post_120k["author_tier"] == "B"


class TestYouTubeThumbnail:
    def test_thumbnail_in_extra(self):
        from collector.sources.youtube import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_thumb",
            "title": "AI SaaS tool automation demo",
            "description": "AI SaaS product launch review.",
            "published_at": "2026-12-18T14:00:00Z",
            "channel_title": "Test Channel",
            "channel_handle": "testchannel",
            "is_tier_a": False,
            "views": 250000,
            "likes": 12000,
            "comments": 180,
            "subscriber_count": 500000,
            "thumbnail_url": "https://i.ytimg.com/vi/vid_thumb/mqdefault.jpg",
        }

        post = _to_post(video, set(), rules, keywords)
        assert post["extra"]["thumbnail_url"] == "https://i.ytimg.com/vi/vid_thumb/mqdefault.jpg"

    def test_non_ytimg_url_rejected(self):
        from collector.sources.youtube import _enrich_videos
        from unittest.mock import patch, MagicMock

        api_response = {
            "items": [{
                "id": "vid_bad",
                "snippet": {
                    "title": "Test",
                    "description": "",
                    "publishedAt": "2026-12-18T14:00:00Z",
                    "channelId": "ch1",
                    "channelTitle": "Chan",
                    "customUrl": "chan",
                    "thumbnails": {
                        "medium": {"url": "https://evil.com/img.jpg"},
                    },
                },
                "statistics": {"viewCount": "1000", "likeCount": "50"},
                "contentDetails": {"duration": "PT10M"},
            }],
        }
        channel_response = {"items": [{"id": "ch1", "statistics": {"subscriberCount": "1000"}}]}

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            if "channels" in url:
                resp.json.return_value = channel_response
            else:
                resp.json.return_value = api_response
            return resp

        videos = [{"video_id": "vid_bad", "channel_handle": "chan", "is_tier_a": False}]
        quota = {"used": 0}

        with patch("collector.sources.youtube.requests.get", side_effect=mock_get):
            enriched = _enrich_videos("fake_key", videos, quota, 100)

        assert enriched[0]["thumbnail_url"] == ""

    def test_missing_thumbnail_empty_string(self):
        from collector.sources.youtube import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_no_thumb",
            "title": "AI SaaS tool test",
            "description": "AI SaaS product demo.",
            "published_at": "2026-12-18T14:00:00Z",
            "channel_title": "Test",
            "channel_handle": "test",
            "is_tier_a": False,
            "views": 250000,
            "likes": 12000,
            "comments": 180,
            "subscriber_count": 500000,
        }

        post = _to_post(video, set(), rules, keywords)
        assert post["extra"]["thumbnail_url"] == ""


class TestYouTubeSnippetCleaning:
    def test_sponsor_lines_removed(self):
        from collector.sources.youtube import _clean_description

        desc = (
            "Try Grok Bot, the sponsor of this video \U0001f449 https://tinyurl.com/2enztd3d\n"
            "Join My Newsletter for Regular AI Updates: https://thematthewberman.com\n"
            "\n"
            "In this video I break down what Anthropic is doing and why it matters."
        )
        cleaned = _clean_description(desc)
        assert "sponsor" not in cleaned.lower()
        assert "https://" not in cleaned
        assert "Anthropic" in cleaned

    def test_lambda_sponsor_removed(self):
        from collector.sources.youtube import _clean_description

        desc = (
            "\u2764\ufe0f Check out Lambda here and sign up for their GPU Cloud: https://lambda.com/papers\n"
            "\U0001f4dd Qwen 4 35B is a great model for local use."
        )
        cleaned = _clean_description(desc)
        assert "Lambda" not in cleaned
        assert "Qwen 4" in cleaned

    def test_all_promo_returns_empty(self):
        from collector.sources.youtube import _clean_description

        desc = (
            "Subscribe to my channel!\n"
            "Check out https://example.com for more\n"
            "\U0001f449 Patreon link below"
        )
        cleaned = _clean_description(desc)
        assert cleaned == ""

    def test_clean_snippet_in_to_post(self):
        from collector.sources.youtube import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_sponsor",
            "title": "What the Hell Is Anthropic Doing?",
            "description": (
                "Try Grok Bot, the sponsor of this video \U0001f449 https://tinyurl.com/2enztd3d\n"
                "Join My Newsletter: https://thematthewberman.com\n"
                "\n"
                "In this video I break down what Anthropic is doing and why it matters.\n"
                "They've been making some wild moves lately."
            ),
            "published_at": "2026-12-18T14:00:00Z",
            "channel_title": "Matthew Berman",
            "channel_handle": "matthewberman",
            "is_tier_a": True,
            "views": 150000,
            "likes": 8000,
            "comments": 400,
            "subscriber_count": 800000,
        }

        post = _to_post(video, set(), rules, keywords)
        assert "https://" not in post["snippet"]
        assert "sponsor" not in post["snippet"].lower()
        assert "Anthropic" in post["snippet"]


class TestBlueskySnippetAfterTitle:
    def test_snippet_does_not_duplicate_title(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        item = {
            "text": (
                "My review of Claude Opus and Sonnet 5.6 - Opus seems to have caught up with "
                "GPT-6.3 Astra on video captioning. The improvements in multimodal reasoning "
                "are impressive across the board."
            ),
            "post_url": "https://bsky.app/profile/reviewer.bsky.social/post/abc",
            "author_handle": "reviewer.bsky.social",
            "author_name": "Reviewer",
            "author_did": "did:plc:rev",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 20,
            "reposts": 5,
            "replies": 3,
            "_follower_count": 5000,
        }

        post = _to_post(item, [], keywords, rules)
        title_base = post["title"].rstrip("\u2026").rstrip()
        if post["snippet"]:
            assert not post["snippet"].startswith(title_base[:30])

    def test_short_post_empty_snippet(self):
        from collector.sources.bluesky import _to_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        item = {
            "text": "Claude Opus 5.6 is incredible.",
            "post_url": "https://bsky.app/profile/short.bsky.social/post/xyz",
            "author_handle": "short.bsky.social",
            "author_name": "Short",
            "author_did": "did:plc:short",
            "created_at": "2026-12-20T10:00:00Z",
            "likes": 20,
            "reposts": 5,
            "replies": 3,
            "_follower_count": 5000,
        }

        post = _to_post(item, [], keywords, rules)
        assert post["title"]
        assert post["snippet"] == ""


class TestBannedWordsExpanded:
    def test_product_hunt_in_title_banned(self):
        from collector.common import has_banned_content

        keywords = _default_keywords()
        assert has_banned_content("Our Product Hunt Demo Was Amazing", keywords)

    def test_producthunt_in_text_banned(self):
        from collector.common import has_banned_content

        keywords = _default_keywords()
        assert has_banned_content("We launched on producthunt last week", keywords)

    def test_remove_guardrails_banned(self):
        from collector.common import has_banned_content

        keywords = _default_keywords()
        assert has_banned_content("here's how to remove guardrails from any AI", keywords)

    def test_jailbreak_banned(self):
        from collector.common import has_banned_content

        keywords = _default_keywords()
        assert has_banned_content("New jailbreak technique for LLMs", keywords)

    def test_uncensored_banned(self):
        from collector.common import has_banned_content

        keywords = _default_keywords()
        assert has_banned_content("Run uncensored models locally", keywords)

    def test_remove_guardrails_youtube_filter(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_guardrails",
            "title": "here's how to remove ALL guardrails...",
            "description": "Launch your own 24/7 private Hermes Agent",
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT20M00S",
            "views": 150000,
            "likes": 8000,
            "comments": 400,
            "subscriber_count": 800000,
            "channel_handle": "somechannel",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules, keywords, set())
        assert reason == "banned_content"

    def test_product_hunt_devto_filter(self):
        from collector.sources.devto import _filter_article

        keywords = _default_keywords()
        rules = _default_rules().get("devto", {})

        article = {
            "title": "Our Product Hunt Demo Took Blender and Claude",
            "description": "How we built our demo",
            "published_at": "2026-12-20T10:00:00Z",
            "positive_reactions_count": 50,
            "comments_count": 10,
            "reading_time_minutes": 5,
            "tag_list": ["ai", "startup"],
            "url": "https://dev.to/test/product-hunt-demo",
        }

        from datetime import datetime, timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=14)

        reason = _filter_article(article, cutoff, rules, keywords, ["ai", "llm", "agents"])
        assert reason == "banned_content"


class TestTierARelevanceScoping:
    def test_youtube_tier_a_uses_200_chars(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_scope",
            "title": "The future of game development",
            "description": (
                "x" * 200
                + " Anthropic is changing the game with their latest AI model."
            ),
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT25M00S",
            "views": 200000,
            "likes": 10000,
            "comments": 300,
            "subscriber_count": 1000000,
            "channel_handle": "tier_a_chan",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules, keywords, set())
        assert reason == "not_relevant"

    def test_youtube_tier_a_within_200_chars_passes(self):
        from collector.sources.youtube import _filter_video

        keywords = _default_keywords()
        rules = _default_rules().get("youtube", {})

        video = {
            "video_id": "vid_scope_ok",
            "title": "The future of game development",
            "description": "OpenAI Voyager is a new AI model for game NPCs. " + "x" * 300,
            "published_at": "2026-12-18T14:00:00Z",
            "duration_iso": "PT25M00S",
            "views": 200000,
            "likes": 10000,
            "comments": 300,
            "subscriber_count": 1000000,
            "channel_handle": "tier_a_chan",
            "is_tier_a": True,
        }

        reason = _filter_video(video, rules, keywords, set())
        assert reason is None

    def test_bluesky_tier_a_200_char_scope(self):
        from collector.sources.bluesky import _filter_post

        keywords = _default_keywords()
        rules = _default_rules().get("bluesky", {})

        tier_a_people = [
            {"name": "Long Post", "bluesky_handle": "longpost.bsky.social"},
        ]

        item = {
            "text": "x" * 200 + " Anthropic just announced something huge today.",
            "post_url": "https://bsky.app/profile/longpost.bsky.social/post/abc",
            "author_handle": "longpost.bsky.social",
            "created_at": "2026-12-22T10:00:00Z",
            "likes": 20,
            "reposts": 5,
        }

        from datetime import datetime, timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)

        reason = _filter_post(item, cutoff, keywords, rules, tier_a_people)
        assert reason == "not_relevant"


class TestRedditRSS:
    """Tests for the Reddit RSS source."""

    def _load_rss_fixture(self):
        with open(os.path.join(FIXTURES, "reddit_rss.xml")) as f:
            return f.read()

    def test_parse_rss_extracts_items(self):
        from collector.sources.reddit import _parse_rss
        xml_text = self._load_rss_fixture()
        items = _parse_rss(xml_text, "artificial")
        assert len(items) == 5
        assert items[0]["title"] == "OpenAI releases new API features for enterprise automation workflows"
        assert items[0]["author"] == "AIResearcher"
        assert items[0]["subreddit"] == "artificial"
        assert items[0]["feed_rank"] == 1

    def test_parse_rss_strips_u_prefix(self):
        from collector.sources.reddit import _parse_rss
        xml_text = self._load_rss_fixture()
        items = _parse_rss(xml_text, "artificial")
        for item in items:
            assert not item["author"].startswith("/u/")

    def test_parse_rss_respects_max_5(self):
        from collector.sources.reddit import _parse_rss
        xml_text = self._load_rss_fixture()
        items = _parse_rss(xml_text, "artificial")
        assert len(items) <= 5

    def test_filter_rejects_help_request(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "Which AI tool should I use for my SaaS startup?", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "help_request"

    def test_filter_rejects_recommendation_request(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "Any recommendations for an AI workflow automation tool?", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "help_request"

    def test_filter_rejects_self_promo(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "I built an AI SaaS tool for document automation workflows", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "self_promotion"

    def test_filter_rejects_rant_drama(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "AI companies are the worst scam of this decade, avoid them", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "rant_drama"

    def test_filter_rejects_banned_content(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "crypto airdrop for AI tokens FREE giveaway", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "banned_content"

    def test_filter_rejects_short_title(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "AI is cool", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "title_too_short"

    def test_filter_rejects_not_relevant(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "My cat did something really funny today, check this out", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "not_relevant"

    def test_filter_passes_relevant_post(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {
            "title": "OpenAI releases new API features for enterprise automation workflows",
            "url": "https://www.reddit.com/r/artificial/comments/abc123/test/",
            "content_html": "<p>New features for SaaS integration with OpenAI API.</p>",
        }
        assert _filter_item(item, keywords, rules) is None

    def test_to_post_structure(self):
        from collector.sources.reddit import _to_post
        keywords = _default_keywords()
        item = {
            "title": "Anthropic launches new Claude developer platform with improved API tooling",
            "url": "https://www.reddit.com/r/artificial/comments/mno345/anthropic_launches_platform/",
            "content_html": "<p>Anthropic has launched improvements to their API.</p>",
            "updated": "2026-12-24T08:00:00+00:00",
            "author": "TechJournalist",
            "subreddit": "artificial",
            "feed_rank": 5,
        }
        post = _to_post(item, keywords)
        assert post["platform"] == "reddit"
        assert post["author_tier"] == "B"
        assert post["author_handle"] == "u/TechJournalist"
        assert post["engagement"]["primary"] == 1
        assert post["extra"]["feed_rank"] == 5
        assert post["extra"]["subreddit"] == "artificial"

    def test_engagement_scoring_by_rank(self):
        from collector.sources.reddit import _to_post
        keywords = _default_keywords()
        for rank in range(1, 6):
            item = {
                "title": "Test post about AI and SaaS tools",
                "url": f"https://www.reddit.com/r/test/comments/{rank}/",
                "content_html": "",
                "updated": "",
                "author": "user",
                "subreddit": "test",
                "feed_rank": rank,
            }
            post = _to_post(item, keywords)
            assert post["engagement"]["primary"] == 6 - rank

    def test_collect_with_fixture(self):
        from collector.sources.reddit import collect, _parse_rss
        keywords = _default_keywords()
        rules = _default_rules()
        xml_text = self._load_rss_fixture()

        with patch("collector.sources.reddit._fetch_rss") as mock_fetch:
            mock_fetch.return_value = _parse_rss(xml_text, "artificial")
            posts, report = collect(rules, keywords, [{"name": "artificial"}])

        assert report["fetched"] == 5
        assert report["kept"] >= 1
        assert report["kept"] <= 5
        for post in posts:
            assert post["platform"] == "reddit"
            assert post["author_tier"] == "B"

    def test_collect_handles_403(self):
        from collector.sources.reddit import collect, _RedditBlocked

        keywords = _default_keywords()
        rules = _default_rules()

        with patch("collector.sources.reddit._fetch_rss") as mock_fetch:
            mock_fetch.side_effect = _RedditBlocked(403)
            posts, report = collect(rules, keywords, [{"name": "artificial"}])

        assert posts == []
        assert "HTTP 403" in report["errors"][0]

    def test_collect_handles_404(self):
        from collector.sources.reddit import collect, _RedditBlocked

        keywords = _default_keywords()
        rules = _default_rules()

        with patch("collector.sources.reddit._fetch_rss") as mock_fetch:
            mock_fetch.side_effect = _RedditBlocked(404)
            posts, report = collect(rules, keywords, [{"name": "artificial"}])

        assert posts == []
        assert "HTTP 404" in report["errors"][0]

    def test_collect_handles_429(self):
        from collector.sources.reddit import collect, _RedditBlocked

        keywords = _default_keywords()
        rules = _default_rules()

        with patch("collector.sources.reddit._fetch_rss") as mock_fetch:
            mock_fetch.side_effect = _RedditBlocked(429)
            posts, report = collect(rules, keywords, [{"name": "artificial"}])

        assert posts == []
        assert "HTTP 429" in report["errors"][0]

    def test_collect_no_subreddits(self):
        from collector.sources.reddit import collect
        keywords = _default_keywords()
        rules = _default_rules()
        posts, report = collect(rules, keywords, [])
        assert posts == []
        assert "No subreddits configured" in report["errors"][0]

    def test_load_subreddits_fallback(self):
        from collector.sources.reddit import load_subreddits
        rules = _default_rules()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TIER_SUBREDDITS_CSV_URL", None)
            subs = load_subreddits(rules)
        assert len(subs) > 0
        assert all("name" in s for s in subs)

    def test_filter_rejects_should_i_use(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "OpenAI vs Anthropic: should I use Claude or ChatGPT for SaaS automation?", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "help_request"

    def test_filter_rejects_alternatives_to(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "Best alternatives to ChatGPT for AI-powered SaaS development tools", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "help_request"

    def test_filter_rejects_my_startup(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "How I used AI agents to scale my startup's SaaS automation pipeline", "url": "", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "self_promotion"

    def test_filter_rejects_blocked_domain(self):
        from collector.sources.reddit import _filter_item
        keywords = _default_keywords()
        rules = _default_rules().get("reddit", {})
        item = {"title": "New AI tool for SaaS automation launches today", "url": "https://producthunt.com/posts/test", "content_html": ""}
        assert _filter_item(item, keywords, rules) == "blocked_domain"

    def test_canonical_url_old_reddit(self):
        from collector.common import canonicalize_url
        url = "https://old.reddit.com/r/artificial/comments/abc123/test/"
        canonical = canonicalize_url(url)
        assert "old.reddit.com" not in canonical
        assert "www.reddit.com" in canonical


class TestRedditIntegration:
    """Test Reddit integration in main.py."""

    def test_main_imports_reddit(self):
        from collector.sources import reddit
        assert hasattr(reddit, "collect")
        assert hasattr(reddit, "load_subreddits")

    def test_reddit_in_rules_yaml(self):
        rules = _default_rules()
        assert "reddit" in rules
        assert "subreddits" in rules["reddit"]
        assert len(rules["reddit"]["subreddits"]) > 0

    def test_reddit_patterns_in_keywords(self):
        keywords = _default_keywords()
        assert "reddit_help_patterns" in keywords
        assert "reddit_selfpromo_patterns" in keywords
        assert "reddit_drama_patterns" in keywords
        assert len(keywords["reddit_help_patterns"]) > 0


class TestSheetPicks:
    """Tests for the sheet_picks source."""

    def _fixture_csv(self):
        with open(os.path.join(FIXTURES, "sheet_picks.csv")) as f:
            return f.read()

    def test_missing_variable_skips_quietly(self):
        from collector.sources.sheet_picks import collect
        keywords = _default_keywords()
        rules = _default_rules()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PULSE_APPROVED_CSV_URL", None)
            posts, report = collect(rules, keywords)
        assert posts == []
        assert "not configured" in report["errors"][0]

    def test_bad_csv_fetch_skips_quietly(self):
        from collector.sources.sheet_picks import collect
        keywords = _default_keywords()
        rules = _default_rules()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/bad"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_get.side_effect = requests.exceptions.ConnectionError("fail")
                posts, report = collect(rules, keywords)
        assert posts == []
        assert "fetch failed" in report["errors"][0]

    def test_old_approvals_skipped(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        titles = [p["title"] for p in posts]
        assert "Old approved post from last month" not in titles
        assert report["rejected"].get("old_approval", 0) >= 1

    def test_missing_url_and_title_skipped(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        assert report["rejected"].get("no_title", 0) >= 1
        assert report["rejected"].get("no_url", 0) >= 1

    def test_blocked_domain_filtered(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        urls = [p["post_url"] for p in posts]
        assert not any("producthunt.com" in u for u in urls)
        assert report["rejected"].get("blocked_domain", 0) >= 1

    def test_web_post_has_site_name(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        web_posts = [p for p in posts if p["platform"] == "web"]
        assert len(web_posts) >= 1
        verge = [p for p in web_posts if "Copilot" in p["title"]]
        assert len(verge) == 1
        assert verge[0]["extra"]["site_name"] == "The Verge"

    def test_editor_pick_fields(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        for post in posts:
            assert post["extra"]["editor_pick"] is True
            assert post["extra"]["engagement_percentile"] == 0.8
            assert "inbox_id" in post["extra"]
            assert post["engagement"]["primary"] is None
            assert post["engagement"]["likes"] is None

    def test_matched_tools_split(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, report = collect(rules=_default_rules(), keywords=_default_keywords())
        claude_post = [p for p in posts if "Claude Code" in p["title"]]
        assert len(claude_post) == 1
        assert claude_post[0]["extra"]["matched_tools"] == ["claude code", "claude"]

    def test_duplicate_url_sheet_picks_wins(self):
        from collector.common import make_post, canonicalize_url
        from collector.sources.sheet_picks import collect as sp_collect

        csv_text = self._fixture_csv()
        dup_url = "https://www.reddit.com/r/ClaudeAI/comments/abc123/claude_code_multi_file/"
        canonical = canonicalize_url(dup_url)

        hn_post = make_post(
            platform="hackernews",
            post_url=dup_url,
            canonical_url=canonical,
            title="Claude Code update",
            snippet="",
            author_name="hn_user",
            author_handle="",
            author_url="",
            author_tier="B",
            author_kind="person",
            posted_at="2026-12-20T10:00:00Z",
            engagement={"primary": 100, "comments": 50, "likes": None, "shares": None, "views": None},
        )

        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                sp_posts, _ = sp_collect(rules=_default_rules(), keywords=_default_keywords())

        all_posts = sp_posts + [hn_post]
        seen = set()
        unique = []
        for p in all_posts:
            if p["uid"] not in seen:
                seen.add(p["uid"])
                unique.append(p)

        matches = [p for p in unique if p["canonical_url"] == canonical]
        assert len(matches) == 1
        assert matches[0]["extra"].get("editor_pick") is True

    def test_platform_passthrough(self):
        from collector.sources.sheet_picks import collect
        csv_text = self._fixture_csv()
        with patch.dict(os.environ, {"PULSE_APPROVED_CSV_URL": "https://example.com/csv"}):
            with patch("collector.sources.sheet_picks.requests.get") as mock_get:
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = csv_text
                mock_resp.raise_for_status = MagicMock()
                mock_get.return_value = mock_resp
                posts, _ = collect(rules=_default_rules(), keywords=_default_keywords())
        platforms = {p["platform"] for p in posts}
        assert "reddit" in platforms
        assert "x" in platforms
        assert "web" in platforms
        assert "linkedin" in platforms

    def test_no_engagement_thresholds(self):
        from collector.sources.sheet_picks import _filter_row
        keywords = _default_keywords()
        from datetime import datetime, timezone
        cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
        row = {
            "post_url": "https://example.com/post",
            "title": "Some post with zero engagement",
            "approved_at": "2026-12-24T10:00:00Z",
        }
        assert _filter_row(row, keywords, cutoff) is None


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])

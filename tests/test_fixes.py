import json
import os
import sys
import time
from unittest.mock import patch, MagicMock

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


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])

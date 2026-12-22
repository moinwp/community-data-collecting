import json
import os
import sys
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")

from collector.common import load_keywords, load_rules


def _load_fixture(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return json.load(f)


def _default_keywords():
    return load_keywords(os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "keywords.yaml"))


def _default_rules():
    return load_rules(os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "rules.yaml"))


class TestHackerNews:
    def test_collect_filters_correctly(self):
        from collector.sources import hackernews

        fixture = _load_fixture("hn_search.json")
        keywords = _default_keywords()
        rules = _default_rules()

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = fixture
            return resp

        with patch("collector.sources.hackernews.requests.get", side_effect=mock_get):
            posts, report = hackernews.collect(rules, keywords)

        # Should keep the AI/SaaS posts and reject banned/irrelevant/blocked
        kept_titles = {p["title"] for p in posts}
        assert "Show HN: AI-powered SaaS tool for workflow automation" in kept_titles
        assert "Claude API: Building LLM agents with tool use" in kept_titles
        assert "Crypto airdrop giveaway NFT" not in kept_titles
        assert "Some unrelated post about cooking" not in kept_titles

        # ProductHunt linked URL should be blocked
        blocked_titles = {p["title"] for p in posts}
        assert "ProductHunt alternative launch platform" not in blocked_titles

    def test_canonical_urls(self):
        from collector.sources import hackernews

        fixture = _load_fixture("hn_search.json")
        keywords = _default_keywords()
        rules = _default_rules()

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = fixture
            return resp

        with patch("collector.sources.hackernews.requests.get", side_effect=mock_get):
            posts, _ = hackernews.collect(rules, keywords)

        for post in posts:
            # Linked URLs should have tracking params stripped
            if post.get("linked_url"):
                assert "utm_source" not in post["linked_url"]

    def test_post_structure(self):
        from collector.sources import hackernews

        fixture = _load_fixture("hn_search.json")
        keywords = _default_keywords()
        rules = _default_rules()

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = fixture
            return resp

        with patch("collector.sources.hackernews.requests.get", side_effect=mock_get):
            posts, _ = hackernews.collect(rules, keywords)

        for post in posts:
            assert "uid" in post
            assert post["platform"] == "hackernews"
            assert post["post_url"].startswith("https://news.ycombinator.com/item?id=")
            assert post["author_tier"] == "B"
            assert post["snippet"] == ""
            assert post["engagement"]["primary"] is not None


class TestDevTo:
    def test_collect_filters_correctly(self):
        from collector.sources import devto

        fixture = _load_fixture("devto_articles.json")
        keywords = _default_keywords()
        rules = _default_rules()

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = fixture
            return resp

        with patch("collector.sources.devto.requests.get", side_effect=mock_get):
            posts, report = devto.collect(rules, keywords)

        kept_titles = {p["title"] for p in posts}

        # Good AI+SaaS articles should pass
        assert "Building AI Agents for SaaS Automation" in kept_titles
        assert "RAG Pipeline with LangChain and Pinecone" in kept_titles

        # Listicle below 150 reactions should be rejected
        assert "Top 10 AI Tools for Developers in 2027" not in kept_titles

        # Short article (1 min) should be rejected
        assert "Short AI post" not in kept_titles

    def test_all_devto_tier_b(self):
        from collector.sources import devto

        fixture = _load_fixture("devto_articles.json")
        keywords = _default_keywords()
        rules = _default_rules()

        def mock_get(url, params=None, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = fixture
            return resp

        with patch("collector.sources.devto.requests.get", side_effect=mock_get):
            posts, _ = devto.collect(rules, keywords)

        for post in posts:
            assert post["author_tier"] == "B"


class TestBluesky:
    def test_collect_with_fixtures(self):
        from collector.sources import bluesky

        feed_fixture = _load_fixture("bluesky_feed.json")
        search_fixture = _load_fixture("bluesky_search.json")
        keywords = _default_keywords()
        rules = _default_rules()

        tier_a_people = [
            {"name": "AI Builder", "bluesky_handle": "aibuilder.bsky.social", "x_handle": "", "linkedin_url": "", "category": ""}
        ]

        call_count = {"n": 0}

        def mock_get(url, params=None, headers=None, timeout=None):
            call_count["n"] += 1
            resp = MagicMock()
            resp.raise_for_status = MagicMock()

            if "resolveHandle" in url:
                resp.json.return_value = {"did": "did:plc:abc123"}
            elif "getAuthorFeed" in url:
                resp.json.return_value = feed_fixture
            elif "searchPosts" in url:
                resp.json.return_value = search_fixture
            elif "getProfile" in url:
                resp.json.return_value = {"followersCount": 500}
            else:
                resp.json.return_value = {}
            return resp

        with patch("collector.sources.bluesky.requests.get", side_effect=mock_get), \
             patch("collector.sources.bluesky.requests.post") as mock_post:
            mock_post.return_value = MagicMock()
            posts, report = bluesky.collect(rules, keywords, tier_a_people)

        # Replies should be filtered out (rec3 is a reply)
        uris = [p.get("extra", {}).get("uri") for p in posts if p.get("extra")]
        # The low-engagement non-AI post should also be filtered

        # At minimum the tier A AI post and the high-engagement search post should pass
        kept_snippets = [p["snippet"] for p in posts]
        assert any("AI SaaS platform" in s for s in kept_snippets)

    def test_no_x_reddit_linkedin_calls(self):
        from collector.sources import bluesky

        keywords = _default_keywords()
        rules = _default_rules()

        called_urls = []

        def mock_get(url, params=None, headers=None, timeout=None):
            called_urls.append(url)
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {"feed": [], "posts": [], "did": "did:test"}
            return resp

        with patch("collector.sources.bluesky.requests.get", side_effect=mock_get), \
             patch("collector.sources.bluesky.requests.post") as mock_post:
            mock_post.return_value = MagicMock()
            bluesky.collect(rules, keywords, [])

        for url in called_urls:
            assert "twitter.com" not in url
            assert "x.com" not in url
            assert "reddit.com" not in url
            assert "linkedin.com" not in url


class TestYouTube:
    def test_skipped_without_api_key(self):
        from collector.sources import youtube

        rules = _default_rules()
        keywords = _default_keywords()

        with patch.dict(os.environ, {"YOUTUBE_API_KEY": ""}, clear=False):
            posts, report = youtube.collect(rules, keywords, [])

        assert posts == []
        assert "No YOUTUBE_API_KEY" in report["errors"]

    def test_no_blocked_platforms(self):
        """Verify YouTube source never calls X, Reddit, LinkedIn or Product Hunt"""
        from collector.sources import youtube

        rules = _default_rules()
        keywords = _default_keywords()

        called_urls = []

        def mock_get(url, params=None, timeout=None):
            called_urls.append(url)
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {"items": [], "pageInfo": {"totalResults": 0}}
            return resp

        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}, clear=False), \
             patch("collector.sources.youtube.requests.get", side_effect=mock_get):
            youtube.collect(rules, keywords, [])

        for url in called_urls:
            assert "twitter.com" not in url
            assert "x.com" not in url
            assert "reddit.com" not in url
            assert "linkedin.com" not in url
            assert "producthunt.com" not in url


class TestNoProductHunt:
    def test_no_product_hunt_source_file(self):
        sources_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "collector", "sources")
        files = os.listdir(sources_dir)
        for f in files:
            assert "producthunt" not in f.lower(), f"Found Product Hunt source file: {f}"

    def test_no_product_hunt_imports(self):
        import importlib
        sources_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "collector", "sources")
        for f in os.listdir(sources_dir):
            if f.endswith(".py") and f != "__init__.py":
                with open(os.path.join(sources_dir, f)) as fh:
                    content = fh.read().lower()
                    assert "producthunt" not in content, f"Product Hunt reference found in {f}"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])

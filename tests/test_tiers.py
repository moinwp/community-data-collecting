import os
import sys
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from collector.tiers import (
    load_tier_a_people,
    load_tier_a_youtube,
    get_tier_a_bluesky_handles,
    get_tier_a_youtube_handles,
    is_tier_a_bluesky,
    is_tier_a_youtube,
)

SAMPLE_PEOPLE_CSV = """name,category,x_handle,linkedin_url,bluesky_handle,approve
Alice,AI Creator,@alice,,alice.bsky.social,Yes
Bob,SaaS Founder,@bob,,bob.bsky.social,No
Carol,AI Researcher,@carol,,carol.bsky.social,Yes
"""

SAMPLE_YOUTUBE_CSV = """channel,handle,approve
AI Explained,aiexplained,Yes
Tech Talk,techtalk,No
ML Street Talk,mlstreettalk,Yes
"""


class TestTierLoading:
    def test_load_people_filters_approved(self):
        def mock_get(url, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.text = SAMPLE_PEOPLE_CSV
            return resp

        with patch("collector.tiers.requests.get", side_effect=mock_get):
            people = load_tier_a_people("https://example.com/csv")

        assert len(people) == 2
        names = {p["name"] for p in people}
        assert "Alice" in names
        assert "Carol" in names
        assert "Bob" not in names

    def test_load_youtube_filters_approved(self):
        def mock_get(url, timeout=None):
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.text = SAMPLE_YOUTUBE_CSV
            return resp

        with patch("collector.tiers.requests.get", side_effect=mock_get):
            channels = load_tier_a_youtube("https://example.com/csv")

        assert len(channels) == 2
        handles = {c["handle"] for c in channels}
        assert "aiexplained" in handles
        assert "mlstreettalk" in handles
        assert "techtalk" not in handles

    def test_bluesky_handle_lookup(self):
        people = [
            {"name": "Alice", "bluesky_handle": "alice.bsky.social"},
            {"name": "Carol", "bluesky_handle": "carol.bsky.social"},
        ]
        handles = get_tier_a_bluesky_handles(people)
        assert "alice.bsky.social" in handles
        assert "carol.bsky.social" in handles

        assert is_tier_a_bluesky("alice.bsky.social", people) == True
        assert is_tier_a_bluesky("@alice.bsky.social", people) == True
        assert is_tier_a_bluesky("unknown.bsky.social", people) == False

    def test_youtube_handle_lookup(self):
        channels = [
            {"channel": "AI Explained", "handle": "aiexplained"},
            {"channel": "ML Street Talk", "handle": "mlstreettalk"},
        ]
        handles = get_tier_a_youtube_handles(channels)
        assert "aiexplained" in handles

        assert is_tier_a_youtube("aiexplained", channels) == True
        assert is_tier_a_youtube("@aiexplained", channels) == True
        assert is_tier_a_youtube("unknown", channels) == False

    def test_fallback_on_fetch_failure(self):
        def mock_get(url, timeout=None):
            raise ConnectionError("Network error")

        with patch("collector.tiers.requests.get", side_effect=mock_get), \
             patch("collector.tiers._read_cache", return_value=""):
            people = load_tier_a_people("https://example.com/csv")

        assert people == []

    def test_fallback_reads_cache_on_failure(self):
        def mock_get(url, timeout=None):
            raise ConnectionError("Network error")

        with patch("collector.tiers.requests.get", side_effect=mock_get), \
             patch("collector.tiers._read_cache", return_value=SAMPLE_PEOPLE_CSV):
            people = load_tier_a_people("https://example.com/csv")

        assert len(people) == 2

    def test_empty_url_uses_cache(self):
        with patch.dict(os.environ, {"TIER_PEOPLE_CSV_URL": ""}, clear=False):
            people = load_tier_a_people()
        # Should return empty list (no cache, no URL)
        assert isinstance(people, list)


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from collector.common import (
    canonicalize_url,
    url_uid,
    trim_snippet,
    first_sentence,
    strip_html,
    is_english,
    passes_relevance_gate,
    has_banned_content,
    is_blocked_url,
    is_listicle_title,
    load_keywords,
)


def test_canonicalize_url_strips_tracking():
    url = "https://example.com/post?utm_source=twitter&utm_medium=social&id=42"
    result = canonicalize_url(url)
    assert "utm_source" not in result
    assert "utm_medium" not in result
    assert "id=42" in result


def test_canonicalize_url_twitter_to_x():
    url = "https://twitter.com/user/status/123"
    result = canonicalize_url(url)
    assert "x.com" in result
    assert "twitter.com" not in result


def test_canonicalize_url_old_reddit():
    url = "https://old.reddit.com/r/test/comments/abc/title"
    result = canonicalize_url(url)
    assert "www.reddit.com" in result
    assert "old.reddit.com" not in result


def test_canonicalize_url_youtu_be():
    url = "https://youtu.be/dQw4w9WgXcQ"
    result = canonicalize_url(url)
    assert "www.youtube.com" in result
    assert "v=dQw4w9WgXcQ" in result
    assert "youtu.be" not in result


def test_canonicalize_url_strips_trailing_slash():
    url = "https://example.com/path/"
    result = canonicalize_url(url)
    assert result == "https://example.com/path"


def test_url_uid_deterministic():
    url = "https://example.com/post"
    assert url_uid(url) == url_uid(url)
    assert len(url_uid(url)) == 40


def test_trim_snippet_short():
    text = "Short text"
    assert trim_snippet(text) == "Short text"


def test_trim_snippet_long():
    text = "A" * 50 + " " + "B" * 50 + " " + "C" * 50 + " " + "D" * 50 + " end"
    result = trim_snippet(text)
    assert len(result) <= 201
    assert result.endswith("\u2026")


def test_trim_snippet_word_boundary():
    text = "This is a test sentence that is quite long and should be trimmed at a word boundary for readability " * 3
    result = trim_snippet(text, 50)
    assert len(result) <= 51
    assert not result[-2].isalpha() or result.endswith("\u2026")


def test_first_sentence():
    text = "First sentence here. Second sentence."
    result = first_sentence(text)
    assert result == "First sentence here."


def test_strip_html():
    text = "<p>Hello <b>world</b></p>"
    assert strip_html(text) == "Hello world"


def test_is_english():
    assert is_english("Hello, this is English text.") == True
    assert is_english("") == False


def test_relevance_gate_ai_and_product():
    keywords = {
        "ai_terms": ["AI", "LLM"],
        "product_terms": ["SaaS", "tool"],
        "known_tools": [],
    }
    relevant, matched = passes_relevance_gate("AI-powered SaaS tool", keywords)
    assert relevant == True
    assert len(matched) >= 2


def test_relevance_gate_known_tool():
    keywords = {
        "ai_terms": [],
        "product_terms": [],
        "known_tools": ["ChatGPT"],
    }
    relevant, matched = passes_relevance_gate("How to use ChatGPT for coding", keywords)
    assert relevant == True
    assert "ChatGPT" in matched


def test_relevance_gate_no_match():
    keywords = {
        "ai_terms": ["AI"],
        "product_terms": ["SaaS"],
        "known_tools": [],
    }
    relevant, _ = passes_relevance_gate("Great cooking recipe", keywords)
    assert relevant == False


def test_banned_content():
    keywords = {
        "banned_words": ["crypto", "NFT"],
        "bait_phrases": ["like if"],
        "income_claim_pattern": "\\$\\d+[kK]?\\s*/\\s*(month|day|week|year)",
    }
    assert has_banned_content("Buy crypto NFT now", keywords) == True
    assert has_banned_content("Like if you agree", keywords) == True
    assert has_banned_content("I make $10k/month", keywords) == True
    assert has_banned_content("Great AI tool for SaaS", keywords) == False


def test_blocked_url():
    keywords = {"blocked_domains": ["producthunt.com"]}
    assert is_blocked_url("https://producthunt.com/posts/something", keywords) == True
    assert is_blocked_url("https://www.producthunt.com/posts/something", keywords) == True
    assert is_blocked_url("https://example.com/post", keywords) == False
    assert is_blocked_url("", keywords) == False


def test_listicle_title():
    keywords = {"listicle_pattern": "^(top|best|\\d+)\\s+.*(tools|apps|software|platforms|alternatives)"}
    assert is_listicle_title("Top 10 AI tools for developers", keywords) == True
    assert is_listicle_title("Best AI apps of 2026", keywords) == True
    assert is_listicle_title("Building an AI SaaS product", keywords) == False


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])

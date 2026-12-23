import hashlib
import html
import re
import unicodedata
from urllib.parse import urlparse, urlencode, parse_qs, urlunparse

import yaml


def load_yaml(path):
    with open(path, "r") as f:
        return yaml.safe_load(f)


def load_keywords(path="config/keywords.yaml"):
    return load_yaml(path)


def load_rules(path="config/rules.yaml"):
    return load_yaml(path)


_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "ref", "fbclid", "gclid", "dclid", "msclkid", "twclid",
    "mc_cid", "mc_eid", "oly_anon_id", "oly_enc_id",
    "vero_id", "s_cid", "_hsenc", "_hsmi", "mkt_tok",
}


def canonicalize_url(url):
    if not url:
        return ""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    host = host.lower()
    path = parsed.path

    if host in ("twitter.com", "www.twitter.com", "mobile.twitter.com"):
        host = "x.com"
    elif host in ("old.reddit.com", "np.reddit.com", "m.reddit.com"):
        host = "www.reddit.com"

    if host == "youtu.be" and path:
        video_id = path.lstrip("/").split("/")[0].split("?")[0]
        if video_id:
            host = "www.youtube.com"
            path = "/watch"
            qs = {"v": video_id}
            return urlunparse((scheme, host, path, "", urlencode(qs), ""))

    params = parse_qs(parsed.query, keep_blank_values=False)
    filtered = {k: v for k, v in params.items() if k.lower() not in _TRACKING_PARAMS}
    sorted_params = sorted(filtered.items())
    query = urlencode(sorted_params, doseq=True)

    path = path.rstrip("/") if path != "/" else path

    return urlunparse((scheme, host, path, "", query, ""))


def url_uid(canonical_url):
    return hashlib.sha1(canonical_url.encode("utf-8")).hexdigest()


def trim_snippet(text, max_len=200):
    if not text:
        return ""
    text = strip_html(text).strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) <= max_len:
        return text
    truncated = text[:max_len]
    last_space = truncated.rfind(" ")
    if last_space > max_len * 0.5:
        truncated = truncated[:last_space]
    return truncated.rstrip(".,;:!? ") + "\u2026"


def first_sentence(text, max_len=200):
    if not text:
        return ""
    text = strip_html(text).strip()
    text = re.sub(r"\s+", " ", text)
    match = re.match(r"^(.+?[.!?])\s", text)
    sentence = match.group(1) if match else text
    return trim_snippet(sentence, max_len)


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def is_english(text, threshold=0.85):
    if not text:
        return False
    ascii_chars = sum(1 for c in text if ord(c) < 128)
    return (ascii_chars / max(len(text), 1)) >= threshold


def _compile_word_pattern(words):
    escaped = [re.escape(w) for w in words]
    return re.compile(r"\b(" + "|".join(escaped) + r")\b", re.IGNORECASE)


def passes_relevance_gate(text, keywords, ai_only=False):
    if not text:
        return False, []
    text_lower = text.lower()

    matched = []

    for tool in keywords.get("known_tools", []):
        if tool.lower() in text_lower:
            matched.append(tool)
            return True, matched

    ai_terms = keywords.get("ai_terms", [])
    product_terms = keywords.get("product_terms", [])

    has_ai = False
    has_product = False

    for term in ai_terms:
        pattern = re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE)
        if pattern.search(text):
            has_ai = True
            matched.append(term)
            break

    if ai_only and has_ai:
        return True, matched

    for term in product_terms:
        pattern = re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE)
        if pattern.search(text):
            has_product = True
            matched.append(term)
            break

    return has_ai and has_product, matched


def has_banned_content(text, keywords):
    if not text:
        return False
    text_lower = text.lower()

    for word in keywords.get("banned_words", []):
        if word.lower() in text_lower:
            return True

    for phrase in keywords.get("bait_phrases", []):
        if phrase.lower() in text_lower:
            return True

    income_pattern = keywords.get("income_claim_pattern", "")
    if income_pattern and re.search(income_pattern, text, re.IGNORECASE):
        return True

    return False


def is_blocked_url(url, keywords):
    if not url:
        return False
    try:
        host = urlparse(url).hostname or ""
        host = host.lower()
    except Exception:
        return False

    for domain in keywords.get("blocked_domains", []):
        domain = domain.lower()
        if host == domain or host.endswith("." + domain):
            return True
    return False


def is_listicle_title(title, keywords):
    if not title:
        return False
    pattern = keywords.get("listicle_pattern", "")
    if not pattern:
        return False
    return bool(re.search(pattern, title, re.IGNORECASE))


def make_post(
    platform,
    post_url,
    canonical_url,
    title,
    snippet,
    author_name,
    author_handle,
    author_url,
    author_tier,
    author_kind,
    posted_at,
    engagement,
    language="en",
    matched_keywords=None,
    linked_url=None,
    extra=None,
):
    return {
        "uid": url_uid(canonical_url),
        "platform": platform,
        "post_url": post_url,
        "canonical_url": canonical_url,
        "linked_url": linked_url,
        "title": title or "",
        "snippet": snippet or "",
        "author_name": author_name or "",
        "author_handle": author_handle or "",
        "author_url": author_url or "",
        "author_tier": author_tier or "B",
        "author_kind": author_kind or "person",
        "posted_at": posted_at or "",
        "engagement": {
            "primary": engagement.get("primary"),
            "comments": engagement.get("comments"),
            "likes": engagement.get("likes"),
            "shares": engagement.get("shares"),
            "views": engagement.get("views"),
        },
        "language": language,
        "matched_keywords": matched_keywords or [],
        "extra": extra or {},
    }

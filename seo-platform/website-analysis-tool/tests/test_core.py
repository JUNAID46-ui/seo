"""Unit tests for the parts that decide what gets reported. Run: pytest -q"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crawler.parse import hamming, normalize, parse_page, simhash  # noqa: E402
from crawler.robots import allows  # noqa: E402
from integrations.pagespeed import parse_crux  # noqa: E402
from scoring.priority import category, health, singular  # noqa: E402


def test_normalize_strips_tracking_and_fragment():
    assert normalize("/a?utm_source=x&id=2#top", "https://Example.com/") == "https://example.com/a?id=2"
    assert normalize("mailto:x@y.z", "https://example.com/") is None


def test_robots_longest_match_and_agent_groups():
    txt = "User-agent: *\nDisallow: /admin/\nAllow: /admin/public\n\nUser-agent: GPTBot\nDisallow: /\n"
    assert allows(txt, "Googlebot", "/admin/x")[0] is False
    assert allows(txt, "Googlebot", "/admin/public/page")[0] is True
    assert allows(txt, "GPTBot", "/")[0] is False
    assert allows("User-agent: *\nDisallow: /*.pdf$", "x", "/file.pdf")[0] is False
    assert allows("User-agent: *\nDisallow: /*.pdf$", "x", "/file.pdf?x=1")[0] is True


def test_simhash_detects_near_duplicates():
    base = ("custom printed boxes for every brand shipped fast with quality material " * 30).split()
    city_a = simhash(base + ["dallas"])
    city_b = simhash(base + ["austin"])
    other = simhash(("completely different article about gardening tools and soil " * 30).split())
    assert hamming(city_a, city_b) <= 3
    assert hamming(city_a, other) > 10


def test_parse_page_extracts_core_fields():
    html = """<html lang="en"><head><title>T</title><link rel="canonical" href="/x"><meta name="robots" content="noindex">
    <script type="application/ld+json">{"@type":"Organization"}</script></head>
    <body><h1>A</h1><h2>b</h2><h4>c</h4><a href="/y" rel="nofollow">Y</a><img src="i.png"></body></html>"""
    p = parse_page(html, "https://e.com/page")
    assert p["title"] == "T" and p["canonical"] == "https://e.com/x" and "noindex" in p["meta_robots"]
    assert p["headings"]["skip"] is True and p["schema_types"] == ["Organization"]
    assert p["links"][0] == {"to": "https://e.com/y", "anchor": "Y", "nofollow": True, "zone": "main"}
    assert p["images"][0]["alt"] is None


def test_singular_titles():
    assert singular("1 pages have no H1") == "1 page has no H1"
    assert singular("1 internal URLs return 4xx errors") == "1 internal URL returns 4xx errors"
    assert singular("3 pages have no H1") == "3 pages have no H1"


def test_category_and_health():
    assert category(5, 4) == "Critical"
    assert category(3, 2) == "Quick win"
    assert category(4, 4) == "Strategic"
    assert category(2, 1) == "Nice to have"
    issues = [{"module": "On-page", "impact": 4, "pages": ["a"], "confidence": "Confirmed"}]
    assert 80 < health(issues, 10) < 100


def test_health_manual_check_confidence_spelling():
    # Round 40: health() discounts a "Needs manual check" issue to 40% of
    # its cost. Confidence is a free string, not a closed set (round 36),
    # so the discount must survive a renamed spelling of the label, while
    # the known values keep their exact scores. Impact 4, 1 of 10 pages:
    # cost 12 * 0.55 = 6.6 full, 2.64 discounted -> health 93 vs 97.
    base = {"module": "On-page", "impact": 4, "pages": ["a"]}
    assert health([{**base, "confidence": "Needs manual check"}], 10) == 97
    assert health([{**base, "confidence": "needs manual check"}], 10) == 97
    assert health([{**base, "confidence": "  Needs Manual Check "}], 10) == 97
    assert health([{**base, "confidence": "Confirmed"}], 10) == 93
    assert health([{**base, "confidence": "Likely"}], 10) == 93
    assert health([{**base, "confidence": None}], 10) == 93


def test_parse_crux():
    le = {"overall_category": "SLOW", "metrics": {"CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 25, "category": "AVERAGE"}}}
    out = parse_crux(le)
    assert out["metrics"][0]["metric"] == "CLS" and out["metrics"][0]["p75"] == 0.25


# ---------- root cause helpers ----------
from scoring.root_cause import _closest_live, _variant_class, n  # noqa: E402


def test_redirect_variant_classes():
    assert _variant_class("http://e.com/a", "https://e.com/a") == "https"
    assert _variant_class("https://e.com/a", "https://e.com/a/") == "slash"
    assert _variant_class("https://e.com/a", "https://www.e.com/a") == "host"
    assert _variant_class("https://e.com/A", "https://e.com/a") == "case"
    assert _variant_class("https://e.com/old", "https://e.com/new") == "moved"


def test_closest_live_page_for_broken_links():
    live = ["https://e.com/blog/post-3", "https://e.com/About", "https://e.com/services/"]
    assert _closest_live("https://e.com/news/post-3", live) == ("https://e.com/blog/post-3", "page moved to a new folder")
    assert _closest_live("https://e.com/about", live)[1] == "different letter case"
    assert _closest_live("https://e.com/services", live)[1] == "trailing slash"
    assert _closest_live("https://e.com/blog/blog/post-3", live)[1] == "repeated path segment (relative link bug)"
    assert _closest_live("https://e.com/nothing-like-it", live) == (None, None)


def test_plural_helper():
    assert n(1, "page") == "1 page" and n(3, "page") == "3 pages" and n(2, "query", "queries") == "2 queries"


# ---------- protection pages and empty shells ----------
from crawler.guard import detect_block, is_thin  # noqa: E402


def test_detects_protection_pages():
    assert detect_block(403, {"cf-mitigated": "challenge"}, "")["vendor"] == "Cloudflare"
    assert detect_block(200, {}, "<html><head><title>Just a moment...</title></head></html>")["vendor"] == "Cloudflare"
    assert detect_block(200, {}, "<html><body>Imunify360 bot-protection</body></html>")["vendor"] == "Imunify360"
    assert detect_block(403, {"server": "nginx"}, "<h1>Forbidden</h1>") is not None
    assert detect_block(200, {}, "<html><head><title>Shop</title></head><body>" + "real text " * 300 + "</body></html>") is None


def test_large_real_page_with_recaptcha_is_not_a_block():
    html = "<html><head><title>Contact</title></head><body>" + "content " * 4000 + '<div class="g-recaptcha"></div></body></html>'
    assert detect_block(200, {}, html) is None


def test_thin_shell_detection():
    assert is_thin({"tech": {"empty_root": "root"}, "word_count": 0, "title": ""}, 0)
    assert not is_thin({"tech": {}, "word_count": 500, "title": "Home"}, 25)


# ---------- compressed bodies that were not decoded ----------
from crawler.engine import garbled  # noqa: E402


def test_garbled_body_detection():
    import zlib
    assert garbled(zlib.compress(b"<html>" * 200).decode("latin-1").replace("<", ""))
    assert garbled("\x1b�\x08\x00��t�+\x7f��" * 50)
    assert not garbled("<!doctype html><html><head><title>Appliance Repair Tucson</title></head></html>")
    assert not garbled("")


def test_brotli_is_installed_so_br_responses_decode():
    import brotli  # noqa: F401  httpx needs it to decode Content-Encoding: br

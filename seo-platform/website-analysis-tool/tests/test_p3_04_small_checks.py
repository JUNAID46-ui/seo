"""Tests for P3-04 small checks: title-short, schema-faqpage, schema-howto,
schema-review.

Missing lang is NOT tested here: a11y-lang (checks/accessibility.py, round
11) already covers a missing/invalid lang attribute and is tested in
tests/test_accessibility.py. Review schema presence was deliberately NOT
built in round 25 (the extractor could not see nested Product > Review
JSON-LD); it was unblocked and built in round 31 — see the note at the
bottom of this file.

Run: pytest -q tests/test_p3_04_small_checks.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.context import Ctx  # noqa: E402
from checks.onpage import run as run_onpage  # noqa: E402
from checks.schema import run as run_schema  # noqa: E402
from crawler.parse import parse_page  # noqa: E402


def _page(url, html, depth=1):
    p = parse_page(html, url)
    p.update({"url": url, "depth": depth, "status": 200, "content_type": "text/html",
              "indexable": True, "inlinks": 5, "source": "crawl", "headers": {}})
    return p


def _ctx(pages, domain="example.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return [i["key"] for i in c.issues]


def _issue(c, key):
    return next((i for i in c.issues if i["key"] == key), None)


def _html(title, body="", head=""):
    return f"<html lang=\"en\"><head><title>{title}</title>{head}</head><body>{body}</body></html>"


FAQ_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": "How fast?", "acceptedAnswer": {"@type": "Answer", "text": "Same day."}}]}</script>'
HOWTO_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "HowTo", "step": [{"@type": "HowToStep", "text": "Book."}]}</script>'
ARTICLE_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Article", "headline": "How to unclog a drain"}</script>'


# ---------- title-short ----------

def test_short_title_flagged():
    c = _ctx([_page("https://example.com/junk-removal/", _html("Junk Removal Dallas", "<h1>Junk Removal Dallas</h1>"))])
    run_onpage(c)
    issue = _issue(c, "title-short")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/junk-removal/"]
    assert issue["module"] == "On-page" and issue["impact"] == 1


def test_title_boundaries_29_flagged_30_quiet():
    short = _page("https://example.com/a/", _html("x" * 29, "<h1>A</h1>"))
    exact = _page("https://example.com/b/", _html("x" * 30, "<h1>B</h1>"))
    c = _ctx([short, exact])
    run_onpage(c)
    assert _issue(c, "title-short")["pages"] == ["https://example.com/a/"]


def test_missing_title_is_not_short_and_long_title_is_not_short():
    c = _ctx([
        _page("https://example.com/a/", _html("", "<h1>A</h1>")),
        _page("https://example.com/b/", _html("A properly long title that carries the keyword and more", "<h1>B</h1>")),
    ])
    run_onpage(c)
    assert "title-short" not in _keys(c)
    assert "title-missing" in _keys(c)


# ---------- schema-faqpage ----------

FAQ_BODY = "<h1>FAQs</h1><h2>How much does it cost?</h2><p>From $99.</p><h2>Do you recycle?</h2><p>Yes.</p>"


def test_faq_question_headings_flagged():
    c = _ctx([_page("https://example.com/help/", _html("Help and frequently asked questions about our service", FAQ_BODY))])
    run_schema(c)
    issue = _issue(c, "schema-faqpage")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/help/"]
    assert "How much does it cost?" in str(issue["evidence"])


def test_faq_page_with_faqpage_schema_is_quiet():
    c = _ctx([_page("https://example.com/help/", _html("Help and frequently asked questions about our service", FAQ_BODY, head=FAQ_JSONLD))])
    run_schema(c)
    assert "schema-faqpage" not in _keys(c)


def test_faq_url_without_question_headings_flagged():
    c = _ctx([_page("https://example.com/faq/", _html("Frequently asked questions about junk removal", "<h1>FAQ</h1><h2>Delivery</h2><h2>Returns</h2>"))])
    run_schema(c)
    assert _issue(c, "schema-faqpage")["pages"] == ["https://example.com/faq/"]


def test_single_question_heading_and_nav_question_are_not_faq_shaped():
    body = "<nav><h2>Need help?</h2></nav><h1>Contact</h1><h2>How do I reach you?</h2><p>Call us.</p>"
    c = _ctx([_page("https://example.com/contact/", _html("Contact us for junk removal quotes", body))])
    run_schema(c)
    assert "schema-faqpage" not in _keys(c)


# ---------- schema-howto ----------

STEPS_BODY = "<h1>Unclog a drain</h1><h3>Step 1: clear the area</h3><p>Move things.</p><h3>Step 2: plunge</h3><p>Plunge firmly.</p>"


def test_howto_step_headings_flagged():
    c = _ctx([_page("https://example.com/unclog-drain/", _html("How to unclog a drain at home fast", STEPS_BODY))])
    run_schema(c)
    issue = _issue(c, "schema-howto")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/unclog-drain/"]
    assert "Step 1: clear the area" in str(issue["evidence"])


def test_howto_page_with_howto_schema_is_quiet():
    c = _ctx([_page("https://example.com/unclog-drain/", _html("How to unclog a drain at home fast", STEPS_BODY, head=HOWTO_JSONLD))])
    run_schema(c)
    assert "schema-howto" not in _keys(c)


def test_howto_url_without_step_headings_flagged():
    c = _ctx([_page("https://example.com/how-to-paint-a-room/", _html("How to paint a room like a professional", "<h1>Paint a room</h1><h2>Prep</h2><h2>Paint</h2>"))])
    run_schema(c)
    assert _issue(c, "schema-howto")["pages"] == ["https://example.com/how-to-paint-a-room/"]


def test_single_step_heading_is_not_howto_shaped():
    body = "<h1>Fix a tap</h1><h2>Step 1: turn off the water</h2><p>Then call a plumber.</p>"
    c = _ctx([_page("https://example.com/fix-tap/", _html("How to fix a dripping tap quickly", body))])
    run_schema(c)
    assert "schema-howto" not in _keys(c)


def test_article_page_with_steps_is_left_alone():
    c = _ctx([_page("https://example.com/blog/unclog-drain/", _html("How to unclog a drain at home fast", STEPS_BODY, head=ARTICLE_JSONLD))])
    run_schema(c)
    assert "schema-howto" not in _keys(c)


# ---------- schema-review (round 31) ----------

PRODUCT_REVIEW_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Product", "name": "Widget", "review": [{"@type": "Review", "reviewBody": "Great product, fast delivery and good support.", "author": {"@type": "Person", "name": "Amy"}}]}</script>'
REVIEW_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Review", "reviewBody": "Great product, fast delivery and good support.", "author": {"@type": "Person", "name": "Amy"}}</script>'
GRAPH_REVIEW_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@graph": [{"@type": "Product", "name": "Widget", "review": {"@type": "Review", "reviewBody": "Great product, fast delivery and good support.", "author": "Amy"}}]}</script>'
# Nested Review with a rating but no reviewBody: it leaves no entry in
# nap["reviews"], so only the provenance bool can see it.
BODYLESS_REVIEW_JSONLD = '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Product", "name": "Widget", "review": {"@type": "Review", "author": "Amy", "reviewRating": {"@type": "Rating", "ratingValue": "5"}}}</script>'
BROKEN_JSONLD = '<script type="application/ld+json">{"@type": "Product", "review": [</script>'
MICRODATA_BODY = ('<h1>Widget reviews</h1><div itemscope itemtype="https://schema.org/Review">'
                  '<span itemprop="author">Amy</span>'
                  '<p itemprop="reviewBody">Great product, fast delivery and good support.</p></div>')
COUNT_BODY = "<h1>Widget</h1><p>Rated 4.8 out of 5 based on 127 reviews. Buy yours today.</p>"
PLAIN_REVIEW_BODY = "<h1>Widget</h1><p>Great product, fast delivery and good support.</p><p>Would buy again.</p>"


def test_nested_product_review_jsonld_is_quiet():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", PLAIN_REVIEW_BODY, head=PRODUCT_REVIEW_JSONLD))
    assert p["nap"]["reviews_json_ld"] is True
    assert len(p["nap"]["reviews"]) == 1  # the signal exists; suppression must still hold
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_graph_nested_review_jsonld_is_quiet():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", PLAIN_REVIEW_BODY, head=GRAPH_REVIEW_JSONLD))
    assert p["nap"]["reviews_json_ld"] is True
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_top_level_review_jsonld_is_quiet():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", PLAIN_REVIEW_BODY, head=REVIEW_JSONLD))
    assert "Review" in p["schema_types"] and p["nap"]["reviews_json_ld"] is True
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_bodyless_nested_review_still_suppresses():
    # No reviewBody, so nap["reviews"] is empty — only the provenance
    # bool stands between this page and a false flag.
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", COUNT_BODY, head=BODYLESS_REVIEW_JSONLD))
    assert p["nap"]["reviews"] == [] and p["nap"]["reviews_visible"] is True
    assert p["nap"]["reviews_json_ld"] is True
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_microdata_reviews_with_no_jsonld_flag():
    # Decision (round 31): microdata reviews are the content signal but
    # do not satisfy the check — it asks for Review JSON-LD, the format
    # Google recommends. The finding must say so.
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", MICRODATA_BODY))
    assert p["nap"]["reviews"] and p["nap"]["reviews_json_ld"] is False
    c = _ctx([p])
    run_schema(c)
    issue = _issue(c, "schema-review")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/widget/"]
    assert issue["module"] == "Schema" and issue["impact"] == 2
    assert "microdata" in str(issue["evidence"]) and "microdata" in issue["detail"]


def test_review_count_text_with_no_markup_flags():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", COUNT_BODY))
    assert p["nap"]["reviews"] == [] and p["nap"]["reviews_visible"] is True
    c = _ctx([p])
    run_schema(c)
    issue = _issue(c, "schema-review")
    assert issue is not None
    assert issue["pages"] == ["https://example.com/widget/"]
    assert "review count" in str(issue["evidence"])


def test_review_count_text_with_nested_jsonld_is_quiet():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", COUNT_BODY, head=PRODUCT_REVIEW_JSONLD))
    assert p["nap"]["reviews_visible"] is True and p["nap"]["reviews_json_ld"] is True
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_broken_jsonld_does_not_suppress():
    p = _page("https://example.com/widget/", _html("Widget with great customer reviews", MICRODATA_BODY, head=BROKEN_JSONLD))
    assert p["nap"]["reviews_json_ld"] is False
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" in _keys(c)


def test_no_reviews_at_all_stays_quiet():
    # No review signal, with and without Product JSON-LD: never sitewide.
    plain = _page("https://example.com/widget/", _html("Widget for everyday use", "<h1>Widget</h1><p>A sturdy widget for everyday use.</p>"))
    assert plain["nap"]["reviews"] == [] and plain["nap"]["reviews_visible"] is False
    product = _page("https://example.com/gadget/", _html("Gadget for everyday use", "<h1>Gadget</h1><p>A sturdy gadget.</p>",
                                                         head='<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Product", "name": "Gadget"}</script>'))
    c = _ctx([plain, product])
    run_schema(c)
    assert "schema-review" not in _keys(c)


def test_prose_mention_of_reviews_without_a_count_is_not_a_signal():
    body = "<h1>Widget</h1><p>We review every product carefully before it ships to you.</p>"
    p = _page("https://example.com/widget/", _html("Widget for everyday use", body))
    assert p["nap"]["reviews_visible"] is False
    c = _ctx([p])
    run_schema(c)
    assert "schema-review" not in _keys(c)


# NOTE (P3-04, Review schema): deliberately NOT built in round 25 — the
# only review signal the check layer had was p["nap"]["reviews"], which
# merges JSON-LD reviews and visible microdata reviews without recording
# which source they came from, and schema_types only records top-level
# / @graph @type values, so a valid Review nested inside Product JSON-LD
# was invisible to it. Built in round 31: the extractor now records
# provenance as nap["reviews_json_ld"] (True when any Review @type
# exists in JSON-LD, top-level, @graph or nested — even without
# reviewBody text) and nap["reviews_visible"] (True when the visible
# text shows a review count / star rating). The check fires only on a
# real review signal and only when no Review JSON-LD exists anywhere.
# Decision: visible microdata reviews alone do NOT satisfy the check —
# it asks for Review JSON-LD, the format Google recommends, and the
# finding says so. Pages crawled before the extractor change lack the
# provenance key, so re-crawl before trusting this finding.

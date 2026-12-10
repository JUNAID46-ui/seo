"""Tests for the repeated content block check (B-N51 + B-N53, one
detector for both) and the parse-time extractor behind it.

Evidence: Shelby Design Group (SD-14) — /service/interior-design/
has about 110 words with one paragraph repeated; Angela Morris
(AM-04) — the homepage repeats its intro sentence ("We create
bespoke designs for residential spaces...") in the Latest Work
section.

Run: SKIP_DB_TESTS=1 pytest tests/test_repeated_content_block.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the repeated-block flags the check reads are the ones
a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import _repeated_content_block_check, run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import run as site_quality_run  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

SHELBY_DOMAIN = "shelbydesigngroup.com"
SHELBY_URL = f"https://{SHELBY_DOMAIN}/service/interior-design/"
AM_DOMAIN = "angelamorris.com"
AM_URL = f"https://{AM_DOMAIN}/"

FOOTER = "<footer>&copy; 2026 Shelby Design Group. All rights reserved.</footer>"
AM_FOOTER = "<footer>&copy; 2026 Angela Morris Interiors. All rights reserved.</footer>"

# The repeated paragraph (SD-14): two sentences, 37 words.
PARA_S1 = ("Our interior design service covers everything from the first "
           "consultation to the final styling of your home.")
PARA_S2 = ("We work with kitchens, bedrooms and living spaces across the "
           "city, and every project is managed by our own team.")
PARA = f"{PARA_S1} {PARA_S2}"

# The repeated intro sentence (AM-04): 13 words.
INTRO = ("We create bespoke designs for residential spaces, blending "
         "classic proportions with modern comfort.")


def _html(body: str, title: str, footer: str = FOOTER) -> str:
    return (f"<html><head><title>{title}</title></head>"
            f"<body>{body}{footer}</body></html>")


# SD-14 as crawled: about 110 words, one 37-word paragraph repeated.
THIN_REPEATED = _html(
    "<main><h1>Interior Design</h1>"
    "<p>Shelby Design Group creates bespoke interiors for homes across the region.</p>"
    f"<p>{PARA}</p>"
    "<p>Every project starts with a site visit and a detailed brief, so the design "
    "fits the way you actually live in the space.</p>"
    f"<p>{PARA}</p></main>",
    title="Interior Design | Shelby Design Group")

# AM-04 as crawled: a normal page (over 200 words) with the same intro
# sentence in the hero and again in the Latest Work section.
AM_REPEATED = _html(
    "<main><h1>Angela Morris Interiors</h1>"
    f"<section><p>{INTRO}</p>"
    "<p>Our studio works with homeowners across Palm Desert and the Coachella Valley, "
    "designing living rooms, kitchens and bedrooms that feel effortless to live in.</p>"
    "<p>Each project begins with a conversation about how you use your home, followed "
    "by mood boards, samples and a detailed design plan.</p></section>"
    "<section><h2>Latest Work</h2>"
    f"<p>{INTRO}</p>"
    "<p>Recent work includes a mid-century renovation in Old Las Palmas, a desert modern "
    "new build and a full home refresh in Indian Wells.</p>"
    "<p>We handle everything from space planning and colour to furniture sourcing and "
    "final styling, so the finished home feels complete.</p>"
    "<p>Our designers visit trade shows and workshops every year to find makers and "
    "materials that last, from solid oak joinery to handwoven textiles.</p>"
    "<p>Book a consultation to walk through your project with our team and see recent "
    "work up close before you decide.</p>"
    "<p>We also design home offices, dressing rooms and outdoor living areas, so every "
    "corner of the house works as hard as the rest.</p>"
    "<p>Clients stay with one designer from first sketch to final install, with weekly "
    "updates and a single point of contact throughout.</p></section></main>",
    title="Angela Morris Interiors | Palm Desert", footer=AM_FOOTER)

# The same homepage with the second intro rewritten: no repetition.
AM_CLEAN = _html(
    "<main><h1>Angela Morris Interiors</h1>"
    f"<section><p>{INTRO}</p>"
    "<p>Our studio works with homeowners across Palm Desert and the Coachella Valley, "
    "designing living rooms, kitchens and bedrooms that feel effortless to live in.</p>"
    "<p>Each project begins with a conversation about how you use your home, followed "
    "by mood boards, samples and a detailed design plan.</p></section>"
    "<section><h2>Latest Work</h2>"
    "<p>Take a look at the homes we have finished most recently, from full renovations "
    "to single-room refreshes.</p>"
    "<p>Recent work includes a mid-century renovation in Old Las Palmas, a desert modern "
    "new build and a full home refresh in Indian Wells.</p></section></main>",
    title="Angela Morris Interiors | Palm Desert", footer=AM_FOOTER)

# Three cards, each ending in a "Read more" link: a short repeated
# label, not a repeated content block.
LABELS = _html(
    "<main><h1>Our Services</h1>"
    "<p>Shelby Design Group offers three design services for homes across the region.</p>"
    "<div><h3>Kitchen Design</h3><p>We plan kitchens around the way you cook and gather.</p>"
    "<p><a href=\"/kitchen/\">Read more</a></p></div>"
    "<div><h3>Bedroom Design</h3><p>We design calm bedrooms with layered lighting and storage.</p>"
    "<p><a href=\"/bedroom/\">Read more</a></p></div>"
    "<div><h3>Living Room Design</h3><p>We arrange living rooms for conversation, reading and rest.</p>"
    "<p><a href=\"/living/\">Read more</a></p></div></main>",
    title="Our Services | Shelby Design Group")

# The long sentence twice, but only in the footer.
FOOTER_REPEAT = _html(
    "<main><h1>Interior Design</h1>"
    "<p>Shelby Design Group creates bespoke interiors for homes across the region.</p>"
    "<p>Every project starts with a site visit and a detailed brief, so the design "
    "fits the way you actually live in the space.</p></main>",
    title="Interior Design | Shelby Design Group",
    footer=f"<footer><p>{INTRO}</p><p>{INTRO}</p></footer>")

# The intro sentence once in the body and once in the footer: one
# main-zone occurrence is not a repeat.
BODY_ONCE_FOOTER_ONCE = _html(
    "<main><h1>Angela Morris Interiors</h1>"
    f"<section><p>{INTRO}</p>"
    "<p>Our studio works with homeowners across Palm Desert and the Coachella Valley, "
    "designing living rooms, kitchens and bedrooms that feel effortless to live in.</p>"
    "</section></main>",
    title="Angela Morris Interiors | Palm Desert",
    footer=f"<footer><p>{INTRO}</p></footer>")

# The intro sentence three times, the third with different case and
# terminal punctuation: normalisation still sees one repeated block.
INTRO_X3 = _html(
    "<main><h1>Angela Morris Interiors</h1>"
    f"<section><p>{INTRO}</p>"
    "<p>Our studio works with homeowners across Palm Desert and the Coachella Valley, "
    "designing living rooms, kitchens and bedrooms that feel effortless to live in.</p>"
    "</section>"
    f"<section><h2>Latest Work</h2><p>{INTRO}</p>"
    "<p>Recent work includes a mid-century renovation in Old Las Palmas, a desert modern "
    "new build and a full home refresh in Indian Wells.</p></section>"
    "<section><h2>About the Studio</h2>"
    "<p>we create bespoke designs for residential spaces, blending classic proportions "
    "with modern comfort!</p>"
    "<p>Each project begins with a conversation about how you use your home, followed "
    "by mood boards, samples and a detailed design plan.</p></section></main>",
    title="Angela Morris Interiors | Palm Desert", footer=AM_FOOTER)

# Two sentences that repeat, but never as one block: the paragraph
# "A B" occurs once, while A and B each occur again elsewhere. The
# extractor falls back to one flag per sentence, each with count 2.
SPLIT_REPEATS = _html(
    "<main><h1>Interior Design</h1>"
    f"<p>{PARA_S1} {PARA_S2}</p>"
    "<p>Every project starts with a site visit and a detailed brief, so the design "
    "fits the way you actually live in the space.</p>"
    f"<p>{PARA_S1}</p>"
    "<p>Book a consultation to walk through your project with our team.</p>"
    f"<p>{PARA_S2}</p></main>",
    title="Interior Design | Shelby Design Group")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain=SHELBY_DOMAIN, start_url=None):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=domain,
                                    start_url=start_url or f"https://{domain}/",
                                    cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=pages, sitemap=set(), sitemap_files={}, templates=[],
               links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "repeated-content-block")


def _check(pages, **kw):
    c = _ctx(pages, **kw)
    _repeated_content_block_check(c)
    return c


def _repeat_flags(page):
    return [f for f in (page.get("flags") or [])
            if f.get("kind") == "Repeated content block"]


# ---------- B-N51: thin service page, repeated paragraph ----------
def test_thin_service_page_repeated_paragraph_flagged():
    p = _page(SHELBY_URL, THIN_REPEATED)
    assert 100 <= (p["word_count"] or 0) < 200  # SD-14 shape: ~110 words
    c = _check([p])
    assert "repeated-content-block" in _keys(c)
    issue = _issue(c)
    assert SHELBY_URL in issue["pages"]
    assert "interior design service covers everything" in issue["evidence"][SHELBY_URL]
    assert "appears 2 times" in issue["evidence"][SHELBY_URL]
    # The repeated paragraph is one merged block, not one flag per sentence.
    assert len(_repeat_flags(p)) == 1
    assert _repeat_flags(p)[0]["count"] == 2


# ---------- B-N53: same intro sentence twice, different sections ----------
def test_intro_sentence_twice_in_different_sections_flagged():
    p = _page(AM_URL, AM_REPEATED)
    assert (p["word_count"] or 0) > 200  # a normal page, not a thin one
    c = _check([p])
    assert "repeated-content-block" in _keys(c)
    issue = _issue(c)
    assert AM_URL in issue["pages"]
    assert "We create bespoke designs for residential spaces" in issue["evidence"][AM_URL]
    assert "appears 2 times" in issue["evidence"][AM_URL]


def test_page_with_no_repetition_is_quiet():
    assert "repeated-content-block" not in _keys(_check([_page(AM_URL, AM_CLEAN)]))


def test_short_label_repeat_is_quiet():
    # "Read more" three times: 2 words, far under the 8-word minimum.
    p = _page(f"https://{SHELBY_DOMAIN}/services/", LABELS)
    assert _repeat_flags(p) == []
    assert "repeated-content-block" not in _keys(_check([p]))


def test_repetition_only_in_footer_is_quiet():
    # The sentence is repeated, but only in the footer: chrome is
    # decomposed before extraction, so no flag is recorded at all.
    p = _page(SHELBY_URL, FOOTER_REPEAT)
    assert _repeat_flags(p) == []
    assert "repeated-content-block" not in _keys(_check([p]))


def test_body_once_footer_once_is_quiet():
    # One main-zone occurrence plus one in the footer is not a repeat.
    p = _page(AM_URL, BODY_ONCE_FOOTER_ONCE)
    assert _repeat_flags(p) == []
    assert "repeated-content-block" not in _keys(_check([p]))


def test_repeated_sentence_three_times_reports_count():
    p = _page(AM_URL, INTRO_X3)
    c = _check([p])
    assert "repeated-content-block" in _keys(c)
    assert "appears 3 times" in _issue(c)["evidence"][AM_URL]
    assert len(_repeat_flags(p)) == 1
    assert _repeat_flags(p)[0]["count"] == 3


def test_sentences_repeating_separately_flag_each():
    # A and B repeat, but the "A B" block occurs once: one flag per
    # sentence, each with its own count, instead of a merged block.
    p = _page(SHELBY_URL, SPLIT_REPEATS)
    flags = _repeat_flags(p)
    assert len(flags) == 2
    assert sorted(f["count"] for f in flags) == [2, 2]
    assert "repeated-content-block" in _keys(_check([p]))


def test_run_wires_repeated_content_block():
    c = _ctx([_page(SHELBY_URL, THIN_REPEATED)])
    run(c)
    assert "repeated-content-block" in _keys(c)


def test_repeated_block_is_not_a_content_leak():
    # The flags carry a new kind; site_quality's content-leak check must
    # not claim a repeated sentence is a shortcode or template variable.
    # start_url="" keeps the probe step hermetic (no live requests).
    c = _ctx([_page(SHELBY_URL, THIN_REPEATED)], start_url="")
    site_quality_run(c)
    assert "content-leak" not in _keys(c)

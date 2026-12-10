"""Tests for the review-spam check (B-N17, audit PB-16).

packboxes.co.uk's Custom Vape Boxes page carried 87 spam reviews:
generic praise, repeated text, no verified-purchase signal, outbound
links to unrelated sites. The check flags pages whose reviews look
like that — as spam CANDIDATES for human review, never as confirmed
spam.

Run: SKIP_DB_TESTS=1 pytest tests/test_review_spam.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the review data the check reads is what a real crawl
would record. Never a live crawl.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.review_spam import run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

URL = "https://packboxes.co.uk/custom-vape-boxes/"

# Detailed, varied, specific reviews: what a genuine product page looks
# like. Each is 15+ words, names something concrete about the boxes,
# and comes from a named customer.
GENUINE = [
    ("Sarah Whitfield",
     "Ordered 500 custom vape boxes with a matte finish; the print registration was perfect and they arrived two days early."),
    ("Daniel Okafor",
     "The tuck-end boxes are sturdy, the colours match our brand exactly, and the team answered every question before we ordered."),
    ("Priya Nair",
     "We needed a short run for a trade show and the turnaround was excellent — the boxes held up all weekend without a single split."),
    ("Tom Becker",
     "Good dieline, clean folds, and the gloss varnish makes the logo stand out on the shelf. Reordering the same spec next month."),
    ("Amelia Ross",
     "Delivery was on time and the packaging itself was solid; one corner was slightly scuffed but customer service replaced the batch."),
]


def _review(author=None, text="Great product!", rating="5", date="2025-01-15"):
    r = {"@type": "Review", "reviewBody": text}
    if author is not None:
        r["author"] = {"@type": "Person", "name": author}
    if rating is not None:
        r["reviewRating"] = {"@type": "Rating", "ratingValue": rating}
    if date is not None:
        r["datePublished"] = date
    return r


def _page_html(reviews):
    ld = {"@type": "Product", "name": "Custom Vape Boxes", "review": reviews}
    return (f"<html><head><title>Custom Vape Boxes | Pack Boxes UK</title>"
            f'<script type="application/ld+json">{json.dumps(ld)}</script></head>'
            f"<body><main><h1>Custom Vape Boxes</h1></main></body></html>")


# ---------- fake crawl context ----------
def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, domain="packboxes.co.uk"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


def _ctx_with(reviews):
    return _ctx([_page(URL, _page_html(reviews))])


# ---------- extraction (the crawler must record the reviews) ----------
def test_extractor_records_reviews_from_json_ld():
    p = parse_page(_page_html([_review(author="Sarah Whitfield", text="Great boxes, fast delivery.", rating="5", date="2025-01-15"),
                               _review(author=None, text="Good quality.", rating=None, date=None)]), URL)
    assert p["nap"]["reviews"] == [
        {"author": "Sarah Whitfield", "text": "Great boxes, fast delivery.", "rating": "5", "date": "2025-01-15", "links": 0},
        {"author": None, "text": "Good quality.", "rating": None, "date": None, "links": 0},
    ]


def test_extractor_counts_links_inside_review_text():
    p = parse_page(_page_html([_review(author="seo-guy", text="Nice boxes, see https://raindrop.io/example for more")]), URL)
    assert p["nap"]["reviews"][0]["links"] == 1


def test_extractor_dedupes_json_ld_repeated_in_markup():
    html = _page_html([_review(author="Jane Smith", text="The boxes arrived quickly and the print was sharp.")])
    html = html.replace("</body>", """
        <div itemscope itemtype="https://schema.org/Review">
          <span itemprop="author">Jane Smith</span>
          <p itemprop="reviewBody">The boxes arrived quickly and the print was sharp.</p>
        </div></body>""")
    p = parse_page(html, URL)
    assert len(p["nap"]["reviews"]) == 1


def test_extractor_reads_visible_microdata_reviews():
    html = ("""<html><head><title>Custom Vape Boxes</title></head><body><main><h1>Custom Vape Boxes</h1>
        <div itemscope itemtype="https://schema.org/Review">
          <span itemprop="author">Jane Smith</span>
          <span itemprop="reviewRating" itemscope itemtype="https://schema.org/Rating">
            <meta itemprop="ratingValue" content="4"></span>
          <p itemprop="reviewBody">The boxes arrived quickly and the print was sharp on every one.</p>
          <meta itemprop="datePublished" content="2025-02-01">
        </div></main></body></html>""")
    assert parse_page(html, URL)["nap"]["reviews"] == [
        {"author": "Jane Smith", "text": "The boxes arrived quickly and the print was sharp on every one.",
         "rating": "4", "date": "2025-02-01", "links": 0},
    ]


def test_extractor_records_no_reviews_without_review_data():
    p = parse_page("<html><head><title>Home</title></head><body><main><h1>Home</h1></main></body></html>",
                   "https://packboxes.co.uk/")
    assert p["nap"]["reviews"] == []


# ---------- review-spam ----------
def test_five_identical_reviews_flagged():
    authors = ["John Smith", "Mary Jones", "Paul Brown", "Emma Wilson", "Liam Taylor"]
    c = _ctx_with([_review(author=a, text="Great product!") for a in authors])
    run(c)
    assert _keys(c) == {"review-spam"}
    issue = _issue(c, "review-spam")
    assert URL in issue["pages"]
    assert issue["confidence"] == "Likely"
    evidence = str(issue["evidence"]).lower()
    assert "near-identical" in evidence and "great product" in evidence
    assert "candidate" in issue["detail"].lower()


def test_varied_detailed_reviews_quiet():
    c = _ctx_with([_review(author=a, text=t) for a, t in GENUINE])
    run(c)
    assert _keys(c) == set()


def test_three_generic_one_liners_without_authors_flagged():
    c = _ctx_with([_review(author=None, text="Great product!"),
                   _review(author=None, text="Excellent quality, fast delivery!"),
                   _review(author=None, text="Highly recommended, love it!")])
    run(c)
    assert _keys(c) == {"review-spam"}
    evidence = str(_issue(c, "review-spam")["evidence"]).lower()
    assert "generic one-line praise" in evidence
    assert "author problem" in evidence


def test_two_genuine_reviews_quiet():
    c = _ctx_with([_review(author=a, text=t) for a, t in GENUINE[:2]])
    run(c)
    assert _keys(c) == set()


def test_two_identical_reviews_quiet():
    # Below the cluster threshold and below the minimum review count:
    # two identical short reviews are not enough to call spam.
    c = _ctx_with([_review(author="John Smith", text="Great product!"),
                   _review(author="Mary Jones", text="Great product!")])
    run(c)
    assert _keys(c) == set()


def test_near_identical_reviews_flagged():
    # Same review with one word swapped each time: exact matching
    # misses it, SimHash catches it.
    c = _ctx_with([
        _review(author="A One", text="Great product fast delivery will order again very happy with the quality"),
        _review(author="B Two", text="Great product fast delivery will order again very happy with quality"),
        _review(author="C Three", text="Great product fast delivery will order again very happy with the boxes"),
    ])
    run(c)
    assert _keys(c) == {"review-spam"}
    assert "near-identical" in str(_issue(c, "review-spam")["evidence"]).lower()


def test_duplicate_cluster_among_genuine_reviews_flagged():
    c = _ctx_with([_review(author=a, text=t) for a, t in GENUINE[:2]] +
                  [_review(author=a, text="Great product!") for a in ("John Smith", "Mary Jones", "Paul Brown")])
    run(c)
    assert _keys(c) == {"review-spam"}


def test_reviews_with_outbound_links_flagged():
    c = _ctx_with([
        _review(author="A One", text="Nice boxes, see https://raindrop.io/example for casino deals and more offers today"),
        _review(author="B Two", text="Good print quality, visit https://example.xyz/blog for driving school lessons and links"),
        _review(author="C Three", text="Fast delivery and sturdy boxes, would order again for our next product launch."),
    ])
    run(c)
    assert _keys(c) == {"review-spam"}
    assert "outbound link" in str(_issue(c, "review-spam")["evidence"]).lower()


def test_suspicious_author_names_flagged():
    c = _ctx_with([_review(author=a, text=t) for a, t in
                   zip(("user123", "admin", "best-deals99"),
                       (g[1] for g in GENUINE[:3]))])
    run(c)
    assert _keys(c) == {"review-spam"}
    assert "author problem" in str(_issue(c, "review-spam")["evidence"]).lower()


def test_one_link_only_review_quiet():
    # A single review with a link is odd but not a pattern on its own.
    c = _ctx_with([_review(author=a, text=t) for a, t in GENUINE[:2]] +
                  [_review(author="A One", text="Nice boxes, see https://raindrop.io/example for more details on our launch")])
    run(c)
    assert _keys(c) == set()

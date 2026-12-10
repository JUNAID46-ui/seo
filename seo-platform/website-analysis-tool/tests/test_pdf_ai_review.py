"""P2-09: the PDF report includes the stored AI review.

Both PDF paths (Chromium HTML in reports/pdf.py + designed PDF sections in
reports/paperform.py) render the stored review — summary + top findings +
roadmap — when one exists, and render exactly as before when there is none
(no empty section, no crash). The model is never re-run and nothing is
fetched live: the review comes from the ai_reviews row only.

Run: SKIP_DB_TESTS=1 pytest tests/test_pdf_ai_review.py -q
"""
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.models import AiReview, Base, Crawl, Issue, Link, Page, RootCause, Site, AI_REVIEW_STATUS_READY, AI_REVIEW_STATUS_UNAVAILABLE  # noqa: E402
from reports import paperform, pdf  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

REVIEW = {
    "summary": "The site is in decent shape, but 40 of 94 images are broken.",
    "findings": [
        {"title": "Broken product images", "evidence_url": "https://packboxes.co.uk/",
         "evidence_fact": "40 of 94 images return 404",
         "business_impact": "Visitors see broken image icons and leave without enquiring.",
         "why_it_matters": "Product photos are how buyers judge a box supplier.",
         "fix": "Re-upload the 40 missing files to the same paths in the media library.",
         "priority": "critical"},
        {"title": "Foreign email addresses", "evidence_url": "https://packboxes.co.uk/contact/",
         "evidence_fact": "2 email addresses belong to another business",
         "business_impact": "Enquiries go to a competitor.",
         "why_it_matters": "A buyer emailing the site reaches someone else.",
         "fix": "Replace them with addresses on packboxes.co.uk.",
         "priority": "high"},
    ],
    "roadmap": [{"action": "Re-upload the missing images", "why_first": "Visible on every product page"},
                {"action": "Replace the foreign email addresses", "why_first": "Enquiries are going elsewhere"}],
}


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="packboxes.co.uk", start_url="https://packboxes.co.uk/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={"health": 72, "counts": {"Critical": 1}})
    s.add(crawl)
    s.flush()
    s.add(Page(crawl_id=crawl.id, url="https://packboxes.co.uk/", status=200, content_type="text/html",
               response_ms=900, inlinks=12, indexable=True, title="PackBoxes"))
    s.add(Issue(crawl_id=crawl.id, key="img-broken", module="Images",
                title="40 images return an error or do not load", detail="40 of 94 failed.",
                fix="Re-upload the missing files.", severity="high", impact=3, effort=2,
                confidence="Confirmed", source="check", pages=["https://packboxes.co.uk/"],
                evidence={}, priority=1.0, category="Critical"))
    s.add(RootCause(crawl_id=crawl.id, key="broken-images", title="Images are broken",
                    summary="Missing image files.", mechanism="Files were deleted.",
                    fix_steps=["Re-upload the files."], evidence=[], issue_keys=["img-broken"],
                    pages_affected=1, impact=3, effort=2, confidence="Confirmed", rank=1.0))
    s.commit()
    return s, crawl.id


def _store_review(s, crawl_id, status=AI_REVIEW_STATUS_READY, summary=None, review=None):
    s.add(AiReview(crawl_id=crawl_id, status=status, model="gemini-3.6-flash",
                   summary=REVIEW["summary"] if summary is None else summary,
                   review=dict(REVIEW) if review is None else review))
    s.commit()


# ---------- get_ai_review ----------
def test_get_ai_review_returns_stored_review(session):
    s, cid = session
    assert pdf.get_ai_review(s, cid) is None  # no row yet
    _store_review(s, cid)
    got = pdf.get_ai_review(s, cid)
    assert got["summary"] == REVIEW["summary"]
    assert [f["title"] for f in got["findings"]] == ["Broken product images", "Foreign email addresses"]
    assert got["findings"][0]["priority"] == "critical"
    assert [r["action"] for r in got["roadmap"]] == ["Re-upload the missing images",
                                                     "Replace the foreign email addresses"]
    assert got["model"] == "gemini-3.6-flash"


def test_get_ai_review_ignores_unavailable_and_empty_reviews(session):
    s, cid = session
    _store_review(s, cid, status=AI_REVIEW_STATUS_UNAVAILABLE, summary="", review={"findings": [], "roadmap": []})
    assert pdf.get_ai_review(s, cid) is None
    s.query(AiReview).delete()
    _store_review(s, cid, status=AI_REVIEW_STATUS_READY, summary="", review={"findings": [], "roadmap": []})
    assert pdf.get_ai_review(s, cid) is None


def test_get_ai_review_never_crashes_on_a_broken_session():
    class _Broken:
        def scalar(self, *a, **k):
            raise RuntimeError("table missing")
    assert pdf.get_ai_review(_Broken(), 1) is None


# ---------- Chromium PDF (report.html) ----------
def test_render_html_includes_summary_findings_and_roadmap(session):
    s, cid = session
    _store_review(s, cid)
    html = pdf.render_html(s, cid)
    assert "AI review" in html
    assert REVIEW["summary"] in html
    for f in REVIEW["findings"]:
        assert f["title"] in html and f["evidence_fact"] in html
        assert f["why_it_matters"] in html and f["fix"] in html
    for step in REVIEW["roadmap"]:
        assert step["action"] in html and step["why_first"] in html


def test_render_html_without_review_is_unchanged(session):
    s, cid = session
    html = pdf.render_html(s, cid)
    assert "AI review" not in html
    assert REVIEW["summary"] not in html
    assert "Broken product images" not in html
    # The rest of the report still renders.
    assert "packboxes.co.uk" in html and "Summary" in html and "Root causes" in html


def test_render_html_without_review_matches_no_review_data(session):
    """No stored review: report_data carries ai_review=None and the template
    renders no review section at all (no empty heading, no stray markup)."""
    s, cid = session
    assert pdf.report_data(s, cid)["ai_review"] is None
    html = pdf.render_html(s, cid)
    assert html.count("AI review") == 0


def test_render_html_escapes_review_markup(session):
    s, cid = session
    _store_review(s, cid, summary="Summary with <b>bold</b> and <script>alert(1)</script> in it.",
                  review={"summary": "x", "findings": [], "roadmap": []})
    html = pdf.render_html(s, cid)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ---------- Designed PDF (paperform sections) ----------
def test_build_sections_includes_review_as_second_section(session):
    s, cid = session
    _store_review(s, cid)
    _d, sections = paperform.build_sections(s, cid)
    assert [sec["heading"] for sec in sections[:2]] == ["Summary", "AI review"]
    body = sections[1]["body"]
    assert REVIEW["summary"] in body
    for f in REVIEW["findings"]:
        assert f["title"] in body and f["evidence_fact"] in body and f["fix"] in body
    for step in REVIEW["roadmap"]:
        assert step["action"] in body and step["why_first"] in body


def test_build_sections_without_review_is_unchanged(session):
    s, cid = session
    _d, sections = paperform.build_sections(s, cid)
    headings = [sec["heading"] for sec in sections]
    assert "AI review" not in headings
    assert headings[0] == "Summary" and headings[1] == "Site health at a glance"
    assert REVIEW["summary"] not in "\n".join(sec["body"] for sec in sections)


def test_build_sections_unavailable_review_is_not_included(session):
    s, cid = session
    _store_review(s, cid, status="unavailable", summary="", review={"findings": [], "roadmap": []})
    _d, sections = paperform.build_sections(s, cid)
    assert "AI review" not in [sec["heading"] for sec in sections]
    assert pdf.render_html(s, cid).count("AI review") == 0

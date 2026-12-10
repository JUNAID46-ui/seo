"""Round 46: the AI-review status values are one definition, not two literals.

The writer (api/ai_review.py) used to store status="ready" / "unavailable" and
the reader (reports/pdf.py) used to compare row.status != "ready" — two copies
of the same strings. A rename on one side silently broke the other: a review
the writer marked ready would be omitted from the PDF, or a stale review
would be re-run instead of served from cache. Both sides now import
AI_REVIEW_STATUS_READY / AI_REVIEW_STATUS_UNAVAILABLE from db/models.py,
next to the AiReview column itself.

These tests prove the agreement end to end, with a real SQLite session and
the real store_review / get_ai_review — not the constants compared to
themselves. If either side goes back to its own literal and that literal is
renamed, the ready review stops reaching the PDF and this fails. The wire
values themselves are pinned too, so a rename of the stored value is a
deliberate, visible change, not a silent one.

Run: SKIP_DB_TESTS=1 pytest tests/test_ai_review_status_constants.py -q
"""
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review  # noqa: E402
from db.models import AiReview, Base, Crawl, Link, Page, Site, AI_REVIEW_STATUS_READY, AI_REVIEW_STATUS_UNAVAILABLE  # noqa: E402
from reports import pdf  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

REVIEW = {"summary": "The site is in decent shape, but 40 of 94 images are broken.",
          "findings": [{"title": "Broken product images",
                        "evidence_url": "https://packboxes.co.uk/",
                        "evidence_fact": "40 of 94 images return 404",
                        "business_impact": "Visitors see broken image icons and leave.",
                        "why_it_matters": "Product photos are how buyers judge a box supplier.",
                        "fix": "Re-upload the 40 missing files.", "priority": "critical"}],
          "roadmap": [{"action": "Re-upload the missing images", "why_first": "Visible everywhere"}]}


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    site = Site(domain="packboxes.co.uk", start_url="https://packboxes.co.uk/")
    s.add(site)
    s.flush()
    crawl = Crawl(site_id=site.id, status="done", stats={})
    s.add(crawl)
    s.commit()
    return s, crawl.id


def test_constants_pin_the_wire_values():
    """The stored values are "ready" / "unavailable"; renaming one is a
    deliberate change to the stored data, not something a refactor can do
    by accident."""
    assert AI_REVIEW_STATUS_READY == "ready"
    assert AI_REVIEW_STATUS_UNAVAILABLE == "unavailable"


def test_writer_and_reader_share_the_same_definition():
    """Both modules import the same objects from db.models, not their own
    copies of the strings."""
    assert ai_review.AI_REVIEW_STATUS_READY is AI_REVIEW_STATUS_READY
    assert ai_review.AI_REVIEW_STATUS_UNAVAILABLE is AI_REVIEW_STATUS_UNAVAILABLE
    assert pdf.AI_REVIEW_STATUS_READY is AI_REVIEW_STATUS_READY


def test_review_written_ready_is_shown_in_the_pdf(session):
    """The writer stores a ready review; the reader shows it. If the writer
    renamed its value and the reader did not (or vice versa), the PDF gets
    None here and this fails."""
    s, cid = session
    ai_review.store_review(s, cid, status=AI_REVIEW_STATUS_READY, model="gemini-3.6-flash",
                           summary=REVIEW["summary"], review=dict(REVIEW), prompt_chars=100, error=None)
    got = pdf.get_ai_review(s, cid)
    assert got is not None
    assert got["summary"] == REVIEW["summary"]
    assert got["findings"][0]["title"] == "Broken product images"
    assert s.scalar(select(AiReview).where(AiReview.crawl_id == cid)).status == AI_REVIEW_STATUS_READY


def test_review_written_unavailable_is_hidden_from_the_pdf(session):
    """An unavailable review is stored (so the next POST retries the model)
    but never shown in the PDF."""
    s, cid = session
    ai_review.store_review(s, cid, status=AI_REVIEW_STATUS_UNAVAILABLE, model=None, summary="",
                           review={"findings": [], "roadmap": [], "dropped_unverified": 0},
                           prompt_chars=0, error="The AI service did not return a usable review.")
    assert pdf.get_ai_review(s, cid) is None

"""P2-10: rules chat has intents for the newest checks (contact, footer, NAP).

Before this fix no intent matched "email", "phone", "whatsapp", "footer",
"hidden", "NAP" or "google listing": "which images are broken?" fell through
to the ``alt`` intent (wrong answer) and "is our phone number valid?" matched
nothing. The new intents answer from the ``foreign-emails``,
``phone-invalid``, ``whatsapp-mismatch``, ``img-broken``,
``duplicate-footer``, ``hidden-footer`` and ``nap-*-mismatch`` issues,
including the evidence rows (the broken image URLs, the foreign addresses,
the site-vs-Google values) that the generic issue block does not show.

Every question is answered on both paths — the lazy DB path (a fresh
``CrawlData`` on a live session) and the in-memory local path (a fake built
from the same rows) — and the two answers must be identical. Mocks only:
in-memory SQLite, no key, no network, no live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import chat  # noqa: E402
from db.models import Base, Crawl, Issue, Link, Page, Site  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

HOME = "https://example.com/"
CONTACT = "https://example.com/contact/"
OLD = "https://example.com/old-page/"


def _issue(crawl_id, key, title, detail, fix, pages, evidence, category="Quick win",
           confidence="Likely", priority=50.0):
    return Issue(crawl_id=crawl_id, key=key, module="Local SEO", title=title,
                 detail=detail, fix=fix, severity="medium", impact=2, effort=1,
                 confidence=confidence, source="check", pages=pages,
                 evidence=evidence, priority=priority, category=category)


def _pages(s, crawl_id):
    s.add_all([
        Page(crawl_id=crawl_id, source="crawl", content_type="text/html", url=HOME,
             status=200, indexable=True, title="Example Home",
             meta_description="Example meta", h1=["Welcome"], response_ms=120,
             inlinks=5, word_count=200, depth=0,
             images=[{"src": "https://example.com/a.jpg", "alt": None},
                     {"src": "https://example.com/b.jpg", "alt": "a photo"}]),
        Page(crawl_id=crawl_id, source="crawl", content_type="text/html", url=CONTACT,
             status=200, indexable=True, title="Contact",
             meta_description="Contact us", h1=["Contact"], response_ms=90,
             inlinks=2, word_count=100, depth=1, images=[]),
        Page(crawl_id=crawl_id, source="crawl", content_type="text/html", url=OLD,
             status=404, indexable=False, index_reason="Not found", title=None,
             meta_description=None, h1=[], response_ms=80, inlinks=0,
             word_count=0, depth=1, images=[]),
    ])


ISSUES_A = [
    ("img-broken", "2 images return an error or do not load (2 of 10 checked)",
     "2 of 10 unique images probed across the site failed to load. Visitors see a broken image icon instead of the product or photo, and the page looks unfinished.",
     "Re-upload the missing files to the same paths (or update the image URLs to the files that exist) and check the media library for files deleted during a migration.",
     [HOME, CONTACT],
     {"broken": 2, "checked": 10,
      "images": [{"Image": "https://example.com/broken.jpg", "Problem": "HTTP 404", "Pages": 2},
                 {"Image": "https://example.com/missing.png", "Problem": "HTTP 500", "Pages": 1}]},
     "Critical", "Confirmed", 90.0),
    ("foreign-emails", "1 email address on the site belongs to another domain",
     "These addresses use someone else's domain, so enquiries and replies go to another business.",
     "Replace every address below with an address on your own domain, in the footer, contact page and schema.",
     [HOME, CONTACT],
     {"emails": [{"Email": "support@other-business.com", "Domain": "other-business.com", "Pages": 2}]},
     "Quick win", "Likely", 50.0),
    ("phone-invalid", "1 phone number on the site is not a valid UK number",
     "A visitor who dials one of these gets nothing, or the wrong business.",
     "Correct the number everywhere it appears: header, footer, contact page, LocalBusiness schema and any tel: links.",
     [CONTACT],
     {"phones": [{"Number": "020 7946 095", "Problem": "too short", "Pages": 1, "In a tel: link": "yes"}]},
     "Quick win", "Confirmed", 50.0),
    ("whatsapp-mismatch", "1 WhatsApp number does not match the site's main phone",
     "The floating WhatsApp button dials a different number from the one in the header and footer.",
     "Set the WhatsApp link to the business's real number, in international format without the +.",
     [HOME],
     {"numbers": [{"WhatsApp number": "447700900999",
                   "Problem": "different from the main phone (ends 0958)",
                   "Main phone": "...0958", "Pages": 1}]},
     "Quick win", "Likely", 50.0),
    ("duplicate-footer", "2 pages have more than one footer",
     "Two footers render on the same page, so the links, contact details and copyright repeat.",
     "Keep one footer. In the theme customiser or the page builder's Theme Builder, disable the footer location you do not use and delete the duplicate block.",
     [HOME, CONTACT], {}, "Nice to have", "Likely", 10.0),
    ("hidden-footer", "1 footer is hidden on 1 page",
     "A footer exists in the HTML but is hidden, so visitors never see its links or contact details while crawlers still read them.",
     "Either show the footer (remove the hiding style or attribute) or delete it.",
     [HOME], {}, "Nice to have", "Confirmed", 10.0),
    ("hidden-content", "1 main content block is hidden on 1 page",
     "The main content of the page is hidden with display:none, so visitors see an empty page while the text is still in the HTML.",
     "Remove the hiding style or attribute from the main content, or delete the block if it should not be there.",
     [CONTACT], {}, "Nice to have", "Confirmed", 10.0),
    ("nap-name-mismatch", "Business name on the site does not match Google",
     "Search engines match a business across the web by its exact name. A different spelling on the site and on Google reads as two different businesses.",
     "Use the exact name from the Google Business Profile everywhere: header, footer, contact page and LocalBusiness schema.",
     [HOME],
     {"Site": "Example Ltd", "Google": "Example Limited",
      "Source": "Google Business Profile", "Matched business": "Example Limited"},
     "Quick win", "Likely", 40.0),
    ("nap-phone-mismatch", "Phone number on the site does not match Google",
     "Customers ring the number on the site, but Google shows another one.",
     "Use the phone number from the Google Business Profile everywhere: header, footer, contact page and LocalBusiness schema.",
     [HOME, CONTACT],
     {"Site": "020 7946 0958", "Google": "020 7946 0000", "Source": "Google Business Profile"},
     "Quick win", "Likely", 40.0),
    ("nap-hours-mismatch", "Opening hours on the site do not match Google",
     "Customers plan visits and calls from the hours they see. Different hours on the site and on Google send people at the wrong time.",
     "Use the opening hours from the Google Business Profile on the contact page, footer and LocalBusiness schema.",
     [HOME],
     {"Site": "Mon-Fri 9:00-17:00", "Google": "Mon-Sat 9:00-18:00", "Source": "Google Business Profile"},
     "Quick win", "Likely", 40.0),
]

ISSUES_B = [
    ("missing-title", "1 HTML page has no title",
     "A page with no title shows the URL in search results.",
     "Write a unique title for the page.", [CONTACT], {},
     "Quick win", "Likely", 20.0),
]

ISSUES_C = [
    ("nap-not-on-google", "Business not found on Google listings",
     'Google was searched for "Example Ltd" (Knowledge Graph and Places) and no matching business was found.',
     "Create and verify a Google Business Profile for the business, using exactly the name, address and phone shown on the website.",
     [], {}, "Nice to have", "Needs manual check", 10.0),
]


@pytest.fixture(scope="module")
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-03 00:00:00")

    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine, expire_on_commit=False)
    s = make()
    site = Site(domain="example.com", start_url=HOME)
    s.add(site)
    s.flush()
    crawls = {}
    for label, issues in (("a", ISSUES_A), ("b", ISSUES_B), ("c", ISSUES_C)):
        crawl = Crawl(site_id=site.id, status="done", stats={"health": 72})
        s.add(crawl)
        s.flush()
        _pages(s, crawl.id)
        s.add_all([_issue(crawl.id, *spec) for spec in issues])
        s.flush()
        crawls[label] = crawl.id
    s.commit()

    # The old in-memory path, built from the same rows: every lazy-path
    # answer below must equal this object's answer exactly.
    def _local(crawl_id):
        load = make()
        pages = load.query(Page).filter(Page.crawl_id == crawl_id,
                                       Page.source != "external").order_by(Page.id).all()
        issues = load.query(Issue).filter(Issue.crawl_id == crawl_id).all()
        issues.sort(key=lambda i: (chat.CATEGORY_ORDER.get(i.category, 9), -(i.priority or 0)))
        local = chat.CrawlData.__new__(chat.CrawlData)
        local.site = SimpleNamespace(domain="example.com", start_url=HOME)
        local.id = crawl_id
        local.crawl = SimpleNamespace(stats={"health": 72}, status="done")
        local.pages = pages
        local.html = [p for p in pages if p.status == 200 and "html" in (p.content_type or "html")]
        local.issues = issues
        local.causes = []
        local.psi = []
        local.sitemap = set()
        local.by_url = {p.url: p for p in pages}
        return local

    out = {"make": make, "crawls": crawls,
           "local": {label: _local(cid) for label, cid in crawls.items()}}
    yield out


def _db(env, label):
    return chat.CrawlData(env["make"](), env["crawls"][label])


def _both(env, label, question):
    """(db answer, local answer): equal for every question below."""
    return chat.rule_answer(_db(env, label), question), chat.rule_answer(env["local"][label], question)


# (question, text that must appear, text that must not appear)
QUESTIONS_A = [
    ("which images are broken?",
     "https://example.com/broken.jpg", "no alt attribute"),
    ("are there any broken images on the site?",
     "https://example.com/missing.png", "no alt attribute"),
    ("which images fail to load?",
     "Broken images:", "no alt attribute"),
    ("explain the broken images issue",
     "https://example.com/broken.jpg", "no alt attribute"),
    ("are there foreign emails on the site?",
     "support@other-business.com", None),
    ("which emails belong to another domain?",
     "other-business.com", None),
    ("is our phone number valid?",
     "020 7946 095", None),
    ("does our whatsapp number match our main phone?",
     "447700900999", None),
    ("do we have duplicate footers?",
     "more than one footer", None),
    ("is there a hidden footer?",
     "hidden", None),
    ("is any content hidden on the site?",
     "main content block is hidden", None),
    ("does our business name match Google?",
     "Example Limited", None),
    ("does our phone match the google listing?",
     "020 7946 0000", None),
    ("show me the google listing",
     "Site: Example Ltd", None),
]

QUESTIONS_B = [
    ("which images are broken?",
     "No broken images were found", None),
    ("are there foreign emails on the site?",
     "No email addresses from another domain", None),
    ("is our phone number valid?",
     "No invalid phone numbers", None),
    ("does our whatsapp number match our main phone?",
     "No WhatsApp mismatch", None),
    ("do we have duplicate footers?",
     "No duplicate or hidden footers", None),
    ("does our business name match Google?",
     "No name, address, phone, hours or website mismatches", None),
]

QUESTIONS_C = [
    ("does our business name match Google?",
     "Business not found on Google listings", None),
]


def test_new_intents_answer_from_issues(env):
    for question, must, must_not in QUESTIONS_A:
        (ans_db, src_db), (ans_local, src_local) = _both(env, "a", question)
        assert (ans_db, src_db) == (ans_local, src_local), question
        assert must in ans_db, question
        if must_not:
            assert must_not not in ans_db, question


def test_broken_image_question_does_not_hit_alt(env):
    ans, sources = chat.rule_answer(_db(env, "a"), "which images are broken?")
    assert "no alt attribute" not in ans
    assert "https://example.com/broken.jpg" in ans
    assert sources == [HOME, CONTACT]
    ans, _ = chat.rule_answer(env["local"]["a"], "which images are broken?")
    assert "no alt attribute" not in ans and "https://example.com/broken.jpg" in ans


def test_alt_intent_still_answers_missing_alt(env):
    (ans_db, _), (ans_local, _) = _both(env, "a", "which images have no alt text?")
    assert ans_db == ans_local
    assert "no alt attribute" in ans_db and "Broken images" not in ans_db
    (ans_db, _), _ = _both(env, "a", "images without alt")
    assert "no alt attribute" in ans_db


def test_none_found_answers(env):
    for question, must, _ in QUESTIONS_B:
        (ans_db, src_db), (ans_local, src_local) = _both(env, "b", question)
        assert (ans_db, src_db) == (ans_local, src_local), question
        assert must in ans_db, question
        assert src_db == [] and src_local == [], question


def test_nap_not_on_google(env):
    for question, must, _ in QUESTIONS_C:
        (ans_db, src_db), (ans_local, src_local) = _both(env, "c", question)
        assert (ans_db, src_db) == (ans_local, src_local), question
        assert must in ans_db, question


def test_unrelated_question_hits_no_new_intent(env):
    (ans_db, src_db), (ans_local, src_local) = _both(env, "a", "what is the weather in Lahore")
    assert (ans_db, src_db) == (ans_local, src_local)
    assert "could not match" in ans_db and src_db == []


def test_existing_intents_unchanged(env):
    (ans_db, _), (ans_local, _) = _both(env, "a", "which pages return 404?")
    assert ans_db == ans_local
    assert "1 URL returned 4xx" in ans_db and "/old-page/" in ans_db
    (ans_db, _), (ans_local, _) = _both(env, "a", "what should I fix first?")
    assert ans_db == ans_local
    assert "Fix in this order" in ans_db and "images return an error" in ans_db
    (ans_db, _), _ = _both(env, "a", "email me the report")
    assert "Download PDF" in ans_db or "PDF" in ans_db


def test_nap_answer_lists_site_vs_google(env):
    ans, sources = chat.rule_answer(_db(env, "a"), "does our business name match Google?")
    assert "Site: Example Ltd" in ans and "Google: Example Limited" in ans
    assert "Matched business: Example Limited" in ans
    assert sources == [HOME, CONTACT]
    ans, _ = chat.rule_answer(_db(env, "a"), "does our phone match the google listing?")
    assert "Site: 020 7946 0958" in ans and "Google: 020 7946 0000" in ans

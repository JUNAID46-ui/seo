"""LLM audit review tests. The model is always faked: no key and no network are needed,
and no database is needed — the crawl data is built from plain objects."""
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review  # noqa: E402
from fastapi import HTTPException  # noqa: E402


# ---------- fake crawl data ----------
def _page(url, status=200, ms=500, inlinks=1, title="Page", images=None, nap=None):
    return SimpleNamespace(url=url, final_url=None, source="crawl", status=status,
                           content_type="text/html", response_ms=ms, inlinks=inlinks,
                           indexable=status == 200, index_reason=None, title=title,
                           images=images or [], nap=nap or {}, depth=0)


def _issue(key, title, pages, fix="Fix it.", detail="Detail.", evidence=None, category="Critical",
           priority=None):
    return SimpleNamespace(key=key, title=title, category=category, pages=pages,
                           confidence="Confirmed", fix=fix, detail=detail, evidence=evidence or {},
                           priority=priority)


def _cause(title, summary, pages_affected, fix_steps):
    return SimpleNamespace(title=title, summary=summary, pages_affected=pages_affected, fix_steps=fix_steps)


def _data(pages, issues, causes=None, psi=None, health=72):
    d = SimpleNamespace(crawl=SimpleNamespace(status="done", stats={"health": health}),
                        id=1, pages=pages, issues=issues, causes=causes or [], psi=psi or [])
    d.domain = "packboxes.co.uk"
    d.path = lambda url: urlsplit(url).path or "/"
    return d


def _packboxes_data():
    pages = [
        _page("https://packboxes.co.uk/", ms=900, inlinks=12, title="PackBoxes",
              images=[{"src": "https://packboxes.co.uk/a.jpg", "alt": None}],
              nap={"phones": ["01234 567890"], "emails": ["info@competitor.com"]}),
        _page("https://packboxes.co.uk/products/", ms=2400, inlinks=8, title="Products"),
        _page("https://packboxes.co.uk/gone/", status=404, ms=300, inlinks=5, title="Gone"),
    ]
    issues = [
        _issue("img-broken", "40 images return an error or do not load (40 of 94 checked)",
               ["https://packboxes.co.uk/"], fix="Re-upload the missing files.",
               detail="40 of 94 unique images failed to load.",
               evidence={"broken": 40, "checked": 94, "images": [{"Image": "https://packboxes.co.uk/a.jpg", "Problem": "HTTP 404", "Pages": 1}]}),
        _issue("foreign-emails", "2 email addresses belong to another business",
               ["https://packboxes.co.uk/"], fix="Replace them with your own domain."),
        _issue("duplicate-footer", "2 pages have more than one footer",
               ["https://packboxes.co.uk/"], fix="Keep one footer."),
    ]
    causes = [_cause("Contact details are wrong", "Emails and phones belong to someone else.", 3,
                     ["Replace the foreign emails", "Fix the phone number"])]
    return _data(pages, issues, causes)


GOOD_REVIEW = {
    "summary": "The site is in decent shape, but **40 of 94 images are broken**, which hurts product pages most.",
    "findings": [
        {"title": "Broken product images", "evidence_url": "https://packboxes.co.uk/",
         "evidence_fact": "40 of 94 images return 404",
         "business_impact": "Visitors see broken image icons and leave without enquiring.",
         "why_it_matters": "Product photos are how buyers judge a box supplier.",
         "fix": "Re-upload the 40 missing files to the same paths in the media library.",
         "priority": "critical"},
        {"title": "Invented problem", "evidence_url": "https://not-a-real-site.example/secret/",
         "evidence_fact": "made up", "business_impact": "x", "why_it_matters": "x", "fix": "x",
         "priority": "high"},
    ],
    "roadmap": [{"action": "Re-upload the missing images", "why_first": "Visible on every product page"},
                {"action": "Fix the duplicate footer", "why_first": "It repeats on every page"}],
}


def _model_reply(review):
    def post(url, body):
        return {"choices": [{"message": {"content": json.dumps(review)}}]}
    return post


# ---------- packing ----------
def test_pack_stays_within_budget_and_has_no_raw_html():
    pages = [_page(f"https://packboxes.co.uk/p{n}/", title="<script>alert(1)</script> <b>bold</b>",
                   images=[{"src": f"https://packboxes.co.uk/{n}.jpg", "alt": None}]) for n in range(30)]
    issues = [_issue(f"issue-{n}", f"Problem {n} <img src=x>", [f"https://packboxes.co.uk/p{n}/"],
                     fix="Do this. " * 100, detail="Detail " * 100) for n in range(40)]
    d = _data(pages, issues)
    packed = ai_review.packed_json(d)
    assert len(packed) <= ai_review.PACK_BUDGET
    assert re.search(r"<[a-zA-Z/]", packed) is None


def test_pack_over_budget_drops_whole_entries_and_parses():
    """P2-17: an over-budget digest is trimmed by dropping whole list entries,
    never by slicing the JSON string — so it still parses, no URL is cut
    mid-way, and a truncation note records what was omitted."""
    pages = [_page(f"https://packboxes.co.uk/p{n}/", title=f"Page {n} with a long descriptive title",
                   images=[{"src": f"https://packboxes.co.uk/{n}.jpg", "alt": None}]) for n in range(30)]
    issues = [_issue(f"issue-{n}", f"Problem {n} with a long descriptive title about the page issue",
                     [f"https://packboxes.co.uk/p{n}/"],
                     fix="Do this now to fix the problem on the page. " * 20,
                     detail="Detail about the problem on the page. " * 20) for n in range(40)]
    d = _data(pages, issues)
    assert len(json.dumps(ai_review.pack_review_data(d), default=str)) > ai_review.PACK_BUDGET
    packed = ai_review.packed_json(d)
    assert len(packed) <= ai_review.PACK_BUDGET
    data = json.loads(packed)  # parses: no mid-JSON cut
    assert "truncation" in data
    assert data["truncation"]["dropped_issues"] == 40 - len(data["issues"])
    assert data["truncation"]["dropped_issues"] > 0
    assert "11000" in data["truncation"]["note"] and "omitted" in data["truncation"]["note"]
    assert data["issue_count"] == 40  # totals stay visible alongside the trimmed list
    # No URL cut mid-way: every URL in the packed string is a whole input URL.
    urls = {p.url for p in pages} | {u for i in issues for u in i.pages}
    found = set(re.findall(r"https?://[^\s'\"<>)\]]+", packed))
    assert found and found <= urls


def test_pack_under_budget_has_no_truncation_note():
    data = json.loads(ai_review.packed_json(_packboxes_data()))
    assert "truncation" not in data


def test_pack_keeps_highest_priority_issues_when_over_budget():
    """P2-17: low-priority issues listed first must not crowd out the critical
    ones listed last — the digest keeps the highest-priority findings."""
    pages = [_page(f"https://packboxes.co.uk/p{n}/", title=f"Page {n}") for n in range(5)]
    issues = [_issue(f"low-{n}", f"Minor problem {n} with a long descriptive title about the page",
                     ["https://packboxes.co.uk/p0/"],
                     fix="Do this now to fix the minor problem on the page. " * 20,
                     category="Nice to have", priority=1) for n in range(25)]
    issues += [_issue(f"critical-{n}", f"Critical problem {n} with a long descriptive title about the page",
                      ["https://packboxes.co.uk/p0/"],
                      fix="Fix this now to stop losing sales on the page. " * 20,
                      category="Critical", priority=90) for n in range(3)]
    d = _data(pages, issues)
    data = json.loads(ai_review.packed_json(d))
    keys = [i["key"] for i in data["issues"]]
    assert keys[:3] == ["critical-0", "critical-1", "critical-2"]
    assert len(keys) < 28 and "low-24" not in keys  # lowest-priority tail dropped first
    assert data["truncation"]["dropped_issues"] == 28 - len(keys)


def test_text_truncates_at_word_boundary_not_mid_word_or_url():
    s = "Fix the broken links on the product pages and re-upload the missing files today."
    out = ai_review._text(s, 40)
    assert len(out) <= 40
    assert s.startswith(out) and s[len(out)] == " "  # cut at a space, not mid-word
    assert ai_review._text("short", 200) == "short"
    assert ai_review._text(None) == ""
    url = "https://packboxes.co.uk/" + "a" * 100 + "/image.jpg"
    out = ai_review._text(url, 40)
    assert out == "https://packboxes.co.uk"  # one long token: cut at a / separator


def test_pack_includes_contact_footer_image_and_speed_sections():
    d = _packboxes_data()
    packed = ai_review.pack_review_data(d)
    assert packed["images"] == {"broken": 40, "checked": 94, "examples": ["https://packboxes.co.uk/a.jpg"]}
    assert packed["contact"][0]["key"] == "foreign-emails"
    assert packed["footers"][0]["key"] == "duplicate-footer"
    assert packed["slowest_pages"][0]["url"] == "https://packboxes.co.uk/products/"
    assert packed["broken_pages"][0]["url"] == "https://packboxes.co.uk/gone/"
    assert "info@competitor.com" in packed["nap_sample"]["emails"]


# ---------- grounding ----------
def test_grounding_drops_invented_url_finding():
    d = _packboxes_data()
    cleaned, dropped = ai_review.validate_review(GOOD_REVIEW, d)
    assert dropped == 1
    assert [f["title"] for f in cleaned["findings"]] == ["Broken product images"]
    assert cleaned["findings"][0]["priority"] == "critical"
    assert len(cleaned["roadmap"]) == 2


def test_grounding_drops_finding_that_mentions_invented_url_in_fix():
    d = _packboxes_data()
    raw = {"summary": "s", "findings": [
        {"title": "Real title", "evidence_url": "https://packboxes.co.uk/",
         "evidence_fact": "40 of 94 images return 404", "business_impact": "x",
         "why_it_matters": "x", "fix": "See https://not-a-real-site.example/how-to for details.",
         "priority": "high"}], "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, d)
    assert dropped == 1 and cleaned["findings"] == []


def test_grounding_keeps_path_evidence():
    d = _packboxes_data()
    raw = {"summary": "s", "findings": [
        {"title": "Slow product page", "evidence_url": "/products/",
         "evidence_fact": "slowest page at 2400 ms", "business_impact": "x",
         "why_it_matters": "x", "fix": "Speed it up.", "priority": "medium"}], "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, d)
    assert dropped == 0 and len(cleaned["findings"]) == 1


def test_grounding_drops_incomplete_finding():
    d = _packboxes_data()
    raw = {"summary": "s", "findings": [
        {"title": "No evidence at all", "evidence_url": "", "evidence_fact": "",
         "business_impact": "x", "why_it_matters": "x", "fix": "x", "priority": "high"}],
        "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, d)
    assert dropped == 1 and cleaned["findings"] == []


# ---------- model call ----------
def test_call_review_model_parses_fenced_json():
    out = ai_review.call_review_model("{}", "packboxes.co.uk", 1,
                                      post=lambda u, b: {"choices": [{"message": {"content": "```json\n" + json.dumps(GOOD_REVIEW) + "\n```"}}]})
    assert out["findings"][0]["title"] == "Broken product images"


def test_call_review_model_failure_returns_none():
    def boom(url, body):
        raise RuntimeError("provider down")
    assert ai_review.call_review_model("{}", "packboxes.co.uk", 1, post=boom) is None
    assert ai_review.call_review_model("{}", "packboxes.co.uk", 1,
                                       post=lambda u, b: {"choices": [{"message": {"content": "not json"}}]}) is None


# ---------- generate + caching (fake session + fake store) ----------
class _Store:
    def __init__(self):
        self.row = None

    def get(self, s, crawl_id):
        return self.row

    def save(self, s, crawl_id, **kw):
        if self.row is None:
            self.row = SimpleNamespace(crawl_id=crawl_id, created_at=datetime(2026, 12, 3, 10, 0, 0))
        for k, v in kw.items():
            setattr(self.row, k, v)
        return self.row


class _Session:
    def __init__(self, crawl):
        self._crawl = crawl

    def get(self, model, crawl_id):
        return self._crawl


def _setup_generate(monkeypatch, data):
    store = _Store()
    monkeypatch.setattr(ai_review, "CrawlData", lambda s, cid: data)
    monkeypatch.setattr(ai_review, "get_review", store.get)
    monkeypatch.setattr(ai_review, "store_review", store.save)
    monkeypatch.setattr(ai_review, "ai_configured", lambda: True)
    monkeypatch.setattr(ai_review, "ai_model", lambda: "gemini-3.6-flash")
    return store


def test_generate_review_caches_second_post(monkeypatch):
    data = _packboxes_data()
    store = _setup_generate(monkeypatch, data)
    calls = []

    def post(url, body):
        calls.append(body)
        return {"choices": [{"message": {"content": json.dumps(GOOD_REVIEW)}}]}

    s = _Session(SimpleNamespace(status="done"))
    first = ai_review.generate_review(s, 1, post=post)
    assert first["status"] == ai_review.AI_REVIEW_STATUS_READY and len(first["findings"]) == 1 and first["dropped_unverified"] == 1
    assert first["model"] == "gemini-3.6-flash" and len(calls) == 1
    second = ai_review.generate_review(s, 1, post=post)
    assert second == first and len(calls) == 1  # cached: no second model call
    ai_review.generate_review(s, 1, post=post, refresh=True)
    assert len(calls) == 2  # refresh re-calls the model


def test_generate_review_ai_failure_is_unavailable_and_rules_untouched(monkeypatch):
    data = _packboxes_data()
    store = _setup_generate(monkeypatch, data)
    before = [i.key for i in data.issues]
    s = _Session(SimpleNamespace(status="done"))

    def boom(url, body):
        raise RuntimeError("503 overloaded")

    out = ai_review.generate_review(s, 1, post=boom)
    assert out["status"] == ai_review.AI_REVIEW_STATUS_UNAVAILABLE and "unaffected" in (out["error"] or "")
    assert out["findings"] == []
    assert [i.key for i in data.issues] == before  # the rules report was not touched
    assert store.row.status == ai_review.AI_REVIEW_STATUS_UNAVAILABLE


def test_generate_review_404_and_409(monkeypatch):
    data = _packboxes_data()
    _setup_generate(monkeypatch, data)
    with pytest.raises(HTTPException) as e:
        ai_review.generate_review(_Session(None), 1)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        ai_review.generate_review(_Session(SimpleNamespace(status="running")), 1)
    assert e.value.status_code == 409


# ---------- B-N13 / B-N14 / B-N19: claims, drift, contradictions ----------
def _claims_data():
    """Synthetic packboxes-shaped crawl: a trust claim in the homepage title,
    an off-topic CBD post, contradictory minimum orders, and 24/7 hours on one
    page versus fixed hours on another (PB-09, PB-10, PB-18 evidence)."""
    pages = [
        _page("https://packboxes.co.uk/", ms=900, inlinks=12,
              title="PackBoxes UK - Trusted by 10,000 Companies",
              nap={"phones": ["01234 567890"], "hours": ["Open 24 hours"]}),
        _page("https://packboxes.co.uk/custom-vape-boxes/", ms=1200, inlinks=6,
              title="Custom Vape Boxes - No Minimum Order Required"),
        _page("https://packboxes.co.uk/blog/what-is-cbd-used-for/", ms=800, inlinks=2,
              title="What Is CBD Used For in the NHS?"),
        _page("https://packboxes.co.uk/contact/", ms=700, inlinks=4,
              title="Contact PackBoxes UK",
              nap={"hours": ["Mon-Fri 9:00am-5:00pm"]}),
        _page("https://packboxes.co.uk/custom-boxes/", ms=1100, inlinks=5,
              title="Custom Boxes - Starting from 50 Boxes"),
    ]
    return _data(pages, [])


CLAIMS_REVIEW = {
    "summary": "The site makes big claims it cannot back up, has off-topic blog posts, and contradicts itself on minimum order and hours.",
    "findings": [
        {"title": "Unsubstantiated claim: trusted by 10,000 companies", "evidence_url": "https://packboxes.co.uk/",
         "evidence_fact": "Homepage title claims 'Trusted by 10,000 Companies' with no supporting evidence in the data",
         "business_impact": "Buyers who check the claim and find nothing lose trust.",
         "why_it_matters": "A big trust claim with no proof makes the site look unreliable.",
         "fix": "Remove the claim or add a verifiable source, for example a customer list or review count.",
         "priority": "high"},
        {"title": "Off-topic blog post about CBD", "evidence_url": "https://packboxes.co.uk/blog/what-is-cbd-used-for/",
         "evidence_fact": "Blog title 'What Is CBD Used For in the NHS?' on a packaging site",
         "business_impact": "Off-topic posts dilute the site's topical focus and waste crawl budget.",
         "why_it_matters": "A packaging buyer does not need CBD health advice from a box supplier.",
         "fix": "Prune the post or noindex it.",
         "priority": "medium"},
        {"title": "Contradictory minimum order", "evidence_url": "https://packboxes.co.uk/custom-vape-boxes/",
         "evidence_fact": "This page says 'No Minimum Order Required'; https://packboxes.co.uk/custom-boxes/ says 'Starting from 50 Boxes'",
         "business_impact": "Buyers get different answers depending on the page and may abandon the quote.",
         "why_it_matters": "Contradictory order terms confuse buyers at the point of ordering.",
         "fix": "Pick one minimum order and use the same wording on every product page.",
         "priority": "high"},
    ],
    "roadmap": [{"action": "Fix the minimum order wording", "why_first": "It blocks orders directly"}],
}


def test_pack_includes_page_titles_and_hours_claims():
    packed = ai_review.pack_review_data(_claims_data())
    assert packed["page_titles"][0] == {"url": "https://packboxes.co.uk/",
                                        "title": "PackBoxes UK - Trusted by 10,000 Companies"}
    assert [t["title"] for t in packed["page_titles"]] == [
        "PackBoxes UK - Trusted by 10,000 Companies",
        "Custom Vape Boxes - No Minimum Order Required",
        "What Is CBD Used For in the NHS?",
        "Contact PackBoxes UK",
        "Custom Boxes - Starting from 50 Boxes",
    ]
    assert packed["hours_claims"] == [
        {"hours": "Open 24 hours", "pages": ["https://packboxes.co.uk/"]},
        {"hours": "Mon-Fri 9:00am-5:00pm", "pages": ["https://packboxes.co.uk/contact/"]},
    ]


def test_pack_page_titles_capped_at_15():
    pages = [_page(f"https://packboxes.co.uk/p{n}/", title=f"Page {n}") for n in range(30)]
    packed = ai_review.pack_review_data(_data(pages, []))
    assert len(packed["page_titles"]) == 15
    assert packed["page_titles"][0]["title"] == "Page 0"


def test_prompt_asks_for_claims_drift_and_contradictions():
    packed = ai_review.packed_json(_claims_data())
    seen = {}

    def post(url, body):
        seen["body"] = body
        return {"choices": [{"message": {"content": json.dumps(GOOD_REVIEW)}}]}

    ai_review.call_review_model(packed, "packboxes.co.uk", 1, post=post)
    system = seen["body"]["messages"][0]["content"]
    # The three new tasks, with prompt-only wording (not words from the digest).
    assert "Unsubstantiated claims" in system and "best in the UK" in system
    assert "Off-topic pages" in system and "prune, merge, or noindex" in system
    assert "Contradictory claims" in system and "BOTH sides" in system
    # And the digest actually sent carries the evidence for them.
    assert '"page_titles"' in system and '"hours_claims"' in system
    assert "What Is CBD Used For in the NHS?" in system


def test_prompt_asks_for_template_demo_content():
    packed = ai_review.packed_json(_claims_data())
    seen = {}

    def post(url, body):
        seen["body"] = body
        return {"choices": [{"message": {"content": json.dumps(GOOD_REVIEW)}}]}

    ai_review.call_review_model(packed, "packboxes.co.uk", 1, post=post)
    system = seen["body"]["messages"][0]["content"]
    # The fourth task (B-N23), with prompt-only wording (not words from the digest).
    assert "Leftover template" in system and "demo content" in system
    assert "another business" in system and "different brand name, city, or email domain" in system
    assert "Do not flag the site's own brand" in system


def test_review_keeps_claim_drift_and_contradiction_findings_when_grounded():
    cleaned, dropped = ai_review.validate_review(CLAIMS_REVIEW, _claims_data())
    assert dropped == 0
    assert [f["title"] for f in cleaned["findings"]] == [
        "Unsubstantiated claim: trusted by 10,000 companies",
        "Off-topic blog post about CBD",
        "Contradictory minimum order",
    ]


def test_review_drops_claim_drift_and_contradiction_findings_when_ungrounded():
    raw = {"summary": "s", "findings": [
        {"title": "Unsubstantiated claim on another site", "evidence_url": "https://other-site.example/",
         "evidence_fact": "Claims to be the best in the UK", "business_impact": "x",
         "why_it_matters": "x", "fix": "Remove the claim.", "priority": "high"},
        {"title": "Off-topic page", "evidence_url": "https://packboxes.co.uk/blog/what-is-cbd-used-for/",
         "evidence_fact": "CBD post on a packaging site", "business_impact": "x",
         "why_it_matters": "x", "fix": "See https://not-a-real-site.example/guide for how to prune it.",
         "priority": "medium"},
        {"title": "Contradictory minimum order", "evidence_url": "https://packboxes.co.uk/custom-vape-boxes/",
         "evidence_fact": "This page says no minimum; https://other-site.example/boxes/ says 50 boxes",
         "business_impact": "x", "why_it_matters": "x", "fix": "Pick one minimum order.",
         "priority": "high"},
    ], "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, _claims_data())
    assert dropped == 3 and cleaned["findings"] == []


def test_generate_review_keeps_grounded_claim_findings(monkeypatch):
    data = _claims_data()
    _setup_generate(monkeypatch, data)
    out = ai_review.generate_review(_Session(SimpleNamespace(status="done")), 1,
                                    post=_model_reply(CLAIMS_REVIEW))
    assert out["status"] == ai_review.AI_REVIEW_STATUS_READY
    assert len(out["findings"]) == 3 and out["dropped_unverified"] == 0

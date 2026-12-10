"""LLM audit review tests for B-N37 (E-E-A-T gaps), B-N47 (unsubstantiated stats block)
and B-N49 (off-market content). The model is always faked: no key and no network are
needed, and no database is needed, the crawl data is built from plain objects.

Evidence shapes follow the audits of 2026-12-03: rightonappliance RO-08 (no owner name,
business hours, license or insurance info anywhere) and Shelby SD-07/SD-08 (posts
targeting Beverly Hills and Los Angeles while the business serves Palm Springs; a stats
block showing 1 project and 1 award next to an "International Award Winning Designers"
H1). A separate round-19 worker builds the deterministic rule part of B-N49; this file
covers the prompt tasks only.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review  # noqa: E402
from tests.test_ai_review import _Session, _setup_generate  # noqa: E402


# ---------- fake crawl data ----------
def _page(url, status=200, ms=500, inlinks=1, title="Page", images=None, nap=None,
          h1=None, heads=None):
    return SimpleNamespace(url=url, final_url=None, source="crawl", status=status,
                           content_type="text/html", response_ms=ms, inlinks=inlinks,
                           indexable=status == 200, index_reason=None, title=title,
                           images=images or [], nap=nap or {}, depth=0,
                           h1=h1 or [], heads=heads or [])


def _data(pages, issues, domain="shelbydesigngroup.com"):
    d = SimpleNamespace(crawl=SimpleNamespace(status="done", stats={"health": 58}),
                        id=1, pages=pages, issues=issues, causes=[], psi=[])
    d.domain = domain
    d.path = lambda url: urlsplit(url).path or "/"
    return d


def _shelby_data():
    """Shelby-shaped crawl: award-winning headline with 1-project/1-award stats,
    off-market Beverly Hills and Los Angeles posts, and no hours, owner, license
    or insurance evidence anywhere in the digest (SD-07, SD-08, RO-08 shapes)."""
    pages = [
        _page("https://shelbydesigngroup.com/", ms=900, inlinks=12,
              title="Shelby Design Group - International Award Winning Designers",
              h1=["International Award Winning Designers"],
              heads=[{"t": "1 Project Completed"}, {"t": "1 Award Won"}],
              nap={"phones": ["(760) 555-0100"], "cities": ["Palm Springs, CA"]}),
        _page("https://shelbydesigngroup.com/best-bathroom-flooring-beverly-hills/", ms=800,
              inlinks=2, title="Best Bathroom Flooring Beverly Hills",
              nap={"cities": ["Palm Springs, CA"]}),
        _page("https://shelbydesigngroup.com/kitchen-design-los-angeles/", ms=800,
              inlinks=2, title="Kitchen Design Los Angeles",
              nap={"cities": ["Palm Springs, CA"]}),
        _page("https://shelbydesigngroup.com/contact/", ms=700, inlinks=4,
              title="Contact Shelby Design Group",
              nap={"phones": ["(760) 555-0100"], "cities": ["Palm Springs, CA"]}),
        _page("https://shelbydesigngroup.com/interior-designer-palm-springs/", ms=800,
              inlinks=3, title="Interior Designer Palm Springs",
              nap={"cities": ["Palm Springs, CA"]}),
    ]
    return _data(pages, [])


def _good_data():
    """Same shape with the evidence present: hours on two pages, a named owner in
    the about title, substantial stats numbers backing the headline, and posts
    only for the service city (nothing for the model to flag)."""
    pages = [
        _page("https://rightonappliance.com/", ms=900, inlinks=12,
              title="Right On Appliance Repair Tucson - Owned by Jane Smith",
              h1=["Appliance Repair in Tucson, Trusted Since 2009"],
              heads=[{"t": "250 Projects Completed"}, {"t": "12 Design Awards"}],
              nap={"phones": ["(520) 555-0100"], "cities": ["Tucson, AZ"],
                   "hours": ["Mon-Fri 9:00am-5:00pm"]}),
        _page("https://rightonappliance.com/contact/", ms=700, inlinks=4,
              title="Contact Right On Appliance Repair Tucson",
              nap={"phones": ["(520) 555-0100"], "cities": ["Tucson, AZ"],
                   "hours": ["Mon-Fri 9:00am-5:00pm", "Sat 10:00am-2:00pm"]}),
        _page("https://rightonappliance.com/appliance-repair-tucson/", ms=800, inlinks=3,
              title="Appliance Repair Tucson",
              nap={"cities": ["Tucson, AZ"]}),
    ]
    return _data(pages, [], domain="rightonappliance.com")


SHELBY_REVIEW = {
    "summary": "The site claims to be award-winning but shows almost nothing to back it up, and a third of its posts target cities it does not serve.",
    "findings": [
        {"title": "E-E-A-T gaps: no owner, hours, license or insurance shown",
         "evidence_url": "https://shelbydesigngroup.com/",
         "evidence_fact": "hours_claims is empty; no owner name, license or insurance appears anywhere in the digest",
         "business_impact": "Buyers cannot tell who runs the business or whether it is licensed, so they pick a competitor they can check.",
         "why_it_matters": "A design firm asking for large deposits needs visible trust signals.",
         "fix": "Add an owner profile, business hours, and license and insurance numbers to the about and contact pages.",
         "priority": "high"},
        {"title": "Unsubstantiated stats block: 1 project, 1 award next to award-winning headline",
         "evidence_url": "https://shelbydesigngroup.com/",
         "evidence_fact": "Headline 'International Award Winning Designers' with numbers '1 Project Completed' and '1 Award Won'; no award is named",
         "business_impact": "A buyer who notices the 1-project count will not believe the award claim.",
         "why_it_matters": "Tiny numbers next to a big claim make the claim look invented.",
         "fix": "Replace the stats block with real numbers or remove it, and name each award in a section.",
         "priority": "high"},
        {"title": "Off-market posts target Beverly Hills and Los Angeles",
         "evidence_url": "https://shelbydesigngroup.com/best-bathroom-flooring-beverly-hills/",
         "evidence_fact": "Title targets Beverly Hills; nap_sample.cities lists only Palm Springs, CA",
         "business_impact": "Posts aimed at cities the firm does not serve bring enquiries it cannot take.",
         "why_it_matters": "Off-market content wastes crawl budget and ranking effort on the wrong audience.",
         "fix": "Check whether the firm serves Beverly Hills; if not, noindex or remove the post.",
         "priority": "medium"},
    ],
    "roadmap": [{"action": "Fix the stats block and name the awards", "why_first": "It sits on the homepage"},
                {"action": "Add owner, hours, license and insurance to the site", "why_first": "Trust signals decide enquiries"}],
}


def _model_reply(review):
    def post(url, body):
        return {"choices": [{"message": {"content": json.dumps(review)}}]}
    return post


# ---------- packing ----------
def test_pack_includes_stats_claims_and_service_cities():
    packed = ai_review.pack_review_data(_shelby_data())
    assert packed["stats_claims"] == [
        {"url": "https://shelbydesigngroup.com/",
         "headline": "International Award Winning Designers",
         "numbers": ["1 Project Completed", "1 Award Won"]},
    ]
    assert packed["nap_sample"]["cities"] == ["Palm Springs, CA"]
    assert packed["hours_claims"] == []  # RO-08: no business hours anywhere
    assert len(ai_review.packed_json(_shelby_data())) <= ai_review.PACK_BUDGET


def test_pack_stats_claims_headline_without_numbers_still_visible():
    pages = [_page("https://shelbydesigngroup.com/", title="Shelby Design Group",
                   h1=["International Award Winning Designers"])]
    packed = ai_review.pack_review_data(_data(pages, []))
    assert packed["stats_claims"] == [
        {"url": "https://shelbydesigngroup.com/",
         "headline": "International Award Winning Designers", "numbers": []},
    ]


def test_pack_stats_claims_empty_when_no_headline_or_numbers():
    pages = [_page("https://shelbydesigngroup.com/about/", title="About Us")]
    packed = ai_review.pack_review_data(_data(pages, []))
    assert packed["stats_claims"] == []


def test_pack_stats_claims_capped_at_3_pages_and_4_numbers():
    pages = [_page(f"https://shelbydesigngroup.com/p{n}/", title=f"Page {n}",
                   h1=[f"{n} Projects Done"],
                   heads=[{"t": f"{k} Awards Won"} for k in range(6)])
             for n in range(6)]
    packed = ai_review.pack_review_data(_data(pages, []))
    assert len(packed["stats_claims"]) == 3
    assert all(len(s["numbers"]) == 4 for s in packed["stats_claims"])
    assert packed["stats_claims"][0]["headline"] == "0 Projects Done"


def test_pack_service_cities_capped_and_most_common_first():
    pages = [_page(f"https://shelbydesigngroup.com/p{n}/", title=f"Page {n}",
                   nap={"cities": ["Palm Springs, CA", "Indio, CA"] if n % 2 else ["Indio, CA"]})
             for n in range(4)]
    packed = ai_review.pack_review_data(_data(pages, []))
    assert packed["nap_sample"]["cities"] == ["Indio, CA", "Palm Springs, CA"]


# ---------- prompt ----------
def test_prompt_asks_for_eeat_stats_and_offmarket():
    packed = ai_review.packed_json(_shelby_data())
    seen = {}

    def post(url, body):
        seen["body"] = body
        return {"choices": [{"message": {"content": json.dumps(SHELBY_REVIEW)}}]}

    ai_review.call_review_model(packed, "shelbydesigngroup.com", 1, post=post)
    system = seen["body"]["messages"][0]["content"]
    # The three new tasks, with prompt-only wording (not words from the digest).
    assert "E-E-A-T gaps" in system and "license or insurance" in system
    assert "no owner name" in system and "hours_claims" in system
    assert "Unsubstantiated stats block" in system
    assert "1 project completed, 1 award" in system and "award-winning" in system
    assert "do not invent a stats block" in system or "inventing a stats block" in system
    assert "Off-market content" in system and "service-area cities" in system
    assert "Beverly Hills" in system and "Palm Springs" in system
    assert "Do not flag the site's own service cities" in system
    # And the digest actually sent carries the evidence for them.
    assert '"stats_claims"' in system and '"cities"' in system
    assert "International Award Winning Designers" in system
    assert "Best Bathroom Flooring Beverly Hills" in system


# ---------- grounding ----------
def test_review_keeps_eeat_stats_offmarket_findings_when_grounded():
    cleaned, dropped = ai_review.validate_review(SHELBY_REVIEW, _shelby_data())
    assert dropped == 0
    assert [f["title"] for f in cleaned["findings"]] == [
        "E-E-A-T gaps: no owner, hours, license or insurance shown",
        "Unsubstantiated stats block: 1 project, 1 award next to award-winning headline",
        "Off-market posts target Beverly Hills and Los Angeles",
    ]


def test_review_drops_eeat_stats_offmarket_findings_when_ungrounded():
    raw = {"summary": "s", "findings": [
        {"title": "E-E-A-T gaps on another site", "evidence_url": "https://other-site.example/",
         "evidence_fact": "No owner or license info in the digest", "business_impact": "x",
         "why_it_matters": "x", "fix": "Add an owner profile.", "priority": "high"},
        {"title": "Stats block with no evidence", "evidence_url": "https://shelbydesigngroup.com/",
         "evidence_fact": "See https://not-a-real-site.example/awards for the award list",
         "business_impact": "x", "why_it_matters": "x", "fix": "Name the awards.",
         "priority": "high"},
        {"title": "Off-market post", "evidence_url": "https://shelbydesigngroup.com/kitchen-design-los-angeles/",
         "evidence_fact": "Targets Los Angeles, outside the service area", "business_impact": "x",
         "why_it_matters": "x",
         "fix": "See https://not-a-real-site.example/guide for how to noindex it.",
         "priority": "medium"},
    ], "roadmap": []}
    cleaned, dropped = ai_review.validate_review(raw, _shelby_data())
    assert dropped == 3 and cleaned["findings"] == []


# ---------- evidence present does not flag ----------
def test_evidence_present_digest_carries_hours_stats_and_service_city():
    packed = ai_review.pack_review_data(_good_data())
    assert [h["hours"] for h in packed["hours_claims"]] == [
        "Mon-Fri 9:00am-5:00pm", "Sat 10:00am-2:00pm",
    ]
    assert packed["stats_claims"][0]["numbers"] == [
        "Appliance Repair in Tucson, Trusted Since 2009",
        "250 Projects Completed", "12 Design Awards",
    ]
    assert packed["nap_sample"]["cities"] == ["Tucson, AZ"]
    assert "Jane Smith" in packed["page_titles"][0]["title"]


def test_generate_review_with_evidence_present_flags_nothing_new(monkeypatch):
    data = _good_data()
    _setup_generate(monkeypatch, data)
    clean = {"summary": "The site is in good shape, with hours, contact details and stats that back its claims.",
             "findings": [], "roadmap": []}
    out = ai_review.generate_review(_Session(SimpleNamespace(status="done")), 1,
                                    post=_model_reply(clean))
    assert out["status"] == ai_review.AI_REVIEW_STATUS_READY
    assert out["findings"] == [] and out["dropped_unverified"] == 0


def test_generate_review_keeps_grounded_eeat_stats_offmarket_findings(monkeypatch):
    data = _shelby_data()
    _setup_generate(monkeypatch, data)
    out = ai_review.generate_review(_Session(SimpleNamespace(status="done")), 1,
                                    post=_model_reply(SHELBY_REVIEW))
    assert out["status"] == ai_review.AI_REVIEW_STATUS_READY
    assert len(out["findings"]) == 3 and out["dropped_unverified"] == 0
    assert out["findings"][1]["evidence_url"] == "https://shelbydesigngroup.com/"

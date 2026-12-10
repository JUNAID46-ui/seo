"""Root-cause mappings added in round 42 (issue-key linkage audit).

Two written keys had no root-cause mapping while a genuine cause
applied, so they landed in the PDF "unexplained" list:

  * duplicate-exact -> exact-duplicates (new cause). Its weaker
    sibling duplicate-near already groups under near-dup-swap, but
    the mechanism is different — exact duplicates are usually the
    same page under several URLs with no canonical to pick one —
    so it is its own cause, not an extra key on near-dup-swap.
  * redirect-loops -> redirect-loop (new cause). A loop has no final
    URL, so it must NOT be folded into redirects(): the "moved
    pages" cause would tell the user to update links to a destination
    that does not exist. Loop start pages are filtered out of the
    redirect groups for the same reason.

Plus the two stale key lists the audit found:

  * api/ai_review.py CONTACT_KEYS gains phone-area-code-city and
    FOOTER_KEYS gains hidden-headings, so the digest highlight sets
    match the contact_integrity / template_chrome cause key sets.
  * api/chat.py _answer_phone answers all three phone keys, not just
    phone-invalid: a site whose only phone finding was an area-code
    mismatch used to be told "No invalid phone numbers".

Mocks / synthetic data only, never live crawls. Run: pytest -q
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_review, chat  # noqa: E402
from scoring.root_cause import Engine  # noqa: E402
from tests.test_ai_review import _data, _issue, _page  # noqa: E402

HOME = "https://e.com/"
A1 = "https://e.com/a/"
A2 = "https://e.com/a?x=1"
B1 = "https://e.com/b/"
B2 = "https://e.com/b"


def _engine(issues, pages=None, links=None, html=None):
    ctx = SimpleNamespace(html=html or [], links=links or [], by_url={p["url"]: p for p in (pages or [])},
                          pages=pages or [], templates=[], indexable=[],
                          sitemap=set(), site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def _exact_issue():
    return {"key": "duplicate-exact", "impact": 4, "pages": [A1, A2, B1, B2],
            "title": "4 indexable pages have identical content",
            "evidence": {"groups": [[A1, A2], [B1, B2]]}}


def test_exact_duplicates_groups_under_exact_duplicates():
    e = _engine([_exact_issue()])
    e.exact_duplicates()
    assert [c["key"] for c in e.causes] == ["exact-duplicates"]
    assert set(e.causes[0]["issue_keys"]) == {"duplicate-exact"}
    assert e.causes[0]["pages_affected"] == 4
    assert len(e.causes[0]["evidence"]) == 2
    assert "301 redirect" in " ".join(e.causes[0]["fix_steps"])
    assert "canonical" in " ".join(e.causes[0]["fix_steps"]).lower()


def test_exact_duplicates_fires_in_full_run_and_not_as_near_dup():
    e = _engine([_exact_issue()])
    e.run()
    assert [c["key"] for c in e.causes] == ["exact-duplicates"]


def test_exact_and_near_duplicates_get_separate_causes():
    near = {"key": "duplicate-near", "impact": 3, "pages": [A1, B1],
            "title": "1 pair of near duplicate pages",
            "evidence": {"pairs": [f"{A1}  ~  {B1} (96% similar)"]}}
    e = _engine([_exact_issue(), near],
                pages=[{"url": A1, "template_id": None, "title": "A page", "depth": 1, "status": 200,
                        "final_url": None, "images": [], "meta_robots": "", "x_robots": "",
                        "response_ms": None, "source": "crawl"},
                       {"url": B1, "template_id": None, "title": "B page", "depth": 1, "status": 200,
                        "final_url": None, "images": [], "meta_robots": "", "x_robots": "",
                        "response_ms": None, "source": "crawl"}],
                html=[{"url": A1, "template_id": None, "title": "A page", "depth": 1, "status": 200,
                       "images": [], "meta_robots": "", "x_robots": "", "response_ms": None},
                      {"url": B1, "template_id": None, "title": "B page", "depth": 1, "status": 200,
                       "images": [], "meta_robots": "", "x_robots": "", "response_ms": None}])
    e.run()
    assert {c["key"] for c in e.causes} == {"exact-duplicates", "near-dup-swap"}


def test_exact_duplicates_fires_without_groups_evidence():
    issue = {"key": "duplicate-exact", "impact": 4, "pages": [A1, A2],
             "title": "2 indexable pages have identical content", "evidence": {}}
    e = _engine([issue])
    e.exact_duplicates()
    assert [c["key"] for c in e.causes] == ["exact-duplicates"]
    assert e.causes[0]["pages_affected"] == 2


def test_exact_duplicates_stays_quiet_without_the_key():
    e = _engine([{"key": "duplicate-near", "impact": 3, "pages": [A1], "evidence": {"pairs": []}}])
    e.exact_duplicates()
    assert e.causes == []


# ---------- redirect loops ----------

LOOP_A = "https://e.com/loop-a/"
LOOP_B = "https://e.com/loop-b/"
MOVED = "https://e.com/old/"
MOVED_TO = "https://e.com/new/"


def _loop_issue():
    return {"key": "redirect-loops", "impact": 5, "pages": [LOOP_A],
            "title": "1 redirect loop",
            "evidence": {LOOP_A: f"{LOOP_A} -> {LOOP_B} -> {LOOP_A}"}}


def _redirect_pages():
    base = {"template_id": None, "images": [], "meta_robots": "", "x_robots": "",
            "response_ms": None, "depth": 1, "source": "crawl"}
    return [{**base, "url": HOME, "status": 200, "final_url": None},
            {**base, "url": LOOP_A, "status": 301, "final_url": LOOP_B},
            {**base, "url": LOOP_B, "status": 301, "final_url": LOOP_A},
            {**base, "url": MOVED, "status": 301, "final_url": MOVED_TO},
            {**base, "url": MOVED_TO, "status": 200, "final_url": None}]


def _redirect_links():
    return [{"from_url": HOME, "to_url": LOOP_A, "anchor": "Loop", "internal": True, "zone": "main", "nofollow": False},
            {"from_url": HOME, "to_url": MOVED, "anchor": "Old", "internal": True, "zone": "main", "nofollow": False}]


def test_redirect_loop_groups_under_redirect_loop():
    e = _engine([_loop_issue()])
    e.redirect_loops()
    assert [c["key"] for c in e.causes] == ["redirect-loop"]
    assert set(e.causes[0]["issue_keys"]) == {"redirect-loops"}
    assert LOOP_B in e.causes[0]["evidence"][0]["Loop"]
    assert "curl -I" in " ".join(e.causes[0]["fix_steps"])


def test_redirect_loop_stays_quiet_without_the_key():
    e = _engine([{"key": "redirect-chains", "impact": 3, "pages": [MOVED], "evidence": {}}])
    e.redirect_loops()
    assert e.causes == []


def test_loop_pages_are_not_also_moved_pages():
    # Before this fix the loop start page was classed "moved" and the
    # redirect-content cause told the user to update links to a final
    # URL that does not exist. Now the loop gets only its own cause
    # and the genuinely moved page still gets redirect-content.
    issues = [_loop_issue(),
              {"key": "links-to-redirects", "impact": 2, "pages": [LOOP_A, MOVED],
               "title": "2 internal links point to redirecting URLs", "evidence": {}}]
    e = _engine(issues, pages=_redirect_pages(), links=_redirect_links(),
                html=[p for p in _redirect_pages() if p["status"] == 200])
    e.run()
    by_key = {c["key"]: c for c in e.causes}
    assert set(by_key) == {"redirect-loop", "redirect-content"}
    assert LOOP_A not in str(by_key["redirect-content"]["evidence"])
    assert MOVED in str(by_key["redirect-content"]["evidence"])


# ---------- chat phone intent: all three phone keys ----------

def _phone_data(issues):
    d = SimpleNamespace(issues=issues)
    d.path = lambda url: urlsplit(url).path or "/"
    return d


def _phone_issue(key, title):
    return SimpleNamespace(key=key, title=title, category="Quick win", pages=["https://example.com/contact/"],
                           confidence="Confirmed", detail="Detail.", fix="Fix it.", evidence={})


def test_chat_phone_answers_area_code_mismatch():
    d = _phone_data([_phone_issue("phone-area-code-city", "Phone area code 020 does not match the business city Leeds")])
    ans, _ = chat._answer_phone(d)
    assert "area code 020" in ans
    assert "No invalid phone numbers" not in ans


def test_chat_phone_answers_multi_number_routing():
    d = _phone_data([_phone_issue("multi-number-routing", "3 distinct phone numbers on the site, but the header CTA only ever reaches one")])
    ans, _ = chat._answer_phone(d)
    assert "3 distinct phone numbers" in ans
    assert "No invalid phone numbers" not in ans


def test_chat_phone_still_reports_no_numbers_when_none_present():
    ans, pages = chat._answer_phone(_phone_data([]))
    assert ans == "No invalid phone numbers were found in this crawl."
    assert pages == []


def test_chat_phone_keeps_invalid_number_first_with_evidence_rows():
    d = _phone_data([
        _phone_issue("phone-invalid", "1 phone number on the site is not a valid UK number"),
        _phone_issue("phone-area-code-city", "Phone area code 020 does not match the business city Leeds"),
    ])
    d.issues[0].evidence = {"phones": [{"Number": "020 7946 095", "Problem": "too short", "Pages": 1, "In a tel: link": "yes"}]}
    ans, _ = chat._answer_phone(d)
    assert ans.index("020 7946 095") < ans.index("area code 020")
    assert "Invalid numbers:" in ans


# ---------- AI review digest: contact + footer highlight sets ----------

def test_digest_contact_includes_area_code_mismatch():
    issues = [_issue("phone-area-code-city", "Phone area code 020 does not match the business city Leeds",
                     ["https://packboxes.co.uk/contact/"], fix="Verify the number against the Google Business Profile.")]
    d = _data([_page("https://packboxes.co.uk/")], issues)
    packed = ai_review.pack_review_data(d)
    assert [i["key"] for i in packed["contact"]] == ["phone-area-code-city"]


def test_digest_footers_include_hidden_headings():
    issues = [_issue("hidden-headings", "2 headings are hidden on 1 page",
                     ["https://packboxes.co.uk/"], fix="Delete the unused popup block from the template.")]
    d = _data([_page("https://packboxes.co.uk/")], issues)
    packed = ai_review.pack_review_data(d)
    assert [i["key"] for i in packed["footers"]] == ["hidden-headings"]

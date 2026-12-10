"""Tests for the copy-paste contamination check (B-N33) and the
parse-time extractor behind it.

Evidence: rightonappliance.com (RO-03) — the Microwave page's About
section mentions refrigerator issues, and the Washing Machine intro
says "Maching Machine Repair". The check finds a sentence shared
across pages that names a different service than the page's own.

Run: SKIP_DB_TESTS=1 pytest tests/test_copy_paste_contamination.py -q
Synthetic HTML only, run through the real crawler extraction
(parse_page) so the content-block flags the check reads are the ones
a real crawl would record. Never a live crawl.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.content_integrity import _copy_paste_contamination_check, run  # noqa: E402
from checks.context import Ctx  # noqa: E402
from checks.site_quality import run as site_quality_run  # noqa: E402
from crawler.extract import SHARED_BLOCK_KIND  # noqa: E402
from crawler.parse import parse_page  # noqa: E402

DOMAIN = "rightonappliance.com"
FRIDGE_URL = f"https://{DOMAIN}/refrigerator-repair/"
FRIDGE2_URL = f"https://{DOMAIN}/fridge-repair/"
MICROWAVE_URL = f"https://{DOMAIN}/microwave-repair/"
DRYER_URL = f"https://{DOMAIN}/dryer-repair/"
WASHER_URL = f"https://{DOMAIN}/washing-machine-repair/"
ABOUT_URL = f"https://{DOMAIN}/about/"

# The contaminated block (RO-03): fridge copy, 21 words.
FRIDGE_BLOCK = ("If your refrigerator is not cooling properly, check the door "
                "seal and the condenser coils at the back of the unit.")
# Same block, fridge spelled the short way (B-N32 alias: fridge =
# refrigerator), 21 words.
FRIDGE_BLOCK_SHORT = ("If your fridge is not cooling properly, check the door "
                      "seal and the condenser coils at the back of the unit.")
# Washing-machine copy, 20 words.
WASHER_BLOCK = ("If your washing machine is leaking water onto the floor, turn "
                "off the supply valves behind the unit immediately.")
# Generic shared copy naming no service, 16 words.
GENERIC_BLOCK = ("Our technicians arrive on time, wear shoe covers, and tidy "
                 "up before they leave your home.")
# Cross-sell list naming three services, 17 words.
CROSS_SELL_BLOCK = ("We repair refrigerators, microwaves and dryers across "
                    "Tucson, with same-day appointments for every appliance.")
# Each page's own unique sentence, so only the block under test is shared.
MICROWAVE_OWN = ("Our microwave repair service covers all major brands, with "
                 "same-day appointments across Tucson.")
FRIDGE_OWN = ("Our refrigerator repair service covers all major brands, with "
              "same-day appointments across Tucson.")
DRYER_OWN = ("Our dryer repair service covers all major brands, with "
             "same-day appointments across Tucson.")
WASHER_OWN = ("Our washing machine repair service covers all major brands, "
              "with same-day appointments across Tucson.")


def _html(h1, *paras):
    body = "<main><h1>%s</h1>%s</main>" % (
        h1, "".join(f"<p>{p}</p>" for p in paras))
    return (f"<html><head><title>{h1}</title></head><body>{body}"
            "<footer>&copy; 2026 Right On Appliance.</footer></body></html>")


def _page(url, html):
    p = parse_page(html, url)
    p.update({"url": url, "depth": 1, "status": 200, "content_type": "text/html",
              "indexable": True, "headers": {}})
    return p


def _ctx(pages, start_url=None):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(domain=DOMAIN,
                                    start_url=start_url or f"https://{DOMAIN}/",
                                    cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages,
               indexable=pages, sitemap=set(), sitemap_files={}, templates=[],
               links=[])


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c):
    return next(i for i in c.issues if i["key"] == "copy-paste-contamination")


def _check(pages, **kw):
    c = _ctx(pages, **kw)
    _copy_paste_contamination_check(c)
    return c


def _block_flags(page):
    return [f for f in (page.get("flags") or [])
            if f.get("kind") == SHARED_BLOCK_KIND]


def _ro03_pages():
    return [_page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     FRIDGE_BLOCK, FRIDGE_OWN)),
            _page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                       FRIDGE_BLOCK, MICROWAVE_OWN)),
            _page(DRYER_URL, _html("Dryer Repair in Tucson", DRYER_OWN))]


# ---------- B-N33: the RO-03 evidence case ----------
def test_ro03_fridge_text_on_microwave_page_flagged():
    pages = _ro03_pages()
    # The extractor records the shared sentence on both pages, once each.
    assert len(_block_flags(pages[0])) == 2
    assert len(_block_flags(pages[1])) == 2
    assert any(FRIDGE_BLOCK[:60] in f["match"] for f in _block_flags(pages[1]))
    c = _check(pages)
    assert "copy-paste-contamination" in _keys(c)
    issue = _issue(c)
    assert issue["key"] == "copy-paste-contamination"  # stable key, never embeds a URL
    assert issue["pages"] == [MICROWAVE_URL]
    ev = issue["evidence"][MICROWAVE_URL]
    assert '"refrigerator"' in ev
    assert "If your refrigerator is not cooling properly" in ev
    assert FRIDGE_URL in ev  # the page the block belongs to


def test_same_service_shared_block_quiet():
    # The same fridge sentence on two fridge pages: the block names the
    # pages' own service, so it is shared boilerplate, not contamination.
    # fridge / refrigerator are one service (B-N32 alias).
    pages = [_page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     FRIDGE_BLOCK, FRIDGE_OWN)),
             _page(FRIDGE2_URL, _html("Fridge Repair in Tucson",
                                      FRIDGE_BLOCK, FRIDGE_OWN))]
    assert "copy-paste-contamination" not in _keys(_check(pages))


def test_block_naming_no_known_service_quiet():
    pages = [_page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                       GENERIC_BLOCK, MICROWAVE_OWN)),
             _page(DRYER_URL, _html("Dryer Repair in Tucson",
                                    GENERIC_BLOCK, DRYER_OWN))]
    assert "copy-paste-contamination" not in _keys(_check(pages))


def test_block_naming_several_services_quiet():
    # A cross-sell list names three services: it is about the business,
    # not copy about one other service.
    pages = [_page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                       CROSS_SELL_BLOCK, MICROWAVE_OWN)),
             _page(DRYER_URL, _html("Dryer Repair in Tucson",
                                    CROSS_SELL_BLOCK, DRYER_OWN)),
             _page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     CROSS_SELL_BLOCK, FRIDGE_OWN))]
    assert "copy-paste-contamination" not in _keys(_check(pages))


def test_block_on_one_page_only_quiet():
    # Fridge text on the Microwave page, but on no other page: without
    # a second page carrying it, there is no copy-paste to see.
    pages = [_page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                       FRIDGE_BLOCK, MICROWAVE_OWN)),
             _page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     FRIDGE_OWN)),
             _page(DRYER_URL, _html("Dryer Repair in Tucson", DRYER_OWN))]
    assert "copy-paste-contamination" not in _keys(_check(pages))


def test_fridge_alias_counts_as_refrigerator():
    pages = [_page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     FRIDGE_BLOCK_SHORT, FRIDGE_OWN)),
             _page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                        FRIDGE_BLOCK_SHORT, MICROWAVE_OWN))]
    c = _check(pages)
    assert "copy-paste-contamination" in _keys(c)
    assert _issue(c)["pages"] == [MICROWAVE_URL]
    assert '"refrigerator"' in _issue(c)["evidence"][MICROWAVE_URL]


def test_two_word_service_washing_machine():
    pages = [_page(WASHER_URL, _html("Washing Machine Repair in Tucson",
                                     WASHER_BLOCK, WASHER_OWN)),
             _page(DRYER_URL, _html("Dryer Repair in Tucson",
                                    WASHER_BLOCK, DRYER_OWN))]
    c = _check(pages)
    assert "copy-paste-contamination" in _keys(c)
    assert _issue(c)["pages"] == [DRYER_URL]
    ev = _issue(c)["evidence"][DRYER_URL]
    assert '"washingmachine"' in ev
    assert WASHER_URL in ev


def test_case_and_punctuation_normalisation():
    # The block on the fridge page differs in case and terminal
    # punctuation: normalisation still sees one shared block.
    fridge_html = _html("Refrigerator Repair in Tucson",
                        FRIDGE_BLOCK[:-1] + "!", FRIDGE_OWN)
    micro_html = _html("Microwave Repair in Tucson",
                       "if your refrigerator is not cooling properly, check "
                       "the door seal and the condenser coils at the back "
                       "of the unit.", MICROWAVE_OWN)
    c = _check([_page(FRIDGE_URL, fridge_html),
                _page(MICROWAVE_URL, micro_html)])
    assert "copy-paste-contamination" in _keys(c)
    assert _issue(c)["pages"] == [MICROWAVE_URL]


def test_page_with_no_slug_service_never_flagged():
    # /about/ shares the fridge block with the fridge page, but its slug
    # names no service, so there is nothing to judge it against.
    pages = [_page(FRIDGE_URL, _html("Refrigerator Repair in Tucson",
                                     FRIDGE_BLOCK, FRIDGE_OWN)),
             _page(ABOUT_URL, _html("About Right On Appliance",
                                    FRIDGE_BLOCK, GENERIC_BLOCK))]
    assert "copy-paste-contamination" not in _keys(_check(pages))


def test_old_crawl_without_content_block_flags_quiet():
    # Pages from a crawl before this extractor existed carry no
    # "Content block" flags (or no flags at all): the check stays quiet
    # instead of crashing.
    pages = [{"url": MICROWAVE_URL}, {"url": FRIDGE_URL}]
    c = _ctx(pages)
    _copy_paste_contamination_check(c)
    assert "copy-paste-contamination" not in _keys(c)


def test_run_wires_copy_paste_contamination():
    c = _ctx(_ro03_pages())
    run(c)
    assert "copy-paste-contamination" in _keys(c)
    assert _issue(c)["pages"] == [MICROWAVE_URL]


def test_content_block_is_not_a_content_leak():
    # The flags carry a new kind; site_quality's content-leak check must
    # not claim an ordinary content sentence is leaked code.
    # start_url="" keeps the probe step hermetic (no live requests).
    c = _ctx(_ro03_pages(), start_url="")
    site_quality_run(c)
    assert "content-leak" not in _keys(c)


# ---------- extractor guards ----------
def test_content_block_flags_capped_at_twenty():
    # 25 distinct repeatable sentences: only the first 20 are recorded.
    paras = [f"Our technician visit number {i} covers every appliance check "
             f"in the home today." for i in range(25)]
    p = _page(MICROWAVE_URL, _html("Microwave Repair in Tucson", *paras))
    assert len(_block_flags(p)) == 20
    assert _block_flags(p)[0]["match"].startswith("Our technician visit number 0")
    # Each sentence occurs once, so no within-page repeat flag exists.
    assert [f for f in (p.get("flags") or [])
            if f.get("kind") == "Repeated content block"] == []


def test_sentence_only_in_footer_is_not_a_content_block():
    # Chrome is decomposed before extraction, so a sentence that only
    # appears in the footer is never recorded as a block.
    html = (f"<html><head><title>Microwave Repair</title></head><body>"
            "<main><h1>Microwave Repair in Tucson</h1>"
            f"<p>{MICROWAVE_OWN}</p></main>"
            f"<footer><p>{FRIDGE_BLOCK}</p></footer></body></html>")
    p = _page(MICROWAVE_URL, html)
    # Only the main-zone sentence is recorded; the footer sentence is not.
    flags = _block_flags(p)
    assert len(flags) == 1
    assert flags[0]["match"].startswith("Our microwave repair service")


def test_short_sentence_is_not_a_content_block():
    # Under the 8-word / 40-character minimum: no flag, whatever it says.
    p = _page(MICROWAVE_URL, _html("Microwave Repair in Tucson",
                                   "We also repair refrigerators.",
                                   MICROWAVE_OWN))
    # Only the page's own sentence is recorded; the 4-word line is not.
    flags = _block_flags(p)
    assert len(flags) == 1
    assert flags[0]["match"].startswith("Our microwave repair service")


def test_spider_page_row_excludes_content_block_flags():
    # The spider "Leaked code" column must not list content sentences:
    # every page carries them, so including them would mark every page
    # as leaking. A real leak flag still passes through.
    from api.spider import page_row  # noqa: E402
    p = SimpleNamespace(
        url=MICROWAVE_URL, status=200, content_type="text/html",
        source="crawl", indexable=True, index_reason="", depth=1,
        inlinks=5, outlinks=3, found_from="", final_url=None,
        response_ms=120, bytes=1234, title="Microwave Repair",
        meta_description="", h1=["Microwave Repair in Tucson"],
        heads=[], rendered={}, canonical=None, meta_robots="",
        x_robots=None, headers={}, hreflang=[], lang="en",
        schema_types=[], images=[], og={}, nap={}, res={},
        content_hash="abc123", word_count=167,
        flags=[{"kind": SHARED_BLOCK_KIND, "match": FRIDGE_BLOCK},
               {"kind": "Template variable", "match": "{{ name }}"}])
    row = page_row(p, None)
    assert row["flags"] == ["{{ name }}"]

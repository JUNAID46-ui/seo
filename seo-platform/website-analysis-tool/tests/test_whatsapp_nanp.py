"""Tests for the P2-31 whatsapp-mismatch fix: compare on the NSN-only
basis the B-N44 routing check uses, so a NANP number that is also
UK-shaped (212-555-0132) does not false-flag when its +1 form is
compared against its bare form.

Run: SKIP_DB_TESTS=1 pytest tests/test_whatsapp_nanp.py -q
Synthetic HTML only, no live calls or crawls.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import contact  # noqa: E402
from checks.context import Ctx  # noqa: E402


def _page(url, nap=None):
    return {"url": url, "nap": nap or {}, "images": [], "depth": 1, "status": 200,
            "content_type": "text/html", "indexable": True}


def _ctx(pages, links=None, domain="example.com"):
    return Ctx(crawl=SimpleNamespace(stats={}), site=SimpleNamespace(domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=links or [])


def _keys(c):
    return {i["key"] for i in c.issues}


def _wa_link(number, domain="example.com"):
    return {"to_url": f"https://wa.me/{number}", "from_url": f"https://{domain}/",
            "anchor": "Chat", "internal": False, "nofollow": False, "zone": "footer"}


# ---------- P2-31: NANP number in two forms ----------
def test_nanp_main_phone_and_plus_one_whatsapp_stay_quiet():
    # 212-555-0132 is also UK-shaped, so _phone_key calls the bare
    # form UK and the +1 form US. The two forms are one number.
    pages = [_page("https://example.com/", {"phones": ["212-555-0132"], "tel_links": ["2125550132"], "states": ["NY"]})]
    c = _ctx(pages, [_wa_link("12125550132")])
    contact.run(c)
    assert "whatsapp-mismatch" not in _keys(c)


def test_nanp_main_phone_and_bare_whatsapp_stay_quiet():
    pages = [_page("https://example.com/", {"phones": ["(212) 555-0132"], "tel_links": ["12125550132"], "states": ["NY"]})]
    c = _ctx(pages, [_wa_link("2125550132")])
    contact.run(c)
    assert "whatsapp-mismatch" not in _keys(c)


def test_nanp_different_whatsapp_number_still_flags():
    pages = [_page("https://example.com/", {"phones": ["212-555-0132"], "tel_links": ["2125550132"], "states": ["NY"]})]
    c = _ctx(pages, [_wa_link("12125550199")])
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)


# ---------- UK behaviour unchanged ----------
def test_uk_match_stays_quiet():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"], "phones_uk": ["020 7946 0958"]})]
    c = _ctx(pages, [_wa_link("442079460958", "packboxes.co.uk")], domain="packboxes.co.uk")
    contact.run(c)
    assert "whatsapp-mismatch" not in _keys(c)


def test_uk_mismatch_still_flags():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"], "phones_uk": ["020 7946 0958"]})]
    c = _ctx(pages, [_wa_link("447700900999", "packboxes.co.uk")], domain="packboxes.co.uk")
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)


def test_uk_invalid_whatsapp_still_flags_as_invalid():
    pages = [_page("https://packboxes.co.uk/", {"phones": ["(207) 946-0958"], "tel_links": ["2079460958"], "phones_uk": ["020 7946 0958"]})]
    c = _ctx(pages, [_wa_link("44123", "packboxes.co.uk")], domain="packboxes.co.uk")
    contact.run(c)
    assert "whatsapp-mismatch" in _keys(c)
    assert "not a valid UK number" in c.issues[0]["evidence"]["numbers"][0]["Problem"]

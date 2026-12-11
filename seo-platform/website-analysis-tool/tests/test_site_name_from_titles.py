"""The business name on the site side of the NAP comparison.

Before, the last title segment always won, so a homepage titled
"Northwind Plumbing | Leeds Plumbers" named the business "Leeds Plumbers"."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks.nap_consistency import _site_nap  # noqa: E402


def _ctx(pages):
    return SimpleNamespace(html=pages, pages=pages, site=SimpleNamespace(domain="e.com", start_url="https://e.com/"))


def _p(url, title, footer=""):
    return {"url": url, "title": title, "og": {}, "nap": {},
            "footers": [{"text": footer}] if footer else []}


def test_brand_in_footer_beats_homepage_tagline():
    foot = "Northwind Plumbing, 12 High Street, Leeds LS1 4AB."
    pages = [_p("https://e.com/", "Northwind Plumbing | Leeds Plumbers", foot),
             _p("https://e.com/about/", "About Us", foot),
             _p("https://e.com/contact/", "Contact", foot)]
    assert _site_nap(_ctx(pages))["name"] == "Northwind Plumbing"


def test_page_pipe_brand_titles_still_pick_the_brand():
    pages = [_p("https://e.com/", "Home | Acme Roofing"),
             _p("https://e.com/a/", "Flat roofs | Acme Roofing"),
             _p("https://e.com/b/", "Gutters | Acme Roofing")]
    assert _site_nap(_ctx(pages))["name"] == "Acme Roofing"


def test_single_title_without_footer_keeps_last_segment():
    pages = [_p("https://e.com/", "Welcome | Acme Roofing")]
    assert _site_nap(_ctx(pages))["name"] == "Acme Roofing"

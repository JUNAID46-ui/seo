"""Tests for the entity-confusion check (B-N16): one site presenting
more than one business.

Johna's audit of packboxes.co.uk found the site branding itself three
ways at once — "Pack Boxes UK", "PackBoxes" and "Pack Boxes Co." — with
addresses in Ilford and Enfield. NAP consistency checks the site
against Google; this checks the site against itself.

Run: SKIP_DB_TESTS=1 pytest tests/test_entity_confusion.py -q
Synthetic page dicts only, never a live crawl. The Google listing is
faked as skipped, so only the keyless checks can fire — the entity
check, and the branch check (B-N46) where the fixture lists two
branch addresses with no location page.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checks import nap_consistency as nap  # noqa: E402
from checks.context import Ctx  # noqa: E402

DOMAIN = "packboxes.co.uk"
HOME = f"https://{DOMAIN}/"
ABOUT = f"https://{DOMAIN}/about/"
PRIVACY = f"https://{DOMAIN}/privacy/"
CONTACT = f"https://{DOMAIN}/contact/"

ILFORD = "Unit 1, 12 Box Lane, Ilford IG1 1AA"
ENFIELD = "Unit 2, 34 Crate Road, Enfield EN1 1AA"


def _page(url, name="Pack Boxes UK", address=ILFORD, phones=None,
          emails=None, schema_names=None, title=None, og=True):
    return {"url": url, "title": title or f"Page | {name}", "template_id": None,
            "og": {"og:site_name": name} if og else {},
            "nap": {"phones": phones if phones is not None else ["020 7946 0958"], "tel_links": [], "phones_uk": [],
                    "addresses": [address] if address else [], "cities": [],
                    "hours": [], "emails": emails or [], "emails_text": [],
                    "schema": {"names": schema_names if schema_names is not None else [name]}}}


def _ctx(pages, domain=DOMAIN):
    return Ctx(crawl=SimpleNamespace(stats={}),
               site=SimpleNamespace(id=1, domain=domain, start_url=f"https://{domain}/", cms=None),
               pages=pages, by_url={p["url"]: p for p in pages}, html=pages, indexable=pages,
               sitemap=set(), sitemap_files={}, templates=[], links=[],
               nap_listing={"status": "skipped_no_key"})


def _keys(c):
    return {i["key"] for i in c.issues}


def _issue(c, key):
    return next(i for i in c.issues if i["key"] == key)


# ---------- normalisation ----------
def test_norm_keeps_co_and_uk():
    # The NAP normaliser drops "Co" and "UK"; this one must not, or
    # "Pack Boxes Co UK" vs "Pack Boxes UK" would look identical.
    assert nap._norm_entity("Pack Boxes Co UK") != nap._norm_entity("Pack Boxes UK")
    assert nap._norm_entity("Pack Boxes UK.") == nap._norm_entity("pack boxes uk")
    assert nap._norm_entity("PackBoxes") == "packboxes"


# ---------- flagged: the packboxes case ----------
def test_three_brand_variants_and_two_towns_flagged_with_all_variants():
    c = _ctx([_page(HOME, name="Pack Boxes UK", address=ILFORD,
                    emails=["info@packboxes.co.uk"]),
              _page(ABOUT, name="PackBoxes", address=ILFORD,
                    emails=["info@packboxes.co.uk"]),
              _page(PRIVACY, name="Pack Boxes Co.", address=ENFIELD,
                    emails=["info@packboxes.co.uk"],
                    schema_names=["Pack Boxes Co."])])
    nap.run(c)
    # B-N46 also fires here, correctly: the fixture lists two branch
    # addresses (Ilford and Enfield) and neither has a location page.
    assert _keys(c) == {"entity-confusion", "branch-no-location-page"}
    issue = _issue(c, "entity-confusion")
    evidence = issue["evidence"]
    assert set(evidence) == {"Brand name", "Address"}
    brands = evidence["Brand name"]
    assert "Pack Boxes UK" in brands and "PackBoxes" in brands and "Pack Boxes Co." in brands
    addresses = evidence["Address"]
    assert "IG1 1AA" in addresses and "Ilford" in addresses
    assert "EN1 1AA" in addresses and "Enfield" in addresses
    assert PRIVACY in issue["pages"]


def test_different_email_domains_flagged():
    c = _ctx([_page(HOME, emails=["info@packboxes.co.uk"]),
              _page(CONTACT, emails=["sales@pack-boxes.com"])])
    nap.run(c)
    assert _keys(c) == {"entity-confusion"}
    evidence = _issue(c, "entity-confusion")["evidence"]
    assert set(evidence) == {"Email domain"}
    assert "packboxes.co.uk" in evidence["Email domain"]
    assert "pack-boxes.com" in evidence["Email domain"]


def test_different_phone_numbers_flagged():
    c = _ctx([_page(HOME, phones=["020 7946 0958"]),
              _page(CONTACT, phones=["020 7946 0959"])])
    nap.run(c)
    assert _keys(c) == {"entity-confusion"}
    evidence = _issue(c, "entity-confusion")["evidence"]
    assert set(evidence) == {"Phone"}


# ---------- quiet ----------
def test_single_consistent_entity_quiet():
    c = _ctx([_page(HOME, emails=["info@packboxes.co.uk"]),
              _page(ABOUT, emails=["info@packboxes.co.uk"]),
              _page(CONTACT, emails=["hello@packboxes.co.uk"])])
    nap.run(c)
    assert _keys(c) == set()


def test_case_and_punctuation_only_differences_quiet():
    c = _ctx([_page(HOME, name="Pack Boxes UK"),
              _page(ABOUT, name="pack boxes uk"),
              # No og:site_name here: the title suffix is the brand.
              _page(PRIVACY, name="Pack Boxes UK", og=False,
                    title="Privacy Policy | Pack Boxes UK.")])
    nap.run(c)
    assert _keys(c) == set()


def test_short_form_name_is_the_same_business():
    c = _ctx([_page(HOME, name="Pack Boxes UK"),
              _page(ABOUT, name="Pack Boxes")])
    nap.run(c)
    assert _keys(c) == set()


def test_one_phone_in_two_formats_quiet():
    c = _ctx([_page(HOME, phones=["+44 20 7946 0958"]),
              _page(CONTACT, phones=["020 7946 0958"]),
              _page(ABOUT, phones=[], )])
    # The about page carries the number only as a tel: link.
    c.html[2]["nap"]["tel_links"] = ["2079460958"]
    nap.run(c)
    assert _keys(c) == set()


def test_same_address_written_two_ways_quiet():
    c = _ctx([_page(HOME, address="Unit 1, 12 Box Lane, Ilford IG1 1AA"),
              _page(CONTACT, address="12 Box Ln, Ilford IG1 1AA")])
    nap.run(c)
    assert _keys(c) == set()


def test_check_survives_missing_data():
    c = _ctx([{"url": HOME, "depth": 1, "status": 200,
               "content_type": "text/html", "indexable": True}])
    nap.run(c)  # must not raise
    assert _keys(c) == set()

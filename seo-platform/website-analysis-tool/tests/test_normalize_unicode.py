"""Edge case 11: Unicode / IDN domains and URLs with query strings in
normalize(). Same logical URL -> same string; distinct URLs stay distinct.

Policy (unchanged by this round, now enforced in one place): the host is
punycode, the path is percent-encoded the way httpx does it for a fetched
URL, the default port is dropped, the fragment is stripped and tracking
query params are removed. The query itself is kept, in its original order,
on both sides - sorting it would be a new policy, so order is preserved
and two orders of the same params are still two strings.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crawler.extract import _resolve_action  # noqa: E402
from crawler.parse import bare_host, normalize, parse_page  # noqa: E402
from scoring.priority import normalize_url  # noqa: E402


def test_normalize_idn_domain_is_punycode():
    assert normalize("https://münchen.de/", "https://münchen.de/") == "https://xn--mnchen-3ya.de/"
    # The punycode spelling of the same host is the same URL.
    assert normalize("https://xn--mnchen-3ya.de/", "https://münchen.de/") == "https://xn--mnchen-3ya.de/"
    # Case does not matter; www is kept (only bare_host strips it).
    assert normalize("https://MÜNCHEN.DE/", "https://münchen.de/") == "https://xn--mnchen-3ya.de/"
    assert normalize("https://www.münchen.de/", "https://münchen.de/") == "https://www.xn--mnchen-3ya.de/"
    # UTS 46 (the idna package httpx uses), not the stdlib codec: faß
    # stays faß, it does not become fass.
    assert normalize("https://faß.de/", "https://faß.de/") == "https://xn--fa-hia.de/"
    # A different IDN host is still a different URL.
    assert normalize("https://münchen.de/", "https://münchen.de/") != normalize("https://berlin.de/", "https://berlin.de/")


def test_normalize_unicode_path_is_percent_encoded():
    assert normalize("https://example.com/café", "https://example.com/") == "https://example.com/caf%C3%A9"
    assert normalize("https://example.com/caf%C3%A9", "https://example.com/") == "https://example.com/caf%C3%A9"
    assert normalize("https://example.com/a b", "https://example.com/") == "https://example.com/a%20b"
    assert normalize("https://example.com/a%20b", "https://example.com/") == "https://example.com/a%20b"
    # Bytes httpx leaves alone stay alone: an encoded slash is not a
    # separator, "+" is not a space, a bare "%" is not re-encoded.
    assert normalize("https://example.com/a%2Fb", "https://example.com/") == "https://example.com/a%2Fb"
    assert normalize("https://example.com/a%2Fb", "https://example.com/") != normalize("https://example.com/a/b", "https://example.com/")
    assert normalize("https://example.com/a+b", "https://example.com/") == "https://example.com/a+b"
    assert normalize("https://example.com/100%_sure", "https://example.com/") == "https://example.com/100%_sure"
    assert normalize("https://example.com/%41", "https://example.com/") == "https://example.com/%41"
    # Path case still matters: /PAGE and /page are different pages.
    assert normalize("https://example.com/PAGE", "https://example.com/") != normalize("https://example.com/page", "https://example.com/")


def test_normalize_query_is_kept_unsorted_tracking_stripped():
    assert normalize("https://example.com/page?a=1&b=2", "https://example.com/") == "https://example.com/page?a=1&b=2"
    assert normalize("https://example.com/page?utm_source=x&a=1", "https://example.com/") == "https://example.com/page?a=1"
    assert normalize("https://example.com/page?a=1#frag", "https://example.com/") == "https://example.com/page?a=1"
    assert normalize("https://example.com/page?", "https://example.com/") == "https://example.com/page"
    # A query value spelled %20 and one spelled + are the same value.
    assert normalize("https://example.com/page?x=%20", "https://example.com/") == "https://example.com/page?x=+"
    assert normalize("https://example.com/page?x=+", "https://example.com/") == "https://example.com/page?x=+"
    # A Unicode query value is encoded the same either way.
    assert normalize("https://example.com/page?q=café", "https://example.com/") == normalize("https://example.com/page?q=caf%C3%A9", "https://example.com/")
    # Order is preserved (tree policy): same params, other order, other string.
    assert normalize("https://example.com/page?b=2&a=1", "https://example.com/") != normalize("https://example.com/page?a=1&b=2", "https://example.com/")
    # A different query value is a different URL.
    assert normalize("https://example.com/page?a=1", "https://example.com/") != normalize("https://example.com/page?a=2", "https://example.com/")
    assert normalize("https://example.com/page?a=1", "https://example.com/") != normalize("https://example.com/page", "https://example.com/")


def test_normalize_default_port_dropped_others_kept():
    assert normalize("https://example.com:443/page", "https://example.com/") == "https://example.com/page"
    assert normalize("http://example.com:80/page", "https://example.com/") == "http://example.com/page"
    assert normalize("https://example.com:8080/page", "https://example.com/") == "https://example.com:8080/page"
    assert normalize("https://example.com:443/page", "https://example.com/") != normalize("https://example.com:8443/page", "https://example.com/")


def test_normalize_invalid_host_and_port_fall_back_gracefully():
    # Unencodable hosts and bad ports keep today's behaviour (returned
    # as-is, lowercased) instead of raising; api/main.py rejects them.
    assert normalize("https://not a url/", "https://not a url/") == "https://not a url/"
    assert normalize("https://example.com:abc/page", "https://example.com/") == "https://example.com:abc/page"
    assert normalize("https://[::1]:8080/a", "https://example.com/") == "https://[::1]:8080/a"
    assert normalize("mailto:x@y.z", "https://example.com/") is None


def test_bare_host_agrees_across_unicode_and_punycode():
    assert bare_host("münchen.de") == bare_host("xn--mnchen-3ya.de") == "xn--mnchen-3ya.de"
    assert bare_host("www.MÜNCHEN.DE") == "xn--mnchen-3ya.de"
    assert bare_host("localhost:8090") == "localhost:8090"
    assert bare_host("example.com:8080") == "example.com:8080"
    assert bare_host("[::1]:8080") == "[::1]:8080"
    assert bare_host("::1") == "::1"
    assert bare_host("") == ""


def test_parse_page_link_and_canonical_use_punycode():
    html = ('<html><head><link rel="canonical" href="https://münchen.de/café"></head>'
            '<body><a href="https://xn--mnchen-3ya.de/café">Café</a></body></html>')
    p = parse_page(html, "https://münchen.de/")
    assert p["canonical"] == "https://xn--mnchen-3ya.de/caf%C3%A9"
    assert p["links"][0]["to"] == "https://xn--mnchen-3ya.de/caf%C3%A9"


def test_resolve_action_uses_same_canonical_form():
    assert _resolve_action("https://münchen.de/submit", "https://münchen.de/") == "https://xn--mnchen-3ya.de/submit"
    assert _resolve_action("/café", "https://example.com/") == "https://example.com/caf%C3%A9"


def test_normalize_url_keeps_round4_policy():
    # scoring.priority.normalize_url only strips trailing slashes: it
    # deliberately does not canonicalise host, path case, query or
    # fragment, and both sides of a GSC match must already agree (they
    # do, because crawled URLs go through parse.normalize first).
    assert normalize_url("https://münchen.de/") == "https://münchen.de"
    assert normalize_url("https://example.com/page/?a=1") == "https://example.com/page/?a=1"
    assert normalize_url("https://example.com/page?a=1") != normalize_url("https://example.com/page")
    assert normalize_url("https://example.com/Page") != normalize_url("https://example.com/page")

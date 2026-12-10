"""Module 2: indexability and crawlability."""
import re
from urllib.parse import parse_qsl, urlsplit

from checks.context import Ctx
from scoring.verification import RECOVERED_UNPARSED


_JUNK_PAGES = {"thank-you", "thankyou", "thanks", "confirmation"}
_COMING_SOON_PAGES = {"coming-soon", "comingsoon", "under-construction",
                      "underconstruction", "maintenance", "maintenance-mode",
                      "launching-soon"}
_DUP_SUFFIX = re.compile(r"-\d+$")
_404_SEGMENT = re.compile(r"404(-\d+)?")


def _junk_kind(path: str):
    """Classify a URL path as a junk page that should be noindex.

    Returns (kind, note) or (None, None). ``note`` is the WordPress
    username for author archives. Only whole path segments match, so a
    real post about 404 errors (e.g. /404-errors-explained/) stays quiet;
    only a bare 404 page or a WordPress -2 duplicate slug counts. The
    same whole-segment rule applies to coming-soon / under-construction /
    maintenance pages (B-N48, Shelby SD-01: /coming-soon/ live and
    indexable), so a real post such as /coming-soon-features/ stays quiet.
    """
    segs = [s for s in path.strip("/").split("/") if s]
    if not segs:
        return None, None
    if segs[0].lower() == "author" and len(segs) >= 2:
        return "author archive", segs[1]
    for s in segs:
        base = _DUP_SUFFIX.sub("", s.lower())
        if base == "uncategorized":
            return "uncategorized category", None
        if _404_SEGMENT.fullmatch(s.lower()):
            return "404 page", None
        if base in _JUNK_PAGES:
            return "thank-you / confirmation page", None
        if base in _COMING_SOON_PAGES:
            return "coming-soon / under-construction page", None
    return None, None


_NON_HTML_EXTS = {
    "pdf": "PDF document",
    "jpg": "JPEG image", "jpeg": "JPEG image", "png": "PNG image",
    "gif": "GIF image", "webp": "WebP image", "svg": "SVG image",
    "mp4": "MP4 video", "webm": "WebM video",
    "zip": "ZIP archive", "css": "CSS stylesheet", "js": "JavaScript file",
    "xml": "XML file",
}


def _non_html_kind(c: Ctx, url: str):
    """Classify a sitemap URL as non-HTML, or return None.

    Positive evidence only: a known non-HTML extension on the path,
    or a crawled content-type that is not HTML. A sitemap URL never
    crawled and with no telling extension (e.g. extensionless) stays
    quiet — it may well be a normal page.
    """
    seg = c.path(url).rsplit("/", 1)[-1]
    ext = seg.rsplit(".", 1)[-1].lower() if "." in seg else ""
    if ext in _NON_HTML_EXTS:
        return f"{_NON_HTML_EXTS[ext]} (.{ext})"
    p = c.by_url.get(url)
    ct = (p.get("content_type") or "") if p else ""
    if ct and "html" not in ct.lower():
        return f"Content-Type: {ct}"
    return None


def _page_id_value(url: str):
    """The numeric ?page_id= value in a URL, or None.

    WordPress default permalinks are ?page_id=<post id>. parse_qsl keeps
    the match exact: ?page_id=66 matches (even with other parameters),
    while ?page_id=abc or a page_id buried in another value does not.
    """
    for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        if k == "page_id" and v.isdigit():
            return v
    return None


def _page_id_links(c: Ctx):
    # ?page_id= internal links (B-N24): WordPress default permalinks
    # instead of pretty permalinks, and links that redirect. Real example
    # from junkreliefsquad.com (Johna's audit, JR-05): header Free Quote,
    # footer links and Learn More buttons use ?page_id=66 etc. redirecting
    # to /contact-us/. A ?page_id= link is a duplicate of the permalink
    # and, when it redirects, costs every click an extra round trip.
    # Link URLs keep their query string (crawler normalisation only
    # strips tracking parameters), so c.links is enough — no new
    # extraction needed. External ?page_id= links are another site's
    # problem and stay quiet.
    found = {}
    for l in c.links:
        if not l["internal"]:
            continue
        if _page_id_value(l["to_url"]) is None:
            continue
        found.setdefault(l["to_url"], []).append(l["from_url"])
    if not found:
        return
    redirecting = {}
    for url in found:
        p = c.by_url.get(url)
        if p and p["status"] and 300 <= p["status"] < 400 and p.get("final_url"):
            redirecting[url] = p["final_url"]
    total = sum(len(v) for v in found.values())
    detail = (f"{len(found)} distinct WordPress ?page_id= URLs appear in {total} internal link{'s' if total != 1 else ''}. "
              "These are the default WordPress URLs, not the pretty permalinks — search engines treat "
              "the ?page_id= URL and the permalink as two URLs for the same page.")
    if redirecting:
        detail += (f" {len(redirecting)} of them redirect to their permalink, so every click costs an extra round trip "
                   "(on junkreliefsquad.com, ?page_id=66 redirects to /contact-us/).")
    c.add(key="page-id-links", module="Indexability", title=f"{len(found)} internal links use WordPress ?page_id= URLs instead of permalinks", impact=2, effort=1,
          detail=detail,
          fix="Replace every ?page_id= link with the pretty permalink (the redirect target where shown below). In WordPress, re-save permalinks (Settings > Permalinks) and fix the menu, widget and button links that still point at ?page_id= URLs.",
          pages=sorted(found),
          evidence={u: ("Linked from: " + ", ".join(sorted(set(srcs))[:3])
                         + (f"; redirects to {redirecting[u]}" if u in redirecting else ""))
                    for u, srcs in sorted(found.items())[:25]})


_TEMPLATE_SITEMAP_KINDS = {
    "template": "template sitemap", "templates": "template sitemap",
    "layout": "layout sitemap", "layouts": "layout sitemap",
    "user": "user sitemap", "users": "user sitemap",
    "author": "author sitemap", "authors": "author sitemap",
    "header": "template-part sitemap (header)",
    "footer": "template-part sitemap (footer)",
}


def _sitemap_entry_kind(url: str):
    """Classify a sitemap file URL as a template/layout/user sitemap, or None.

    Positive evidence only, from the file name: the type token must be
    the last token of the name, or sit next to the "sitemap" token
    (wp-sitemap-users-1.xml, author-sitemap.xml, pxl-template-sitemap.xml,
    jkit-header-sitemap.xml). Trailing numbers (.xml.gz suffixes and
    -1/-2 pagination) are stripped first. A generic name (sitemap.xml,
    post-sitemap.xml, main-sitemap.xml, sitemap-1.xml) has no type token
    and stays quiet, and so does an ambiguous one such as
    user-guide-sitemap.xml, where "user" describes the content (a guide
    for users), not the sitemap type. Builder prefixes alone (jkit-,
    elementor-, pxl-) without a type token also stay quiet. Tag sitemaps
    are not flagged here — they belong to the tag-archive bloat check
    (B-N4). A name such as template-parts-sitemap.xml stays quiet too:
    the type token is neither last nor next to "sitemap", so it is not
    positive evidence under this rule.
    """
    name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].lower()
    for suffix in (".xml.gz", ".xml"):
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    toks = [t for t in re.split(r"[-_.]+", name) if t]
    while toks and toks[-1].isdigit():
        toks.pop()
    for i, t in enumerate(toks):
        if t not in _TEMPLATE_SITEMAP_KINDS:
            continue
        if (i == len(toks) - 1 or (i > 0 and toks[i - 1] == "sitemap")
                or (i + 1 < len(toks) and toks[i + 1] == "sitemap")):
            return _TEMPLATE_SITEMAP_KINDS[t]
    return None


def _sitemap_template_user(c: Ctx):
    # Template / layout / user sitemaps offered to Google (B-N43):
    # the sitemap index lists builder parts and a users sitemap next
    # to the real posts/pages/categories sitemaps. Real examples from
    # Johna's audits: Belle Femme (BF-12) — builder layout parts and
    # a users sitemap; Shelby Design Group (SD-12) — 15 sub-sitemaps
    # incl. pxl-template, jkit-header and jkit-footer sitemaps.
    # The entries are the sitemap files themselves, so they come from
    # the crawl probes (sitemap_files, kind index/urlset) and from the
    # parent-sitemap column of the stored sitemap URLs — no new storage
    # and no new crawl data is needed. An empty child sitemap still
    # counts: it is offered to Google even with zero URLs in it.
    # Files that did not load (kind "missing" / "not a sitemap") are
    # not offered, so they stay quiet even with a telling name.
    candidates = set()
    for f in (c.stats.get("probes") or {}).get("sitemap_files") or []:
        if f.get("kind") in ("index", "urlset"):
            if f.get("url"):
                candidates.add(f["url"])
            if f.get("final_url"):
                candidates.add(f["final_url"])
    candidates.update(u for u in c.sitemap_files.values() if u)
    found = {}
    for url in sorted(candidates):
        kind = _sitemap_entry_kind(url)
        if kind:
            found[url] = kind
    if not found:
        return
    kinds = sorted(set(found.values()))
    detail = (f"The sitemap index offers {len(found)} {'entry' if len(found) == 1 else 'entries'} "
              f"that are not content sitemaps ({', '.join(kinds)}). Template and layout parts are "
              "builder internals, not pages to rank, and every one spends crawl budget that should "
              "go to real posts and pages.")
    if any(k in ("user sitemap", "author sitemap") for k in kinds):
        detail += (" User and author sitemaps also expose the site's author accounts "
                   "(on Belle Femme, the users sitemap sat next to the posts and pages sitemaps), "
                   "which attackers use to target logins.")
    c.add(key="sitemap-template-user", module="Indexability", title=f"{len(found)} sitemap entries are template, layout or user sitemaps, not content", impact=3, effort=1,
          detail=detail,
          fix="Exclude template, layout-part and user/author sitemaps from the sitemap (SEO plugin sitemap settings: exclude the template / template-part post types and the users / authors sitemap). Then resubmit the clean sitemap in Search Console and check the old entries return 404.",
          pages=sorted(found),
          evidence={u: kind for u, kind in sorted(found.items())[:25]})


def _sitemap_non_html(c: Ctx):
    # Non-HTML URLs in the page sitemap (B-N15): an XML sitemap for
    # pages should contain HTML pages only — PDFs, images, video and
    # other files belong in a dedicated image/video sitemap. Google
    # ignores non-HTML URLs in a page sitemap, so they waste the
    # crawl budget the sitemap is meant to spend on real pages.
    found = {}
    for url in sorted(c.sitemap):
        kind = _non_html_kind(c, url)
        if kind:
            found[url] = kind
    if not found:
        return
    kinds = sorted({v.split(" (")[0] for v in found.values()})
    c.add(key="sitemap-non-html", module="Indexability", title=f"{len(found)} non-HTML URLs in the page sitemap", impact=2, effort=1,
          detail=(f"An XML sitemap for pages should list HTML pages only, but this one lists {len(found)} "
                  f"non-HTML URLs ({', '.join(kinds)}). Google ignores non-HTML URLs in a page sitemap, "
                  "so they waste the crawl budget the sitemap is meant to spend on real pages."),
          fix="Remove non-HTML URLs from the page sitemap (SEO plugin: exclude media and file URLs from the page sitemap). If the media should be discoverable, list it in a dedicated image or video sitemap instead.",
          pages=sorted(found),
          evidence={u: kind for u, kind in sorted(found.items())[:25]})


def _junk_indexed(c: Ctx):
    # Junk pages that should never be indexed (B-N7): thank-you /
    # confirmation pages, 404 pages, uncategorised archives and author
    # archives, plus coming-soon / under-construction / maintenance pages
    # (B-N48, Shelby SD-01: /coming-soon/ live and indexable). Real
    # examples from desertwaterservices.com: /404-2/, /thank-you/,
    # /category/uncategorized/, /author/junaidseo/.
    # Only pages known to be indexable are flagged: a noindex junk page
    # is already handled and stays quiet. c.indexable covers crawled
    # pages and sitemap URLs that were fetched and found indexable.
    junk = []
    for p in c.indexable:
        kind, note = _junk_kind(c.path(p["url"]))
        if kind:
            junk.append((p, kind, note))
    if not junk:
        return
    authors = sorted({n for _, k, n in junk if k == "author archive" and n})
    detail = ("These pages have no search value — thank-you and confirmation pages, "
              "404 pages, uncategorised archives, author archives and coming-soon / "
              "under-construction pages — but they are "
              "indexable, so Google can show them in results.")
    if authors:
        detail += (" Author archives also expose the WordPress username "
                   f"({', '.join(authors)}), which attackers use to target logins.")
    c.add(key="junk-indexed", module="Indexability", title=f"{len(junk)} junk pages are indexable", impact=3, effort=1,
          detail=detail,
          fix="Noindex them (SEO plugin: noindex thank-you pages, 404 pages, uncategorised archives, author archives and coming-soon / under-construction pages) and remove them from the sitemap. Rename the WordPress user or block /author/ archives if the username must stay private.",
          pages=[p["url"] for p, _, _ in junk],
          evidence={p["url"]: kind + (f" — exposes WordPress username '{note}'" if kind == "author archive" and note else "")
                    for p, kind, note in junk[:25]})


def _is_feed_url(path: str) -> bool:
    """True when a URL path is a feed URL: a whole segment is "feed".

    Covers /feed/, /tag/<tag>/feed/, /category/<cat>/feed/ and
    /comments/feed/ (also /feed/rss/ — the feed segment need not be
    last). Only whole segments match, so a real post such as
    /blog/how-to-feed-your-dog/ or /blog/feedback-tips/ stays quiet.
    """
    return any(s.lower() == "feed" for s in path.strip("/").split("/") if s)


def _feed_handled(p: dict) -> bool:
    """True when a feed URL is already noindex or blocked.

    Only a positively known handled state counts: a noindex in
    meta/x-robots, or an index_reason of noindex / blocked by
    robots.txt / bot protection. A feed the crawler fetched as XML
    has no indexable flag at all (index_reason "Not HTML"), which is
    unknown, not handled — so indexable False on its own is not
    enough to stay quiet.
    """
    robots = f"{p.get('meta_robots') or ''} {p.get('x_robots') or ''}".lower()
    if "noindex" in robots:
        return True
    reason = (p.get("index_reason") or "").lower()
    return ("noindex" in reason or reason.startswith("blocked by robots.txt")
            or reason.startswith("bot protection"))


def _feed_url_waste(c: Ctx):
    # Feed URLs (B-N6) waste crawl budget: /feed/, /tag/.../feed/,
    # /comments/feed/. Real example from desertwaterservices.com
    # (Johna's audit, DW-04): thousands of /tag/.../feed/ URLs being
    # crawled. Feeds are syndication files, not pages — Google does
    # not rank them, but every feed URL reached by links or listed in
    # the sitemap spends crawl budget that should go to real pages.
    # A feed already noindex or blocked stays quiet; a feed URL with
    # no page row at all (sitemap-only, never fetched) counts too —
    # its indexable state is unknown, not handled.
    found = {}
    for p in c.pages:
        if p.get("source") == "external":
            continue
        if not _is_feed_url(c.path(p["url"])):
            continue
        if _feed_handled(p):
            continue
        in_sm = p["url"] in c.sitemap
        if p.get("source") == "crawl":
            found[p["url"]] = "crawled + sitemap" if in_sm else "crawled"
        elif p.get("source") == "sitemap":
            # Round 45: the old bare `else` labelled any other value
            # "sitemap", so a row with an unknown source was silently
            # counted as a sitemap URL. Unknown values are skipped here
            # (and excluded from ctx.pages upstream by the closed
            # INTERNAL_PAGE_SOURCES filter), never assigned a bucket.
            found[p["url"]] = "sitemap"
    for url in sorted(c.sitemap):
        if url in found or not _is_feed_url(c.path(url)):
            continue
        p = c.by_url.get(url)
        if p is not None and _feed_handled(p):
            continue
        found[url] = "sitemap"
    if not found:
        return
    crawled = sum(1 for w in found.values() if w.startswith("crawled"))
    in_sm = sum(1 for w in found.values() if "sitemap" in w)
    c.add(key="feed-url-waste", module="Indexability", title=f"{len(found)} feed URLs waste crawl budget", impact=3, effort=1,
          detail=(f"Feed URLs (/feed/, /tag/.../feed/, /comments/feed/) are syndication files, not pages — "
                  "Google does not rank them, but every one spends crawl budget. "
                  f"{crawled} were reached by following links and {in_sm} are listed in the sitemap. "
                  "On desertwaterservices.com thousands of /tag/.../feed/ URLs were being crawled."),
          fix="Exclude feeds from the sitemap (SEO plugin: exclude feed URLs from the sitemap) and block them in robots.txt (Disallow: /feed/ and Disallow: /*/feed/ — or noindex them if they must stay reachable), so crawl budget goes to real pages. Then re-crawl: feed URLs should no longer appear.",
          pages=sorted(found),
          evidence={u: f"Found: {w}" for u, w in sorted(found.items())[:25]})


def run(c: Ctx):
    pages, by_url, html, indexable, sitemap = c.pages, c.by_url, c.html, c.indexable, c.sitemap
    v = c.verification

    st = c.stats
    blocked = [p for p in pages if (p["index_reason"] or "").lower().startswith("bot protection")]
    if blocked:
        vendors = sorted({p["index_reason"].split(": ", 1)[-1] for p in blocked})
        c.add(key="bot-protection", module="Indexability", title=f"{len(blocked)} URLs returned a bot protection page instead of content", impact=4, effort=1,
              detail=f"{', '.join(vendors)} answered these requests with a challenge or block page. They were not analysed. If the same rule also challenges search engine crawlers, Google cannot read these pages either.",
              fix="Allowlist the crawler in the firewall, CDN or security plugin and crawl again. Then confirm Googlebot is not challenged with the URL Inspection tool in Search Console.",
              pages=[p["url"] for p in blocked], evidence={p["url"]: f"HTTP {p['status']}, {p['index_reason']}" for p in blocked[:20]}, source="Crawler (response body)")
    crawled_html = [p for p in html if p["source"] == "crawl"]
    # List mode crawls exactly the URLs the user listed, so a small
    # crawled set is complete by definition, not a broken crawl.
    # Only link-following crawls can suffer low crawl coverage.
    list_mode = bool((st.get("probes") or {}).get("list_mode"))
    if len(crawled_html) <= 2 and not list_mode:
        home = next((p for p in html if p["depth"] == 0), None)
        links_home = sum(1 for l in c.links if home and l["from_url"] == home["url"] and l["internal"])
        mode = "after rendering JavaScript" if st.get("mode") == "js" else "in the HTML"
        # No HTML homepage was fetched at all (it errored, or nothing was
        # crawled): saying it "has 0 internal links" would claim a page
        # that was never retrieved had no links.
        if home is None:
            detail = ("No page could be fetched at all, so the crawl could not continue. "
                      "Search engines discover pages the same way, through links. "
                      "The findings in this report cover only these pages, not the whole site.")
            fix = ("Check the site is online and the start URL is correct. If the site is protected by a firewall, "
                   "allowlist the crawler. If pages are only in the sitemap, see the orphan pages finding.")
        else:
            detail = (f"The homepage has {links_home} internal links {mode}, so the crawl could not continue. "
                      "Search engines discover pages the same way, through links. "
                      "The findings in this report cover only these pages, not the whole site.")
            fix = ("Check that menus and content use normal <a href> links. If the site is protected by a firewall, "
                   "allowlist the crawler. If pages are only in the sitemap, see the orphan pages finding.")
        c.add(key="crawl-coverage", module="Indexability", title=f"Only {len(crawled_html)} page{'s' if len(crawled_html) != 1 else ''} could be reached by following links", impact=5, effort=2,
              detail=detail, fix=fix,
              pages=[p["url"] for p in crawled_html], evidence={"homepage_internal_links": links_home, "crawl_mode": st.get("mode", "raw"), "sitemap_urls": len(sitemap)})
    e4 = [p for p in pages if p["status"] and 400 <= p["status"] < 500 and p["source"] == "crawl"]
    if e4:
        c.add(key="broken-internal", module="Indexability", title=f"{len(e4)} internal URLs return 4xx errors", impact=4, effort=1,
              detail="Internal links point to pages that do not exist. Users hit dead ends and crawl budget is wasted.",
              fix="Update each link to a live page, or 301 redirect the dead URL to the closest relevant page.",
              pages=[p["url"] for p in e4], evidence={p["url"]: {"status": p["status"], "linked_from": c.inlink_sources(p["url"])} for p in e4[:25]},
              confidence="Confirmed" if all(v.get(p["url"], {}).get("persistent") is True for p in e4) else "Likely", source="Crawler (re-checked)")

    e5 = [p for p in pages if p["status"] is not None and (p["status"] >= 500 or p["status"] == 0)]
    persist = [p for p in e5 if v.get(p["url"], {}).get("persistent") is True]
    flaky = [p for p in e5 if v.get(p["url"], {}).get("persistent") is False]
    # persistent is None (or no verification entry at all) means the URL was
    # never re-checked — the verification pass only re-checks the 500 worst
    # error URLs. Unknown is never reported as verified-persistent.
    unknown = [p for p in e5 if v.get(p["url"], {}).get("persistent") is None]
    if persist:
        c.add(key="server-errors", module="Indexability", title=f"{len(persist)} URLs return server errors or time out", impact=5, effort=3,
              detail="These failed on the crawl and again on two re-checks a few seconds apart. Google drops pages that keep failing.",
              fix="Check the server error log for these URLs. Common causes: PHP fatal errors, memory limits, plugin conflicts, database timeouts.",
              pages=[p["url"] for p in persist], evidence={p["url"]: v.get(p["url"], {}).get("statuses", [p["status"]]) for p in persist[:20]}, source="Crawler (re-checked 2x)")
    if flaky:
        c.add(key="intermittent-errors", module="Indexability", title=f"{len(flaky)} URLs failed once then recovered", impact=2, effort=3, confidence="Needs manual check",
              detail="These returned an error during the crawl but loaded on re-check. Could be load during the crawl or an unstable host.",
              fix="Watch uptime and error logs. If it repeats in the next audit, investigate hosting resources.",
              pages=[p["url"] for p in flaky], evidence={p["url"]: v[p["url"]]["statuses"] for p in flaky})
    if unknown:
        c.add(key="server-errors-unchecked", module="Indexability", title=f"{len(unknown)} URLs failed during the crawl but were not re-checked", impact=4, effort=3, confidence="Likely",
              detail="These returned a server error or timed out during the crawl, but the verification pass only re-checks the 500 worst error URLs, so these were never re-checked. They may be real server errors or one-off failures — the report cannot tell which.",
              fix="Re-crawl, or check the server error log for these URLs directly. If they load fine in a browser, they were likely one-off failures.",
              pages=[p["url"] for p in unknown],
              evidence={p["url"]: {"status": p["status"], "linked_from": c.inlink_sources(p["url"])} for p in unknown[:20]}, source="Crawler (not re-checked)")

    # Redirects
    redirects = [p for p in pages if p["status"] and 300 <= p["status"] < 400]
    linked = [p for p in redirects if p["inlinks"] > 0]
    if linked:
        c.add(key="links-to-redirects", module="Indexability", title=f"{len(linked)} internal links point to redirecting URLs", impact=2, effort=2,
              detail="Every redirect adds a round trip for users and bots, and wastes crawl budget.",
              fix="Replace these links with the final destination URL.", pages=[p["url"] for p in linked],
              evidence={p["url"]: {"to": p["final_url"], "linked_from": c.inlink_sources(p["url"])} for p in linked[:20]})
    chains, loops = [], []
    for r in redirects:
        hops, cur = [r["url"]], r
        while cur and cur["status"] and 300 <= cur["status"] < 400 and cur["final_url"]:
            if cur["final_url"] in hops:
                loops.append(hops + [cur["final_url"]])
                break
            hops.append(cur["final_url"])
            cur = by_url.get(cur["final_url"])
            if len(hops) > 10:
                break
        if len(hops) > 2 and not any(l[0] == r["url"] for l in loops):
            chains.append(hops)
    if chains:
        c.add(key="redirect-chains", module="Indexability", title=f"{len(chains)} redirect chains (2 or more hops)", impact=3, effort=2,
              detail="Each hop slows discovery and can lose signals.", fix="Point the first URL straight at the final destination in the redirect rules.",
              pages=[x[0] for x in chains], evidence={x[0]: " -> ".join(x) for x in chains[:20]})
    if loops:
        c.add(key="redirect-loops", module="Indexability", title=f"{len(loops)} redirect loops", impact=5, effort=2,
              detail="These URLs redirect in a circle and never load.", fix="Fix the conflicting redirect rules (often an HTTPS plugin plus a server rule).",
              pages=[x[0] for x in loops], evidence={x[0]: " -> ".join(x) for x in loops})

    # http / www variants
    probes = c.stats.get("probes", {})
    pref = urlsplit(probes.get("preferred") or c.site.start_url)
    bad = []
    for var in probes.get("variants", []):
        u = urlsplit(var["url"])
        if (u.scheme, u.netloc) == (pref.scheme, pref.netloc) or var["status"] == 0:
            continue
        loc = urlsplit(var["location"]) if var.get("location") else None
        if var["status"] == 200 or var["status"] not in (301, 308) or not loc or (loc.scheme and loc.scheme != pref.scheme):
            bad.append(var)
    if bad:
        c.add(key="host-variants", module="Indexability", title="HTTP / www versions do not all 301 to one preferred version",
              impact=4 if any(b["status"] == 200 for b in bad) else 3, effort=1,
              detail=f"Preferred: {pref.scheme}://{pref.netloc}. " + "; ".join(f"{b['url']} returns {b['status']}" + (f" to {b['location']}" if b.get("location") else "") for b in bad),
              fix="Add one server or CDN rule that 301 redirects every variant to the preferred origin in a single hop.", evidence={"variants": probes.get("variants")})
    if probes.get("soft404") == 200:
        # The probe follows redirects, so a 200 can mean three things: the
        # probe URL itself answered 200, it redirected to the homepage (also
        # a soft 404), or it redirected to some other live page (not one).
        # Probes recorded before the final URL was stored have no final URL;
        # a stored 200 from those could only be a direct 200, so it fires.
        final = (probes.get("soft404_final_url") or "").rstrip("/")
        probe = (probes.get("soft404_probe_url") or "").rstrip("/")
        home = (probes.get("preferred") or c.site.start_url).rstrip("/")
        if not final or final in (home, probe):
            c.add(key="soft-404", module="Indexability", title="Non-existent URLs return 200 instead of 404 (soft 404)", impact=4, effort=2,
                  detail="A random URL that cannot exist returned HTTP 200. Google treats these as soft 404s and may index junk URLs.",
                  fix="Return a real 404 status for missing pages (theme 404 template or catch-all route).")

    # Canonicals
    no_canon = [p for p in html if not p["canonical"]]
    if no_canon:
        c.add(key="canonical-missing", module="Indexability", title=f"{len(no_canon)} pages have no canonical tag", impact=2, effort=1,
              detail="Without a canonical, parameter and tracking variants can be treated as duplicates.",
              fix="Output a self referencing absolute canonical on every indexable page (usually one SEO plugin setting).", pages=[p["url"] for p in no_canon])
    canon_bad = [(p, by_url[p["canonical"]]) for p in html if p["canonical"] and p["canonical"] != p["url"] and p["canonical"] in by_url
                 and (by_url[p["canonical"]]["status"] != 200 or "noindex" in (by_url[p["canonical"]]["meta_robots"] or "").lower())]
    if canon_bad:
        c.add(key="canonical-to-bad", module="Indexability", title=f"{len(canon_bad)} canonicals point to redirecting, broken or noindex URLs", impact=4, effort=2,
              detail="A canonical must point to a live, indexable 200 page.", fix="Point each canonical at the final, indexable URL.",
              pages=[p["url"] for p, _ in canon_bad], evidence={p["url"]: f"{p['canonical']} ({t['status']})" for p, t in canon_bad[:20]})
    canon_linked = [p for p in html if p["canonical"] and p["canonical"].rstrip("/") != p["url"].rstrip("/") and p["inlinks"] >= 5]
    if canon_linked:
        c.add(key="links-to-noncanonical", module="Internal links", title=f"{len(canon_linked)} canonicalised URLs still get many internal links", impact=2, effort=2,
              detail="Internal links say one URL matters while the canonical says another one does.", fix="Link to the canonical URL directly.",
              pages=[p["url"] for p in canon_linked])

    # noindex
    noindex = [p for p in html if "noindex" in f"{p['meta_robots'] or ''} {p['x_robots'] or ''}".lower()]
    if len(noindex) >= 3 and len(noindex) >= 0.8 * max(1, len(html)):
        c.add(key="sitewide-noindex", module="Indexability", title=f"{len(noindex)} of {len(html)} pages are set to noindex", impact=5, effort=1,
              detail="Almost the whole site tells Google not to index it.", fix="Remove the site-wide noindex setting.", pages=[p["url"] for p in noindex])
    in_sm = [p for p in noindex if p["url"] in sitemap]
    if in_sm:
        c.add(key="noindex-in-sitemap", module="Indexability", title=f"{len(in_sm)} noindex pages are listed in the sitemap", impact=4, effort=1,
              detail="The sitemap asks Google to index pages that say not to index them.", fix="Remove noindex if the page should rank, otherwise remove it from the sitemap.",
              pages=[p["url"] for p in in_sm])
    heavy = [p for p in noindex if p["inlinks"] >= 10 and p["url"] not in sitemap]
    if heavy:
        c.add(key="noindex-linked", module="Indexability", title=f"{len(heavy)} heavily linked pages are noindex", impact=3, effort=1, confidence="Needs manual check",
              detail="These pages get 10 or more internal links but are noindex. Check it is intentional.", fix="Remove noindex if they should rank.", pages=[p["url"] for p in heavy])

    _junk_indexed(c)
    _feed_url_waste(c)
    _sitemap_non_html(c)
    _sitemap_template_user(c)
    _page_id_links(c)

    # robots.txt
    blocked = [p for p in pages if (p["index_reason"] or "").strip().lower() == "blocked by robots.txt"]
    blocked_sm = [p for p in blocked if p["url"] in sitemap]
    if blocked_sm:
        c.add(key="robots-blocks-sitemap", module="Indexability", title=f"{len(blocked_sm)} sitemap URLs are blocked by robots.txt", impact=4, effort=1,
              detail="Google cannot crawl these pages.", fix="Remove the matching Disallow rule or take the URLs out of the sitemap.", pages=[p["url"] for p in blocked_sm])
    elif blocked:
        c.add(key="robots-blocks", module="Indexability", title=f"{len(blocked)} linked URLs are blocked by robots.txt", impact=1, effort=1, confidence="Needs manual check",
              detail="Usually fine for admin, cart or search pages. Make sure nothing important is listed.", fix="Review the list.", pages=[p["url"] for p in blocked])
    rt = probes.get("robots_txt", "")
    if re.search(r"(?i)disallow:\s*\S*\.(css|js)\b", rt) or re.search(r"(?im)disallow:\s*/wp-includes/?\s*$", rt):
        c.add(key="robots-blocks-assets", module="Indexability", title="robots.txt blocks CSS or JavaScript", impact=3, effort=1,
              detail="Google needs CSS and JS to render pages.", fix="Remove Disallow rules for CSS, JS and /wp-includes/.")

    # Sitemap vs crawl
    crawled = {p["url"] for p in pages if p["source"] == "crawl"}
    if not sitemap:
        c.add(key="sitemap-missing", module="Indexability", title="No XML sitemap found", impact=3, effort=1,
              detail="Checked robots.txt, /sitemap.xml and /sitemap_index.xml.", fix="Generate a sitemap, reference it in robots.txt and submit it in Search Console.")
    else:
        orphan = [p for p in pages if p["source"] == "sitemap" and p["indexable"]]
        if orphan:
            c.add(key="orphan-pages", module="Internal links", title=f"{len(orphan)} orphan pages (in sitemap, no internal links)", impact=3, effort=2,
                  detail="The crawler could not reach these through any internal link.", fix="Link to them from relevant hubs, or remove them if no longer needed.",
                  pages=[p["url"] for p in orphan])
        missing = [p for p in indexable if p["source"] == "crawl" and p["url"] not in sitemap]
        if missing:
            c.add(key="missing-from-sitemap", module="Indexability", title=f"{len(missing)} indexable pages are missing from the sitemap", impact=2, effort=1,
                  detail="The crawler found these through links but the sitemap does not list them.", fix="Regenerate the sitemap and check excluded post types.",
                  pages=[p["url"] for p in missing])
        dirty = [p for p in pages if p["url"] in sitemap and (p["status"] != 200 or not p["indexable"])
                 and (p["index_reason"] or "").strip().lower() != "blocked by robots.txt" and "noindex" not in (p["index_reason"] or "").lower()
                 # Recovered on re-check but content never re-fetched: an empty
                 # 200 with no parsed content is not a dirty sitemap URL.
                 and not (p["index_reason"] or "").lower().startswith(RECOVERED_UNPARSED.lower())]
        if dirty:
            c.add(key="sitemap-dirty", module="Indexability", title=f"{len(dirty)} sitemap URLs redirect, error or are canonicalised", impact=3, effort=1,
                  detail="A sitemap should only list final, indexable 200 URLs.", fix="Remove these URLs or replace them with their final URLs.",
                  pages=[p["url"] for p in dirty], evidence={p["url"]: p["index_reason"] for p in dirty[:20]})

    # hreflang
    missing_ret = []
    for p in html:
        for alt in p["hreflang"]:
            t = by_url.get(alt.get("href"))
            if t and t["url"] != p["url"] and t["status"] == 200 and not any(h.get("href") == p["url"] for h in t["hreflang"]):
                missing_ret.append(f"{p['url']} -> {alt['href']}")
    if missing_ret:
        c.add(key="hreflang-return", module="Indexability", title=f"{len(missing_ret)} hreflang links have no return link", impact=3, effort=2,
              detail="Hreflang must be reciprocal or Google ignores the pair.", fix="Add the missing return annotations.", evidence={"pairs": missing_ret[:30]})

    params = [p for p in pages if p["source"] == "crawl" and urlsplit(p["url"]).query]
    if len(params) > 20 and len(params) / max(1, len(crawled)) > 0.2:
        c.add(key="parameter-urls", module="Indexability", title=f"{len(params)} crawlable parameter URLs ({round(100 * len(params) / len(crawled))}% of the crawl)", impact=3, effort=3,
              detail="Filters, sorting and session parameters create many near identical URLs and eat crawl budget.",
              fix="Canonicalise parameter URLs to the clean URL and avoid plain <a> links to sort/filter combinations.", pages=[p["url"] for p in params])

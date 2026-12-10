"""Root cause analysis.

Issues are symptoms ("17 pages have no canonical", "1 internal link points to a redirect").
This module looks at where links sit (menu, footer, content), which template pages belong to,
how pages were discovered, and how URLs differ, and groups symptoms under the underlying cause
with evidence and concrete fix steps. One cause can explain several issues, and one fix can
clear many affected pages.
"""
import math
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from checks.context import normalize_confidence

CHROME = {"nav", "header", "footer", "aside"}
ZONE_NAME = {"nav": "main menu", "header": "header", "footer": "footer", "aside": "sidebar", "main": "page content"}

CMS_HEAD_FIX = {
    "WordPress": "Install or re-enable an SEO plugin (Yoast SEO or Rank Math). Both output canonical, meta description and Open Graph tags for every template. If one is active, check that the theme calls wp_head() in header.php.",
    "Shopify": "Shopify themes output canonical in theme.liquid by default ({{ canonical_url }}). The theme has been edited: restore the canonical and description lines in layout/theme.liquid.",
    "Wix": "Set SEO patterns per page type under Marketing & SEO > SEO Settings.",
    "Next.js": "Add canonical and description in the metadata API (export const metadata or generateMetadata) of the shared layout or route segment.",
}


def n(count, one, many=None):
    """'1 page' / '3 pages'."""
    return f"{count} {one if count == 1 else (many or one + 's')}"


def _path(u):
    return urlsplit(u).path


def _variant_class(src: str, dst: str) -> str:
    a, b = urlsplit(src), urlsplit(dst or "")
    if not dst:
        return "moved"
    if a.scheme == "http" and b.scheme == "https" and a.netloc == b.netloc and a.path == b.path:
        return "https"
    if a.netloc.removeprefix("www.") == b.netloc.removeprefix("www.") and a.netloc != b.netloc:
        return "host"
    if a.path.rstrip("/") == b.path.rstrip("/") and a.path != b.path and a.query == b.query:
        return "slash"
    if a.path.lower() == b.path.lower() and a.path != b.path:
        return "case"
    return "moved"


def _closest_live(broken: str, live: list[str]) -> tuple[str | None, str | None]:
    """Find the live page a broken URL was probably meant to be."""
    b = urlsplit(broken)
    bp = b.path
    for u in live:
        up = urlsplit(u).path
        if up.lower() == bp.lower() and up != bp:
            return u, "different letter case"
        if up.rstrip("/") == bp.rstrip("/") and up != bp:
            return u, "trailing slash"
    segs = [s for s in bp.split("/") if s]
    dedup = [s for i, s in enumerate(segs) if i == 0 or s != segs[i - 1]]
    if dedup != segs:
        cand = "/" + "/".join(dedup)
        for u in live:
            if urlsplit(u).path.rstrip("/") == cand.rstrip("/"):
                return u, "repeated path segment (relative link bug)"
    if segs:
        slug = segs[-1].lower()
        same_slug = [u for u in live if [s for s in urlsplit(u).path.split("/") if s][-1:] == [slug]]
        if len(same_slug) == 1:
            return same_slug[0], "page moved to a new folder"
    return None, None


class Engine:
    def __init__(self, ctx, issues):
        self.c = ctx
        self.issues = {i["key"]: i for i in issues}
        self.html = ctx.html
        self.n_html = max(1, len(ctx.html))
        self.incoming = defaultdict(list)
        for l in ctx.links:
            if l["internal"] or l["to_url"] in ctx.by_url:
                self.incoming[l["to_url"]].append(l)
        self.tpl_of = {p["url"]: p["template_id"] for p in ctx.pages}
        self.tpl = {t.id: t for t in ctx.templates}
        self.cms = ctx.site.cms or "Unknown"
        self.causes = []

    # ---------- helpers ----------
    def sources(self, url):
        return list(dict.fromkeys(l["from_url"] for l in self.incoming.get(url, [])))

    def zones(self, url):
        return Counter(l["zone"] or "main" for l in self.incoming.get(url, []))

    def is_sitewide(self, url):
        srcs = self.sources(url)
        z = self.zones(url)
        chrome = sum(n for k, n in z.items() if k in CHROME)
        return len(srcs) / self.n_html >= 0.5 and chrome >= sum(z.values()) * 0.6

    def anchor(self, url):
        a = Counter((l["anchor"] or "").strip() for l in self.incoming.get(url, []) if (l["anchor"] or "").strip())
        return a.most_common(1)[0][0] if a else ""

    def has(self, key):
        return key in self.issues

    def add(self, **kw):
        # Same closed set as checks.context (round 41): a cause confidence
        # is one of "Confirmed" / "Likely" / "Needs manual check"; anything
        # else falls back to "Confirmed", never raising mid-audit.
        kw["confidence"] = normalize_confidence(kw.get("confidence", "Confirmed"))
        kw["issue_keys"] = [k for k in kw.get("issue_keys", []) if k in self.issues]
        if not kw["issue_keys"]:
            return
        kw["impact"] = max(self.issues[k]["impact"] for k in kw["issue_keys"])
        n = max(1, kw.get("pages_affected", 1))
        kw["rank"] = round(kw["impact"] * (1 + math.log10(n)) * (1 + 0.3 * (len(kw["issue_keys"]) - 1)) / kw["effort"], 2)
        self.causes.append(kw)

    # ---------- causes ----------
    def broken_links(self):
        if not self.has("broken-internal"):
            return
        broken = self.issues["broken-internal"]["pages"]
        live = [p["url"] for p in self.html]
        sitewide, moved, content = [], [], []
        for b in broken:
            if self.is_sitewide(b):
                sitewide.append(b)
                continue
            target, why = _closest_live(b, live)
            if target:
                moved.append((b, target, why))
            else:
                content.append(b)
        # A whole section removed without redirects
        by_section = defaultdict(list)
        for b in content:
            seg = [s for s in _path(b).split("/") if s][:1]
            if seg:
                by_section[seg[0]].append(b)
        removed = {s: us for s, us in by_section.items() if len(us) >= 3 and not any(_path(u).startswith(f"/{s}/") for u in live)}
        for s, us in removed.items():
            content = [b for b in content if b not in us]
            self.add(key=f"removed-section-{s}", title=f"The /{s}/ section was removed without redirects",
                     summary=f"{len(us)} broken URLs all sit under /{s}/ and no live page exists there any more.",
                     mechanism="When a whole folder is deleted or renamed, every link and backlink to it breaks at once. This is the usual result of a site migration or a category being deleted.",
                     fix_steps=[f"Add one redirect rule that sends /{s}/* to the closest new section (or each URL to its new page).",
                                "Update internal links that still point into the old folder.", "Check Search Console > Links for external backlinks into this folder."],
                     evidence=[{"Broken URL": u, "Linked from": len(self.sources(u))} for u in us[:25]],
                     issue_keys=["broken-internal"], pages_affected=len(us), effort=2)
        if sitewide:
            z = Counter(k for b in sitewide for k, n in self.zones(b).items() for _ in range(n) if k in CHROME).most_common(1)[0][0]
            self.add(key="broken-sitewide-link", title=f"Broken link in the {ZONE_NAME[z]} (repeated on every page)",
                     summary=f"{n(len(sitewide), 'dead link')} in the {ZONE_NAME[z]} {'appears' if len(sitewide) == 1 else 'appear'} on {n(max(len(self.sources(b)) for b in sitewide), 'page')}. One menu edit fixes all of them.",
                     mechanism=f"The link lives in a shared {ZONE_NAME[z]} block, so the crawler meets it on every page. It looks like hundreds of broken links but it is one wrong menu item.",
                     fix_steps=[f"Open the {ZONE_NAME[z]} settings (WordPress: Appearance > Menus or the theme footer widget) and correct or remove: " + ", ".join(f'"{self.anchor(b) or b}"' for b in sitewide[:5]) + ".",
                                "Or add a 301 redirect from the dead URL to the correct page if it has backlinks."],
                     evidence=[{"Link text": self.anchor(b), "Target": b, "Status": self.c.by_url.get(b, {}).get("status"), "Pages with this link": len(self.sources(b)), "Located in": ZONE_NAME[z]} for b in sitewide],
                     issue_keys=["broken-internal"], pages_affected=max(len(self.sources(b)) for b in sitewide), effort=1)
        if moved:
            self.add(key="broken-moved", title="Links point to old or mistyped URLs, the live pages still exist",
                     summary=f"{n(len(moved), 'broken URL')} {'has' if len(moved) == 1 else 'have'} a live equivalent on the site. The page was not deleted, the link is wrong.",
                     mechanism="Usually caused by a changed permalink or folder, hand typed links, relative links missing a leading slash, or case sensitive servers.",
                     fix_steps=["Add a 301 redirect from each old URL to its live equivalent (table below).", "Then update the links at the source pages so they point straight to the live URL."],
                     evidence=[{"Broken URL": b, "Live page": t, "Why": w, "Linked from": ", ".join(_path(s) for s in self.sources(b)[:3])} for b, t, w in moved[:30]],
                     issue_keys=["broken-internal"], pages_affected=len(moved), effort=1)
        if content:
            rows = [{"Source page": s, "Link text": l["anchor"], "Broken target": b, "Status": self.c.by_url.get(b, {}).get("status")}
                    for b in content for s in self.sources(b)[:5] for l in self.incoming[b] if l["from_url"] == s][:40]
            self.add(key="broken-in-content", title="Broken links typed into page content",
                     summary=f"{len(content)} dead URL{'s are' if len(content) > 1 else ' is'} linked from the body text of specific pages, not from a shared menu.",
                     mechanism="These links were added inside articles or page builder blocks and the target was later deleted or never existed. Each one has to be edited on its source page.",
                     fix_steps=["Edit each source page listed below and update or remove the link.", "If the target had traffic or backlinks, restore it or redirect it instead."],
                     evidence=rows, issue_keys=["broken-internal"], pages_affected=len({r["Source page"] for r in rows}), effort=2)

    def redirects(self):
        # A redirect loop has no final URL, so its start pages must not
        # reach the groups below: they would be classed "moved" and the
        # "moved pages" cause would tell the user to update links to a
        # destination that does not exist. Loops get their own cause in
        # redirect_loops(); this filter keeps the two explanations apart.
        loop_starts = set(self.issues["redirect-loops"]["pages"]) if self.has("redirect-loops") else set()
        linked = [p for p in self.c.pages if p["status"] and 300 <= p["status"] < 400 and (self.incoming.get(p["url"]) or p["url"] in self.c.sitemap)
                  and p["url"] not in loop_starts]
        if not linked:
            return
        groups = defaultdict(list)
        for p in linked:
            cls = _variant_class(p["url"], p["final_url"])
            if cls == "moved":
                cls = "moved-sitewide" if self.is_sitewide(p["url"]) else "moved"
            groups[cls].append(p)

        def keys_for(ps):
            ks = ["links-to-redirects"]
            urls = {p["url"] for p in ps}
            if any(u in self.c.sitemap for u in urls):
                ks.append("sitemap-dirty")
            if self.has("redirect-chains") and urls & set(self.issues["redirect-chains"]["pages"]):
                ks.append("redirect-chains")
            return ks

        def chain(u):
            hops, cur = [u], self.c.by_url.get(u)
            while cur and cur["status"] and 300 <= cur["status"] < 400 and cur["final_url"] and cur["final_url"] not in hops and len(hops) < 10:
                hops.append(cur["final_url"])
                cur = self.c.by_url.get(cur["final_url"])
            return hops

        rows = lambda ps: [{"Linked URL": p["url"], "Ends at": chain(p["url"])[-1], "Hops": len(chain(p["url"])) - 1,
                            "Linked from": len(self.sources(p["url"])), "In sitemap": "yes" if p["url"] in self.c.sitemap else "no"} for p in ps[:30]]
        if groups.get("slash"):
            ps = groups["slash"]
            pref = "with" if urlsplit(ps[0]["final_url"]).path.endswith("/") else "without"
            mixed = len({urlsplit(p["final_url"]).path.endswith("/") for p in ps}) > 1
            self.add(key="redirect-slash", title="Trailing slashes are used inconsistently in links" if mixed else f"Trailing slash mismatch: the server wants URLs {pref} a trailing slash",
                     summary=f"{n(len(ps), 'linked URL')} {'differs' if len(ps) == 1 else 'differ'} from the final URL only by the slash at the end, so every click and crawl goes through a redirect.",
                     mechanism="The CMS permalink setting and the links in menus, content or the sitemap use different slash styles.",
                     fix_steps=["Link every URL exactly as the server serves it (see the Ends at column), and use one slash style for new pages." if mixed else f"Pick one style (the server currently prefers URLs {pref} the slash) and make menus, content links, canonicals and the sitemap use it.",
                                "WordPress: Settings > Permalinks controls this. A search and replace on the database fixes old content links."],
                     evidence=rows(ps), issue_keys=keys_for(ps), pages_affected=sum(len(self.sources(p["url"])) for p in ps), effort=2)
        if groups.get("https"):
            ps = groups["https"]
            self.add(key="redirect-http", title="Internal links are hard coded with http://",
                     summary=f"{n(len(ps), 'internal URL')} {'is' if len(ps) == 1 else 'are'} linked with http:// and {'redirects' if len(ps) == 1 else 'redirect'} to https://.",
                     mechanism="Content created before the site moved to HTTPS still stores absolute http:// links in the database.",
                     fix_steps=["Run a search and replace of http://yourdomain with https://yourdomain on the database (WordPress: Better Search Replace plugin, or WP-CLI wp search-replace).", "Update menu items that use custom links."],
                     evidence=rows(ps), issue_keys=keys_for(ps) + ["internal-http"], pages_affected=len(ps), effort=1)
        if groups.get("host"):
            ps = groups["host"]
            self.add(key="redirect-host", title="Internal links use the non-preferred www / non-www host",
                     summary=f"{n(len(ps), 'link')} {'points' if len(ps) == 1 else 'point'} to the other host version and {'redirects' if len(ps) == 1 else 'redirect'}.", mechanism="Absolute links were saved with the other host name.",
                     fix_steps=["Search and replace the old host with the preferred one in content and menus."], evidence=rows(ps), issue_keys=keys_for(ps), pages_affected=len(ps), effort=1)
        if groups.get("moved-sitewide"):
            ps = groups["moved-sitewide"]
            zone = Counter(l["zone"] for p in ps for l in self.incoming[p["url"]]).most_common(1)[0][0] or "nav"
            multi = [p for p in ps if len(chain(p["url"])) > 2]
            self.add(key="redirect-menu", title=f"The {ZONE_NAME.get(zone, zone)} links to " + ("an old URL that now redirects" if len(ps) == 1 else "old URLs that now redirect"),
                     summary=f"The {ZONE_NAME.get(zone, zone)} {'link' if len(ps) == 1 else 'links'} {', '.join(chr(34) + self.anchor(p['url']) + chr(34) for p in ps[:3])} {'points' if len(ps) == 1 else 'point'} to an old address. The link is on every page, so every page starts with a redirect" + (" that passes through a chain of several redirects." if multi else "."),
                     mechanism="The page was renamed and a redirect was added, but the menu item was never updated. Chains appear when the page was renamed more than once.",
                     fix_steps=["Edit the menu item and point it at the final URL shown below.", "Then change the old redirects so each one goes straight to the final URL in one hop."],
                     evidence=rows(ps), issue_keys=keys_for(ps), pages_affected=max(len(self.sources(p["url"])) for p in ps), effort=1)
        if groups.get("moved"):
            ps = groups["moved"]
            self.add(key="redirect-content", title="Content and sitemap still reference moved pages",
                     summary=f"{n(len(ps), 'URL')} {'was' if len(ps) == 1 else 'were'} moved with a redirect, but pages or the sitemap still use the old address.",
                     mechanism="Redirects were added when pages moved, but old links were left in content, or the sitemap is a static file that was not regenerated.",
                     fix_steps=["Update the source links to the final URL.", "Regenerate the XML sitemap so it only lists final URLs."],
                     evidence=rows(ps), issue_keys=keys_for(ps), pages_affected=len(ps), effort=2)

    def redirect_loops(self):
        """Redirect loops: URLs that redirect in a circle and never load.

        The redirect-loops issue (checks/indexability) carries the loop
        as evidence {start URL: "A -> B -> A"}. It is deliberately not
        folded into redirects(): a loop has no final URL, so the "moved
        pages" cause would tell the user to update links to a destination
        that does not exist. The fix is also different — untangle the
        conflicting rules — not update links. The one issue key maps to
        this one cause, in the exposed-file pattern (round 36): the
        cause reads the issue's evidence, it does not re-derive loops.
        """
        if not self.has("redirect-loops"):
            return
        issue = self.issues["redirect-loops"]
        ev = issue.get("evidence") or {}
        if ev:
            rows = [{"Loop": chain, "Starts at": url} for url, chain in sorted(ev.items())[:25]]
        else:
            rows = [{"Loop": url, "Starts at": url} for url in issue["pages"][:25]]
        self.add(key="redirect-loop", title="Redirect loops: URLs that redirect in a circle and never load",
                 summary=f"{n(len(issue['pages']), 'URL')} {'redirects' if len(issue['pages']) == 1 else 'redirect'} in a circle and never load a page.",
                 mechanism="Two redirect rules point at each other — usually an HTTPS or www rule in a plugin plus a conflicting rule on the server, or two plugins each redirecting to the other form — so the browser follows the circle until it gives up.",
                 fix_steps=["Find the two rules that point at each other (SEO plugin redirect settings, .htaccess or the server config) and keep one: the redirect must end at the final URL, not at another redirect.",
                            "Test each loop URL with curl -I: it must answer 200 at the end of the chain, not another 3xx.",
                            "Then update any internal links that point at the loop URLs."],
                 evidence=rows, issue_keys=["redirect-loops"], pages_affected=len(issue["pages"]), effort=2)

    def duplicates(self):
        def groups(field):
            m = defaultdict(list)
            for p in self.c.indexable:
                v = (p[field] or "").strip().lower()
                if v:
                    m[v].append(p)
            return {k: ps for k, ps in m.items() if len(ps) > 1}

        home = next((p for p in self.html if p["depth"] == 0), None)
        n_idx = max(1, len(self.c.indexable))
        # Meta descriptions: one value used across much of the site
        if self.has("desc-duplicate"):
            for val, ps in sorted(groups("meta_description").items(), key=lambda x: -len(x[1])):
                if len(ps) / n_idx >= 0.4:
                    copied = home and (home["meta_description"] or "").strip().lower() == val
                    self.add(key="desc-sitewide-default", title="One default meta description is used across the site",
                             summary=f"{len(ps)} of {n_idx} indexable pages ({round(100 * len(ps) / n_idx)}%) share the same description" + (", copied from the homepage." if copied else "."),
                             mechanism="The theme or SEO plugin falls back to a single site description when a page has none of its own. Google usually ignores it and writes its own snippet.",
                             fix_steps=["Set a description template per post type (Yoast/Rank Math: Search Appearance > Content types, use variables such as %%title%% and %%excerpt%%).", "Write custom descriptions for the top 20 pages by traffic first."],
                             evidence=[{"Shared description": val[:160], "Pages": len(ps), "Templates": ", ".join(sorted({self.tpl[p['template_id']].pattern for p in ps if p['template_id'] in self.tpl}))}],
                             issue_keys=["desc-duplicate"], pages_affected=len(ps), effort=2)
                    break
        if self.has("title-duplicate"):
            pag, param, manual = [], [], []
            for val, ps in groups("title").items():
                paths = {_path(p["url"]) for p in ps}
                if any(re.search(r"[?&]page=|/page/\d+", p["url"]) for p in ps):
                    pag.append((val, ps))
                elif len(paths) == 1:
                    param.append((val, ps))
                else:
                    manual.append((val, ps))
            if pag:
                self.add(key="title-pagination", title="Paginated pages reuse the first page's title",
                         summary=f"{n(sum(len(ps) for _, ps in pag), 'paginated URL')} repeat the title of page 1.",
                         mechanism="The archive template prints the same title on every page of the list.",
                         fix_steps=['Add the page number to the title on page 2 and later, for example "Blog, page 2". Most SEO plugins have a %%page%% variable.'],
                         evidence=[{"Title": v, "URLs": ", ".join(_path(p["url"]) + (("?" + urlsplit(p["url"]).query) if urlsplit(p["url"]).query else "") for p in ps)} for v, ps in pag[:15]],
                         issue_keys=["title-duplicate"], pages_affected=sum(len(ps) for _, ps in pag), effort=1)
            if param:
                self.add(key="title-parameters", title="Parameter URLs are indexable copies of the same page",
                         summary=f"{n(len(param), 'page')} {'is' if len(param) == 1 else 'are'} reachable under several query string variants with the same title.",
                         mechanism="Sorting, filter or tracking parameters create new URLs, and without a canonical each one is a separate indexable page.",
                         fix_steps=["Output a canonical pointing to the clean URL on every parameter variant.", "Avoid linking to parameter URLs in plain links."],
                         evidence=[{"Title": v, "URLs": ", ".join(p["url"] for p in ps[:5])} for v, ps in param[:15]],
                         issue_keys=["title-duplicate", "canonical-missing"], pages_affected=sum(len(ps) for _, ps in param), effort=2)
            if manual:
                self.add(key="title-copied", title="Different pages were given the same title",
                         summary=f"{n(sum(len(ps) for _, ps in manual), 'page')} in {n(len(manual), 'group')} have identical titles but different URLs and content.",
                         mechanism="Usually a page was duplicated in the editor and the title was never changed, or posts were imported with a placeholder title.",
                         fix_steps=["Rewrite each title so it names the specific topic of that page."],
                         evidence=[{"Title": v, "Pages": ", ".join(_path(p["url"]) for p in ps[:6])} for v, ps in manual[:15]],
                         issue_keys=["title-duplicate"], pages_affected=sum(len(ps) for _, ps in manual), effort=2, confidence="Likely")

    def template_gaps(self):
        """Elements a template never outputs. One template edit clears every symptom below."""
        element = {"canonical-missing": "canonical tag", "desc-missing": "meta description", "h1-missing": "H1 heading", "img-dimensions": "image width/height",
                   "schema-article": "Article schema", "schema-product": "Product schema", "schema-service": "Service schema", "schema-breadcrumb": "Breadcrumb schema"}
        per_tpl = defaultdict(list)
        for key, label in element.items():
            if not self.has(key):
                continue
            for t in self.issues[key]["templates"].get("fix", []):
                per_tpl[t["id"]].append((key, label, t))
        all_tpl = [t for t in self.c.templates if t.page_count >= 1]
        # Canonical missing on (almost) every template: the site has no head logic for SEO tags at all
        if self.has("canonical-missing") and len(self.issues["canonical-missing"]["pages"]) >= 0.9 * self.n_html:
            missing_desc = self.has("desc-missing") and len(self.issues["desc-missing"]["pages"]) >= 0.5 * self.n_html
            self.add(key="no-seo-head", title="The site has no SEO tag output in the <head> at all",
                     summary=f"{len(self.issues['canonical-missing']['pages'])} of {self.n_html} pages have no canonical tag" + (" and most have no meta description" if missing_desc else "") + ". This is not page by page, it is missing from the shared head template.",
                     mechanism="Canonical and description tags are normally printed by an SEO plugin or by the framework's head/metadata layer. When they are absent everywhere, that layer is missing or switched off.",
                     fix_steps=[CMS_HEAD_FIX.get(self.cms, "Add canonical and meta description output to the shared <head> template so every page gets a self referencing canonical."),
                                "Recrawl to confirm the tags appear on every template."],
                     evidence=[{"Template": t.name, "Pattern": t.pattern, "Pages": t.page_count} for t in all_tpl],
                     issue_keys=["canonical-missing"] + (["desc-missing"] if missing_desc else []), pages_affected=len(self.issues["canonical-missing"]["pages"]), effort=1)
            for tid in per_tpl:
                per_tpl[tid] = [x for x in per_tpl[tid] if x[0] not in ("canonical-missing", "desc-missing")]
        for tid, items in per_tpl.items():
            if not items or tid not in self.tpl:
                continue
            t = self.tpl[tid]
            labels = ", ".join(lbl for _, lbl, _ in items)
            self.add(key=f"template-gap-{tid}", title=f'The "{t.name}" template does not output: {labels}',
                     summary=f"{n(t.page_count, 'page')} {'uses' if t.page_count == 1 else 'use'} this template ({t.pattern}). Editing that one template file fixes {n(len(items), 'issue')} on all of them.",
                     mechanism="When the same element is missing on most pages of one template, the cause is the template file, not the individual pages.",
                     fix_steps=[f"Open the template that renders {t.pattern} (example: {t.sample_url}) and add: {labels}."],
                     evidence=[{"Missing": lbl, "Pages affected": tt["hits"], "Of": tt["total"]} for _, lbl, tt in items],
                     issue_keys=[k for k, _, _ in items], pages_affected=t.page_count, effort=2)

    def shared_images(self):
        alt_src, dim_src = Counter(), Counter()
        for p in self.html:
            seen_a, seen_d = set(), set()
            for i in p["images"]:
                if i.get("alt") is None and i["src"] not in seen_a:
                    alt_src[i["src"]] += 1
                    seen_a.add(i["src"])
                if (not i.get("w") or not i.get("h")) and i["src"] not in seen_d:
                    dim_src[i["src"]] += 1
                    seen_d.add(i["src"])
        shared = sorted({s for s, n in (alt_src + dim_src).items() if s and max(alt_src[s], dim_src[s]) / self.n_html >= 0.5})
        if shared:
            keys = (["img-alt"] if any(alt_src[s] for s in shared) else []) + (["img-dimensions"] if any(dim_src[s] for s in shared) else [])
            self.add(key="shared-image", title="A shared header or footer image is missing alt text or dimensions",
                     summary=f"{n(len(shared), 'image')} (such as the logo) {'appears' if len(shared) == 1 else 'appear'} on more than half of all pages, so every page inherits the problem.",
                     mechanism="Logos and icons are placed once in a shared block, so fixing them once fixes every page.",
                     fix_steps=["Add a descriptive alt (for a logo: the brand name) and width/height attributes in the header or footer template."],
                     evidence=[{"Image": s, "Pages without alt": alt_src[s], "Pages without size": dim_src[s]} for s in shared],
                     issue_keys=keys, pages_affected=max(max(alt_src[s], dim_src[s]) for s in shared), effort=1)

    def near_duplicates(self):
        if not self.has("duplicate-near"):
            return
        pairs = [re.match(r"(.+?)  ~  (.+?) \((\d+)% similar\)", x) for x in self.issues["duplicate-near"]["evidence"].get("pairs", [])]
        rows, diffs = [], Counter()
        for m in filter(None, pairs):
            a, b = self.c.by_url.get(m.group(1)), self.c.by_url.get(m.group(2))
            if not a or not b:
                continue
            ta, tb = set(re.findall(r"\w+", (a["title"] or "").lower())), set(re.findall(r"\w+", (b["title"] or "").lower()))
            slug_words = set(re.findall(r"\w+", (_path(a["url"]) + " " + _path(b["url"])).lower()))
            only = sorted(w for w in (ta ^ tb) if w in slug_words) or sorted(ta ^ tb)
            diffs.update(w for w in (ta ^ tb) if w in slug_words)
            rows.append({"Page A": _path(a["url"]), "Page B": _path(b["url"]), "Similarity": f"{m.group(3)}%", "Words that differ": ", ".join(only) or "(none)"})
        if rows:
            tpls = {self.tpl[self.tpl_of[u]].pattern for u in self.issues["duplicate-near"]["pages"] if self.tpl_of.get(u) in self.tpl}
            self.add(key="near-dup-swap", title="Pages built from one text where only a name is swapped",
                     summary=f"{n(len(self.issues['duplicate-near']['pages']), 'page')} are 95% or more identical" + (f", and differ mainly by: {', '.join(w for w, _ in diffs.most_common(6))}" if diffs else "") + (f". Template: {', '.join(sorted(tpls))}." if tpls else "."),
                     mechanism="One block of copy was reused for several cities, services or products with just the keyword changed. Google treats this as doorway style content and usually indexes only one of them.",
                     fix_steps=["Give each page facts only it can have: local projects, prices, team, reviews, photos, FAQs.", "If you cannot make them different, merge them into one strong page and 301 redirect the rest."],
                     evidence=rows[:20],
                     issue_keys=["duplicate-near"], pages_affected=len(self.issues["duplicate-near"]["pages"]), effort=3, confidence="Likely")

    def exact_duplicates(self):
        """Pages with byte-identical content.

        The weaker sibling duplicate-near already groups under
        near-dup-swap, but duplicate-exact — the stronger signal, same
        check function (checks/onpage) — had no cause and landed in the
        PDF "unexplained" list. The mechanism is different from near
        duplicates, so it is its own cause, not an extra key on
        near-dup-swap: near duplicates are one text with a name swapped
        (doorway risk, fix by differentiating), exact duplicates are
        usually the same page reachable under several URLs with no
        canonical to pick one (fix by picking one URL and redirecting
        or canonicalising the rest). Evidence is the check's groups:
        {"groups": [[url, ...], ...]}.
        """
        if not self.has("duplicate-exact"):
            return
        issue = self.issues["duplicate-exact"]
        groups = (issue.get("evidence") or {}).get("groups") or []
        if not groups:
            groups = [[u] for u in issue["pages"]]
        total = sum(len(g) for g in groups)
        rows = [{"Group": i + 1, "Pages": len(g), "URLs": ", ".join(_path(u) for u in g)}
                for i, g in enumerate(groups[:15])]
        self.add(key="exact-duplicates", title="Pages with identical content",
                 summary=f"{n(total, 'page')} in {n(len(groups), 'group')} have byte-identical content.",
                 mechanism="Exact duplicates are usually the same page reachable under several URLs — parameter, trailing-slash, http/https or www variants — with no canonical tag to pick one, so search engines split ranking signals between the copies and index only one of them. A page copied whole into a second URL reads the same way.",
                 fix_steps=["Pick one URL per group to keep (the shortest, canonical form).",
                            "Point the other copies at it with a 301 redirect, or a canonical tag if the copies must stay live.",
                            "Check the canonical-missing issue for the same URLs: the copies usually come with missing or conflicting canonicals."],
                 evidence=rows, issue_keys=["duplicate-exact"], pages_affected=total, effort=2)

    def depth(self):
        if not self.has("deep-pages"):
            return
        def path_to(u):
            hops, cur = [u], self.c.by_url.get(u)
            while cur and cur.get("found_from") and cur["found_from"] not in hops and len(hops) < 20:
                hops.append(cur["found_from"])
                cur = self.c.by_url.get(cur["found_from"])
            return list(reversed(hops))
        deep = self.issues["deep-pages"]["pages"]
        paths = {u: path_to(u) for u in deep}
        via_pag = [u for u, p in paths.items() if any(re.search(r"[?&]page=|/page/\d+", x) for x in p)]
        rows = [{"Page": _path(u), "Clicks from home": len(p) - 1, "Click path": " > ".join((_path(x) + (("?" + urlsplit(x).query) if urlsplit(x).query else "")) for x in p)} for u, p in list(paths.items())[:20]]
        chained = [u for u, p in paths.items() if len(p) >= 4 and sum(1 for x in p[-3:] if x in deep or self.c.by_url.get(x, {}).get("depth", 0) >= 2) >= 2]
        if via_pag:
            mech = "These pages are only reachable by clicking through paginated lists (page 2, page 3...). Each page of the list adds a click, so older content sinks deeper over time."
            fix = ["Link older posts from topic hub or category pages.", "Show more items per list page, and add related posts links inside articles."]
            title = "Older pages are only reachable through pagination"
        elif chained:
            mech = "Each of these pages is only linked from the previous one (page 1 links to page 2, page 2 to page 3). The chain pushes the last pages far from the homepage."
            fix = ["Link every page in the series from one hub or index page.", "Add the series to the main category page."]
            title = "Pages are linked in a chain, one after another"
        else:
            mech = "These pages have no link from the homepage, menus or category hubs, only from other deep pages."
            fix = ["Add links from the homepage, menus or category hubs to the important ones."]
            title = "Important pages are buried deep in the site"
        self.add(key="deep-cause", title=title, summary=f"{n(len(deep), 'indexable page')} {'needs' if len(deep) == 1 else 'need'} more than 3 clicks from the homepage.", mechanism=mech, fix_steps=fix,
                 evidence=rows, issue_keys=["deep-pages", "weak-inlinks"], pages_affected=len(deep), effort=2)

    def orphans(self):
        if not self.has("orphan-pages"):
            return
        us = self.issues["orphan-pages"]["pages"]
        crawled_sections = {([s for s in _path(p["url"]).split("/") if s] or [""])[0] for p in self.c.pages if p["source"] == "crawl"}
        sec = Counter(([s for s in _path(u).split("/") if s] or [""])[0] for u in us)
        unlinked = [s for s, n in sec.items() if s and s not in crawled_sections and n >= 2]
        self.add(key="orphan-cause", title="Pages exist only in the sitemap, nothing links to them" if not unlinked else f"Whole sections are not linked from anywhere: {', '.join('/' + s + '/' for s in unlinked)}",
                 summary=f"{n(len(us), 'indexable page')} {'is' if len(us) == 1 else 'are'} listed in the sitemap but no crawled page links to {'it' if len(us) == 1 else 'them'}.",
                 mechanism="Pages lose their links when they are removed from menus or category listings, or when landing pages are published without being added to the site structure.",
                 fix_steps=["Decide for each page: link it from a relevant hub or menu, or remove it and drop it from the sitemap if it is obsolete."],
                 evidence=[{"Orphan page": u, "Words": self.c.by_url.get(u, {}).get("word_count"), "Title": self.c.by_url.get(u, {}).get("title")} for u in us[:30]],
                 issue_keys=["orphan-pages"], pages_affected=len(us), effort=2)

    def noindex(self):
        ni = [p for p in self.html if "noindex" in f"{p['meta_robots'] or ''} {p['x_robots'] or ''}".lower()]
        if len(ni) >= 0.8 * self.n_html and len(ni) >= 3:
            src = "X-Robots-Tag header" if all("noindex" in (p["x_robots"] or "").lower() for p in ni) else "robots meta tag"
            self.add(key="sitewide-noindex", title="The whole site is set to noindex",
                     summary=f"{len(ni)} of {self.n_html} pages carry noindex via the {src}. Google will drop the site from search.",
                     mechanism="This almost always means a staging or development setting went live (WordPress: Settings > Reading > \"Discourage search engines\"), or a server header was copied from staging.",
                     fix_steps=["WordPress: untick Settings > Reading > Discourage search engines.", f"Otherwise remove noindex from the {src} in the theme or server config.", "Request reindexing of key pages in Search Console."],
                     evidence=[{"Page": p["url"], "Robots": p["meta_robots"] or p["x_robots"]} for p in ni[:10]], issue_keys=["sitewide-noindex"], pages_affected=len(ni), effort=1)
        if self.has("noindex-in-sitemap"):
            ps = self.issues["noindex-in-sitemap"]["pages"]
            self.add(key="sitemap-includes-noindex", title="The sitemap is not in sync with page settings",
                     summary=f"{n(len(ps), 'page')} marked noindex {'is' if len(ps) == 1 else 'are'} still listed in the sitemap.",
                     mechanism="Either the sitemap is a static file that is not regenerated, or the page was set to noindex by mistake. Google gets two opposite instructions.",
                     fix_steps=["Check each page: should it rank? If yes, remove noindex. If not, exclude it from the sitemap.", "Use a sitemap that is generated automatically from page settings (Yoast and Rank Math do this)."],
                     evidence=[{"Page": u, "Title": self.c.by_url.get(u, {}).get("title")} for u in ps[:20]], issue_keys=["noindex-in-sitemap"], pages_affected=len(ps), effort=1)

    def javascript(self):
        if not self.has("js-content"):
            return
        ps = [self.c.by_url[u] for u in self.issues["js-content"]["pages"] if u in self.c.by_url]
        fw = Counter((p["tech"] or {}).get("framework") for p in ps if (p["tech"] or {}).get("framework"))
        roots = Counter((p["tech"] or {}).get("empty_root") for p in ps if (p["tech"] or {}).get("empty_root"))
        what = (fw.most_common(1)[0][0] + " " if fw else "") + "client side rendering"
        self.add(key="csr", title=f"Content is built in the browser ({what})",
                 summary=f"On {n(len(ps), 'sampled page')} the server sends an almost empty page" + (f' (an empty <div id="{roots.most_common(1)[0][0]}">)' if roots else "") + " and JavaScript fills it in afterwards.",
                 mechanism="Google renders JavaScript in a delayed second pass, and ChatGPT, Claude and Perplexity crawlers do not run JavaScript at all, so they see the empty shell.",
                 fix_steps=["Switch these routes to server side rendering or static generation (Next.js, Nuxt, Astro), or add prerendering for bots.", "At minimum, render the title, H1, main text and links in the server HTML."],
                 evidence=[{"Page": p["url"], "Words in HTML": p["word_count"], "Words after JS": (p["rendered"] or {}).get("words"), "Empty root": (p["tech"] or {}).get("empty_root") or ""} for p in ps],
                 issue_keys=["js-content", "js-links", "js-title"], pages_affected=len(ps), effort=4)

    def speed(self):
        if not self.has("slow-ttfb"):
            return
        by_t = defaultdict(list)
        for p in self.html:
            if p["response_ms"] and p["template_id"] in self.tpl:
                by_t[p["template_id"]].append(p["response_ms"])
        med = {t: sorted(v)[len(v) // 2] for t, v in by_t.items() if v}
        if not med:
            return
        overall = sorted(x for v in by_t.values() for x in v)[sum(len(v) for v in by_t.values()) // 2]
        slow = [t for t, m in med.items() if m > 800 and m >= 2 * overall]
        rows = [{"Template": self.tpl[t].name, "Pattern": self.tpl[t].pattern, "Median response": f"{m} ms", "Pages": len(by_t[t])} for t, m in sorted(med.items(), key=lambda x: -x[1])]
        if slow:
            self.add(key="slow-template", title=f"One template is much slower than the rest: {', '.join(self.tpl[t].pattern for t in slow)}",
                     summary="Server response is slow only on specific templates, so hosting is not the main problem. Something that template does on every request is.",
                     mechanism="Typical causes: page cache excluded for that post type, heavy database queries (related posts, filters, stock checks), or external API calls during rendering.",
                     fix_steps=["Check the page cache rules include this template.", "Profile one URL of this template (Query Monitor on WordPress) to find the slow query or API call."],
                     evidence=rows, issue_keys=["slow-ttfb"], pages_affected=sum(len(by_t[t]) for t in slow), effort=3, confidence="Likely")
        else:
            self.add(key="slow-server", title="The server is slow on every template",
                     summary=f"Median response is {overall} ms across all templates, so the cause is server level.",
                     mechanism="When every template is equally slow, pages are being generated on each request without full page caching, or the hosting plan is underpowered.",
                     fix_steps=["Enable full page caching (server cache or a caching plugin) and put the site behind a CDN.", "If it is still slow when cached, upgrade hosting or PHP version."],
                     evidence=rows, issue_keys=["slow-ttfb"], pages_affected=len(self.html), effort=3, confidence="Likely")

    def sitemap_systems(self):
        if not self.has("sitemap-conflict"):
            return
        ev = self.issues["sitemap-conflict"]["evidence"].get("files", [])
        stale = self.issues.get("sitemap-stale-files")
        # Name the actual generators from the evidence (crawler/engine.py
        # sitemap_generator): never assume WordPress — a Rank Math + Yoast
        # conflict, a Shopify + custom pair, or two unknown systems all used
        # to get a "WordPress core + SEO plugin" explanation.
        known = sorted({f.get("Generator") for f in ev if f.get("Generator") and f.get("Generator") != "Unknown"})
        n_unknown = sum(1 for f in ev if not f.get("Generator") or f.get("Generator") == "Unknown")
        if known and n_unknown:
            names = ", ".join(known) + (" and an unidentified system" if n_unknown == 1 else " and unidentified systems")
            summary = f"The site serves sitemaps from {names} at the same time"
        elif len(known) >= 2:
            names = ", ".join(known[:-1]) + f", and {known[-1]}" if len(known) > 2 else f"{known[0]} and {known[1]}"
            summary = f"The site serves sitemaps from {names} at the same time"
        elif len(known) == 1:
            summary = f"The site serves sitemaps from {known[0]} and a second system at the same time"
        else:
            summary = "The site serves sitemaps from two different systems at the same time"
        summary += ", and one of them still lists old URLs that now redirect or fail." if stale else "."
        if "WordPress core" in known:
            mechanism = ("When an SEO plugin is installed, it normally replaces the WordPress core sitemap. "
                         "If a physical sitemap file was left in the web root from an old install, or the plugin's "
                         "sitemap cache was never rebuilt, both stay live and Google keeps receiving the old URLs.")
        else:
            mechanism = ("Two sitemap systems publish separate sitemaps with different URL lists. The system that is "
                         "no longer maintained keeps listing old URLs, so Google keeps receiving URLs that now "
                         "redirect or fail.")
        plugins = [g for g in known if g in ("Yoast SEO", "Rank Math", "All in One SEO", "SEOPress")]
        fix_steps = ["Delete any physical sitemap.xml, sitemap_index.xml or page-sitemap.xml files in the web root (hosting File Manager)."]
        if plugins:
            fix_steps.append("In the SEO plugin you keep, switch the sitemap module off and on to rebuild its cache.")
        else:
            fix_steps.append("Disable the sitemap in the system you are dropping, so only one system still publishes a sitemap.")
        fix_steps.append("Keep one system. Point robots.txt to it and remove the other submission in Search Console, then resubmit.")
        self.add(key="sitemap-two-systems", title="Two sitemap generators publish conflicting URL lists",
                 summary=summary, mechanism=mechanism, fix_steps=fix_steps,
                 evidence=ev, issue_keys=["sitemap-conflict", "sitemap-stale-files", "sitemap-dirty", "robots-sitemap-wrong", "missing-from-sitemap"],
                 pages_affected=len((stale or {}).get("pages", [])) or 1, effort=1)

    def sitemap_non_content(self):
        """The sitemap index offers template, layout and user sitemaps.

        Not part of sitemap-two-systems: that cause is two generators
        publishing conflicting URL lists. Here there is one sitemap
        index, but it lists builder internals (template and layout
        parts) and author/user sitemaps alongside the real content
        sitemaps, so crawl budget goes to pages that should never
        rank — and the user sitemap exposes author accounts.
        """
        if not self.has("sitemap-template-user"):
            return
        issue = self.issues["sitemap-template-user"]
        ev = issue.get("evidence") or {}
        kinds = sorted(set(ev.values()))
        self.add(key="sitemap-non-content", title="The sitemap offers template, layout and user sitemaps, not content pages",
                 summary=f"{n(len(ev), 'sitemap entry', 'sitemap entries')} in the sitemap index {'is' if len(ev) == 1 else 'are'} not content sitemaps ({', '.join(kinds)}).",
                 mechanism="Template and layout parts are builder internals, not pages to rank, and every one spends crawl budget that should go to real posts and pages. User and author sitemaps also expose the site's author accounts, which attackers use to target logins.",
                 fix_steps=["Exclude template, layout-part and user/author sitemaps from the sitemap (SEO plugin sitemap settings: exclude the template / template-part post types and the users / authors sitemap).",
                            "Resubmit the clean sitemap in Search Console and check the old entries return 404."],
                 evidence=[{"Sitemap entry": u, "Kind": kind} for u, kind in sorted(ev.items())[:25]],
                 issue_keys=["sitemap-template-user"], pages_affected=len(issue["pages"]), effort=1)

    def navigation(self):
        """The main menu itself points at the wrong places.

        A dead 4xx menu target is already explained by
        broken-sitewide-link (via broken-internal), so this cause only
        takes the menu targets broken-internal never sees: persistent
        5xx / timeouts and bot-blocked pages. duplicate-nav-paths has
        no other cause: two menu entries for one section split ranking
        signals between two paths.
        """
        keys, rows = [], []
        if self.has("menu-broken-link"):
            ev = self.issues["menu-broken-link"].get("evidence") or {}
            uncovered = [t for t in ev.get("targets", [])
                         if not (t.get("state") or "").startswith("HTTP 4")]
            if uncovered:
                keys.append("menu-broken-link")
                for t in uncovered[:5]:
                    rows.append({"Problem": "Menu link target errors or is blocked",
                                 "Menu item": t.get("label") or t.get("url"),
                                 "Target": t.get("url"), "State": t.get("state"),
                                 "Pages with this link": t.get("pages_with_link")})
        if self.has("duplicate-nav-paths"):
            keys.append("duplicate-nav-paths")
            ev = self.issues["duplicate-nav-paths"].get("evidence") or {}
            for pr in (ev.get("pairs") or [])[:5]:
                a, b = pr.get("a") or {}, pr.get("b") or {}
                rows.append({"Problem": "Two menu paths for one section",
                             "Section": pr.get("section"),
                             "Path A": a.get("url"), "Path B": b.get("url")})
        if not keys:
            return
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        self.add(key="navigation-wrong", title="The main menu points at pages that error, or at two paths for one section",
                 summary="; ".join(self.issues[k].get("title") or k for k in keys),
                 mechanism="The menu is shared chrome, so a bad menu item is on every page: every visitor who clicks it hits a dead end, and crawlers meet the same error from every page. Two menu paths for one section are the same kind of menu mistake — visitors and crawlers meet two URLs for the same thing and ranking signals split between them.",
                 fix_steps=["Fix the page itself (server error, missing page, firewall rule) or point the menu item at the live URL. Do not just remove the menu item: the section it named still needs a way in.",
                            "For duplicate paths, pick one path per section and redirect the other to it, then update the menu so every item points at the chosen path."],
                 evidence=rows[:15], issue_keys=keys, pages_affected=len(pages), effort=1)

    def contact_integrity(self):
        keys = [k for k in ("foreign-emails", "phone-invalid", "whatsapp-mismatch", "multi-number-routing", "phone-area-code-city") if self.has(k)]
        if not keys:
            return
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        rows = []
        for k in keys:
            ev = self.issues[k].get("evidence") or {}
            for row in (ev.get("emails") or ev.get("phones") or ev.get("numbers") or [])[:5]:
                rows.append({"Problem": self.issues[k].get("title") or k, **{kk: vv for kk, vv in row.items() if kk != "Pages"}})
        self.add(key="contact-integrity", title="Contact details on the site are wrong or belong to someone else",
                 summary=f"{n(len(keys), 'contact problem')} on {n(len(pages), 'page')}: " + "; ".join(self.issues[k].get("title") or k for k in keys) + ".",
                 mechanism="Contact details are usually copied once into a shared footer or contact block, so one wrong number or one copied email spreads to every page. Competitor addresses arrive with a bought template, copied sample content or a supplier's text.",
                 fix_steps=["Ask the business for the one true phone number and email, and check them against the Google Business Profile and the phone bill.",
                            "Replace the wrong details in the header, footer, contact page and LocalBusiness schema, and set the WhatsApp link to the real number.",
                            "Check the inbox of any wrong address for enquiries sent there by mistake."],
                 evidence=rows[:15], issue_keys=keys, pages_affected=len(pages), effort=1)

    def broken_images(self):
        if not self.has("img-broken"):
            return
        issue = self.issues["img-broken"]
        ev = issue.get("evidence") or {}
        rows = ev.get("images", [])
        # Unchecked images (hosts never answered inside the probe budget)
        # count here too: otherwise an all-unchecked img-broken issue
        # would summarise as "0 images".
        broken = ev.get("broken", len(rows)) + ev.get("unchecked", 0)
        self.add(key="broken-images", title="Images fail to load",
                 summary=f"{n(broken, 'image')} on the site {'returns an error or does' if broken == 1 else 'return an error or do'} not load at all.",
                 mechanism="Image files are usually lost when media is deleted during a migration or a redesign, or when a page is copied from another site and keeps the old image paths.",
                 fix_steps=["Re-upload the missing files to the same paths, or update the image URLs to files that exist.",
                            "Check the media library for files deleted by mistake, and search the database for the old paths."],
                 evidence=rows[:25], issue_keys=["img-broken"], pages_affected=len(issue["pages"]), effort=2)

    def exposed_files(self):
        """Sensitive files that are actually reachable on the site.

        The exposed-file check reuses one issue key for two very
        different findings (round 35): Confirmed when a sensitive
        file was actually found, Likely when paths could not be
        checked because the server did not answer inside the probe
        budget. Only the Confirmed finding is an exposure: a host
        that merely did not answer is not a confirmed leak, so a
        Likely issue must never create this cause or appear in its
        evidence. A Confirmed issue can still carry unchecked rows
        in its evidence (partial cut-off), so only the rows the
        probe actually found count — the unchecked rows are dropped,
        not named.

        The gate is the evidence, not the issue's confidence label
        (round 39): confidence is a free string (Ctx.add defaults
        it to "Confirmed", _probe_exposed writes "Confirmed" or
        "Likely"), so a renamed label must not be able to suppress
        a cause the evidence itself proves. A Likely issue carries
        no "HTTP 200" rows by construction, so it still produces
        no cause.
        """
        if not self.has("exposed-file"):
            return
        issue = self.issues["exposed-file"]
        ev = issue.get("evidence") or {}
        found = [r for r in (ev.get("files") or [])
                 if (r.get("Found") or "").startswith("HTTP 200")]
        if not found:
            return
        paths = [r.get("Path") or _path(r.get("URL") or "") for r in found]
        self.add(key="exposed-files", title="Sensitive files are publicly reachable",
                 summary=f"{n(len(found), 'sensitive file is', 'sensitive files are')} publicly reachable: {', '.join(paths)}.",
                 mechanism="These files were left inside the web root (or the server was never told to deny them), so anyone who guesses the path can read them. An exposed .env leaks database and API credentials, .git/HEAD lets an attacker reconstruct the repository, and wp-config.php leaks database credentials.",
                 fix_steps=["Remove these files from the web root (or move them outside it) and block the paths in the server or CDN config, for example deny access to hidden files and to wp-config.php.",
                            "Then rotate every credential that was in an exposed file — database passwords, API keys and salts — because they must be treated as leaked.",
                            "Re-crawl to confirm the exposed-file issue is gone."],
                 evidence=[{"Path": p, "URL": r.get("URL"), "Found": r.get("Found")} for p, r in zip(paths, found)][:25],
                 issue_keys=["exposed-file"], pages_affected=len(found), effort=1)

    def template_chrome(self):
        keys = [k for k in ("duplicate-footer", "hidden-footer", "hidden-content", "hidden-headings") if self.has(k)]
        if not keys:
            return
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        rows = []
        for k in keys:
            ev = self.issues[k].get("evidence") or {}
            for row in (ev.get("pages") or ev.get("footers") or ev.get("blocks") or ev.get("headings") or [])[:5]:
                rows.append({"Problem": self.issues[k].get("title") or k, **{kk: vv for kk, vv in row.items() if kk != "Pages"}})
        self.add(key="template-chrome", title="The template renders duplicate or hidden footers and content",
                 summary=f"{n(len(keys), 'template problem')} on {n(len(pages), 'page')}: " + "; ".join(self.issues[k].get("title") or k for k in keys) + ".",
                 mechanism="Footers come from a shared template, so a second footer or a hidden one repeats on every page that uses the template. A hidden footer usually means the theme footer and the page builder footer are both active and one was hidden instead of removed.",
                 fix_steps=["Decide which footer is the real one and delete the other from the template, not just hide it.",
                            "Remove the hiding style or attribute from any content that should be visible.",
                            "Re-crawl and check the duplicate-footer and hidden-footer issues are gone."],
                 evidence=rows[:15], issue_keys=keys, pages_affected=len(pages), effort=1)

    def nap_consistency(self):
        keys = [k for k in ("nap-name-mismatch", "nap-address-mismatch", "nap-phone-mismatch",
                            "nap-hours-mismatch", "nap-website-mismatch") if self.has(k)]
        if not keys:
            return
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        rows = []
        for k in keys:
            ev = self.issues[k].get("evidence") or {}
            rows.append({"Problem": self.issues[k].get("title") or k,
                         "Site": ev.get("Site", ""), "Google": ev.get("Google", ""),
                         "Source": ev.get("Source", "")})
        self.add(key="nap-inconsistent", title="The website's business details do not match Google",
                 summary=f"{n(len(keys), 'detail')} on the site disagrees with the business's Google listing: " + "; ".join(self.issues[k].get("title") or k for k in keys) + ".",
                 mechanism="Google matches a business across the web by its exact name, address and phone (NAP). When the site spells any of them differently from the Google Business Profile, search engines read them as two different businesses, and the listing loses trust and local ranking.",
                 fix_steps=["Open the Google Business Profile and check which side is right — the site or the listing.",
                            "Use the exact name, address and phone from the Profile everywhere: header, footer, contact page and LocalBusiness schema.",
                            "If the Profile is wrong, correct it there too, then re-crawl and check the NAP issues are gone."],
                 evidence=rows[:15], issue_keys=keys, pages_affected=len(pages), effort=1)

    def entity_confusion(self):
        """The site disagrees with itself about its own identity.

        A new cause, not part of nap-inconsistent: the nap-*-mismatch
        issues compare the site against its Google listing, but
        entity-confusion needs no listing at all — the site presents
        two or more business names, addresses or phone numbers on its
        own pages. Its fix ("pick one canonical variant") is
        different from the nap fix ("use the exact details from the
        Google Business Profile"), so merging them would give wrong
        advice for one side or the other.

        review-badge-wrong-business belongs here too: the badges link
        the site to a different business's Google Maps listing, so
        the site endorses an identity that is not its own — again a
        within-site identity problem, judged against the business the
        site itself presents, not against a Google listing.
        """
        keys = [k for k in ("entity-confusion", "review-badge-wrong-business") if self.has(k)]
        if not keys:
            return
        rows = []
        fix_steps = ["Pick one canonical business name, address, phone number and email domain and use exactly those everywhere: header, footer, contact page and LocalBusiness schema.",
                     "Then re-crawl to confirm the other variants are gone."]
        mechanism = ("Search engines match a business across the web by one consistent name, address and phone. "
                     "When the site itself spells its own business differently in different places, search engines — "
                     "and visitors — cannot tell which variant is the real one, and the business's identity is split "
                     "across its variants. This is not a mismatch with Google: the site disagrees with itself, so "
                     "correcting the Google listing alone would not fix it.")
        if self.has("entity-confusion"):
            ev = self.issues["entity-confusion"].get("evidence") or {}
            rows += [{"Business detail": label, "Variants on the site": variants}
                     for label, variants in ev.items()]
        if self.has("review-badge-wrong-business"):
            ev = self.issues["review-badge-wrong-business"].get("evidence") or {}
            if ev.get("Linked business"):
                rows.append({"Business detail": "Review badges link to", "Variants on the site": ev["Linked business"]})
            mechanism += (" Review badges that link to another business's Google Maps listing make it worse: "
                          "visitors who click a star-rating badge expecting this business land on another "
                          "business's reviews, and search engines see the site endorsing a listing that is not its own.")
            fix_steps.append("Point every review badge at the business's own Google Business Profile listing, and use one accurate review count everywhere the badge appears.")
        if len(keys) == 1:
            summary = self.issues[keys[0]].get("title") or "The site uses different business names, addresses or phone numbers in different places."
        else:
            summary = "; ".join(self.issues[k].get("title") or k for k in keys)
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        self.add(key="entity-inconsistent", title="The site presents the business in more than one way",
                 summary=summary, mechanism=mechanism, fix_steps=fix_steps,
                 evidence=rows, issue_keys=keys, pages_affected=len(pages), effort=1)

    def content_freshness(self):
        """Pages not updated in 6+ months and a blog that stopped publishing.

        Both keys come from checks/content_freshness.py (B-N29 +
        B-N50, round 20) and share one cause: nobody is maintaining
        the content. A stale page is a page-level symptom and a
        stalled blog is a site-level one, but the fix is the same
        work — refresh what still matters, drop what does not, and
        restart publishing — so they group together instead of
        standing as two separate findings.
        """
        keys = [k for k in ("stale-last-modified", "no-recent-posts") if self.has(k)]
        if not keys:
            return
        pages = {u for k in keys for u in self.issues[k]["pages"]}
        rows = []
        if self.has("stale-last-modified"):
            ev = self.issues["stale-last-modified"].get("evidence") or {}
            for s in (ev.get("pages") or [])[:5]:
                rows.append({"Problem": "Page not updated in 6+ months",
                             "Page": s.get("url"), "Last updated": s.get("last_modified"),
                             "Months stale": s.get("months_stale")})
        if self.has("no-recent-posts"):
            ev = self.issues["no-recent-posts"].get("evidence") or {}
            rows.append({"Problem": "No new posts in 5+ months",
                         "Page": ev.get("newest_post"), "Last updated": ev.get("published"),
                         "Months stale": ev.get("months_ago")})
        # no-recent-posts is site level and carries no pages, so the
        # affected count falls back to the dated posts it counted.
        affected = len(pages)
        if not affected and self.has("no-recent-posts"):
            affected = (self.issues["no-recent-posts"].get("evidence") or {}).get("dated_posts") or 1
        titles = "; ".join(self.issues[k].get("title") or k for k in keys)
        summary = f"{n(len(keys), 'freshness problem')} on {n(affected, 'page')}: {titles}" if pages else titles
        self.add(key="content-stale", title="Content has gone stale: pages not updated and no new posts",
                 summary=summary,
                 mechanism="Pages that sit untouched for months drift out of date — facts, prices and examples go wrong — and readers and search engines trust them less. A blog that stops publishing reads as an inactive site, and the older posts keep ageing. Both are the same maintenance gap, not two separate problems.",
                 fix_steps=["Review each stale page: refresh the content and republish the ones that still matter, or add noindex to the ones that no longer deserve to rank. Start with the pages that still get traffic.",
                            "Restart publishing at a steady cadence (two quality posts a month is enough for most small sites) and refresh the oldest high-traffic posts while you are at it.",
                            "Re-crawl and check the stale-last-modified and no-recent-posts issues are gone."],
                 evidence=rows[:15], issue_keys=keys, pages_affected=affected, effort=2)

    def run(self):
        for step in (self.sitemap_systems, self.sitemap_non_content, self.navigation, self.broken_links, self.contact_integrity, self.broken_images, self.exposed_files, self.template_chrome, self.nap_consistency, self.entity_confusion, self.redirects, self.redirect_loops, self.duplicates, self.exact_duplicates, self.template_gaps, self.shared_images,
                     self.near_duplicates, self.content_freshness, self.depth, self.orphans, self.noindex, self.javascript, self.speed):
            step()
        self.causes.sort(key=lambda c: -c["rank"])
        return self.causes


def find_root_causes(ctx, issues) -> list[dict]:
    return Engine(ctx, issues).run()

"""Search Console based checks: cannibalization, page 2 queries, real index status."""
from collections import defaultdict

from checks.context import Ctx
from scoring.priority import normalize_url


def run(c: Ctx):
    g = c.gsc
    if not g:
        return
    rows = g.get("rows", [])
    by_norm = {normalize_url(u): u for u in c.by_url}
    if rows:
        by_q = defaultdict(list)
        for r in rows:
            by_q[r["query"]].append(r)
        cannibal = []
        for q, rs in by_q.items():
            total = sum(r["impressions"] for r in rs)
            comp = [r for r in rs if r["impressions"] >= 10 and r["impressions"] / total >= 0.2 and r["position"] <= 30]
            if total >= 50 and len(comp) >= 2:
                cannibal.append({"query": q, "impressions": total, "pages": [{"page": r["page"], "impressions": r["impressions"], "position": round(r["position"], 1), "clicks": r["clicks"]} for r in comp]})
        cannibal.sort(key=lambda x: -x["impressions"])
        if cannibal:
            c.add(key="cannibalization", module="On-page", title=f"{len(cannibal)} queries where 2 or more of your pages compete", impact=3, effort=3, source="Google Search Console",
                  detail="Each query sends meaningful impressions to several of your URLs, so they split signals.",
                  fix="Choose one target page per query, merge or re-focus the others, and point internal links with that anchor to the target.",
                  pages=list(dict.fromkeys(p["page"] for x in cannibal for p in x["pages"])), evidence={"queries": cannibal[:25]})
        striking = sorted([r for r in rows if 10.5 <= r["position"] <= 20.5 and r["impressions"] >= 50], key=lambda r: -r["impressions"])
        if striking:
            c.add(key="striking-distance", module="Opportunity", title=f"{len(striking)} queries ranking on page 2 (positions 11 to 20)", impact=3, effort=2, source="Google Search Console",
                  detail="These already have impressions. Moving them to page 1 is usually the fastest traffic gain.",
                  fix="Put the query in the title and H1, answer it in a section, and add internal links with that anchor.",
                  pages=list(dict.fromkeys(r["page"] for r in striking)),
                  evidence={"queries": [{"query": r["query"], "page": r["page"], "position": round(r["position"], 1), "impressions": r["impressions"]} for r in striking[:30]]})
        clicks = defaultdict(float)
        for r in rows:
            clicks[normalize_url(r["page"])] += r["clicks"]
        lost = [(by_norm[u], n) for u, n in clicks.items() if n > 0 and u in by_norm and not c.by_url[by_norm[u]]["indexable"]]
        if lost:
            c.add(key="traffic-nonindexable", module="Indexability", title=f"{len(lost)} pages with Google clicks are now non-indexable", impact=5, effort=1,
                  source="Crawler + Google Search Console", detail="These URLs got clicks in the last 90 days but now carry noindex, a foreign canonical, a redirect or an error.",
                  fix="Check each one now and revert the change if it was not intended.", pages=[u for u, _ in lost],
                  evidence={u: f"{int(n)} clicks, now: {c.by_url[u]['index_reason']}" for u, n in lost[:20]})
    ins = g.get("inspections", [])
    not_idx = []
    for i in ins:
        u = by_norm.get(normalize_url(i["url"]))
        if i.get("verdict") and i["verdict"] != "PASS" and u and c.by_url[u]["indexable"]:
            not_idx.append((u, i))
    if not_idx:
        c.add(key="gsc-not-indexed", module="Indexability", title=f"{len(not_idx)} important indexable pages are not in Google's index", impact=4, effort=3,
              source="GSC URL Inspection API", detail="Google reports these as not indexed even though the page allows indexing.",
              fix='"Crawled, currently not indexed" usually means low perceived value: improve content and internal links. "Discovered, currently not indexed" usually means weak links or crawl budget.',
              pages=[u for u, _ in not_idx], evidence={u: i.get("coverage_state") for u, i in not_idx})
    mism = [i for i in ins if i.get("google_canonical") and i.get("user_canonical") and i["google_canonical"] != i["user_canonical"]]
    if mism:
        c.add(key="gsc-canonical", module="Indexability", title=f"Google chose a different canonical on {len(mism)} pages", impact=3, effort=3, source="GSC URL Inspection API",
              detail="Google ignored your canonical and picked another URL.", fix="Make the page clearly unique and align internal links and sitemap with your canonical.",
              pages=[i["url"] for i in mism], evidence={i["url"]: f"you: {i['user_canonical']} / Google: {i['google_canonical']}" for i in mism})

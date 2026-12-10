"""Group pages into templates by URL pattern and HTML structure."""
from urllib.parse import urlsplit

from sqlalchemy import delete, select, update

from db.models import Page, Template, INTERNAL_PAGE_SOURCES


def build_templates(s, crawl_id: int):
    pages = s.execute(select(Page.id, Page.url, Page.struct_sig).where(
        Page.crawl_id == crawl_id, Page.status == 200, Page.content_type.ilike("%html%"), Page.source.in_(INTERNAL_PAGE_SOURCES))).all()
    groups: dict[str, dict] = {}
    for pid, url, sig in pages:
        segs = [x for x in urlsplit(url).path.split("/") if x]
        if not segs:
            pattern, name = "/", "Homepage"
        elif len(segs) == 1:
            pattern, name = f"/*#{sig}", "Top level pages"
        else:
            pattern, name = f"/{segs[0]}/" + "*/" * (len(segs) - 2) + "*", f"/{segs[0]}/ pages"
        g = groups.setdefault(pattern, {"name": name, "pattern": pattern, "ids": [], "sample": url})
        g["ids"].append(pid)
    small = [g for g in groups.values() if g["pattern"].startswith("/*#") and len(g["ids"]) < 2]
    if len(small) > 1:
        for g in small:
            groups.pop(g["pattern"])
        groups["/*"] = {"name": "Top level pages (mixed layouts)", "pattern": "/*", "ids": [i for g in small for i in g["ids"]], "sample": small[0]["sample"]}
    # Readable names for top level layout groups: "Top level pages like /about".
    # The pattern stays /*#<struct_sig>: it is the identity of the layout
    # group (shown in the dashboard Pattern column), so two different layouts
    # must not collapse to the same pattern "/*" in the DB. Only the name is
    # the display label; consumers that print a human label use the name.
    for g in groups.values():
        if g["pattern"].startswith("/*#"):
            g["name"] = f"Top level pages like {urlsplit(g['sample']).path}"
    s.execute(delete(Template).where(Template.crawl_id == crawl_id))
    for g in groups.values():
        t = Template(crawl_id=crawl_id, name=g["name"], pattern=g["pattern"], page_count=len(g["ids"]), sample_url=g["sample"])
        s.add(t)
        s.flush()
        s.execute(update(Page).where(Page.id.in_(g["ids"])).values(template_id=t.id))

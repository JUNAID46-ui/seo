"""Template rollup, priority score, categories and site health.

Priority Score = (Impact x Pages Affected Weight x Page Importance) / Effort
"""
import math
import re

CATEGORY_ORDER = {"Critical": 0, "Quick win": 1, "Strategic": 2, "Nice to have": 3}
WEIGHT = {5: 25, 4: 12, 3: 6, 2: 2.5, 1: 1}
_ONE = {"pages": "page", "URLs": "URL", "chains": "chain", "pairs": "pair", "links": "link", "images": "image",
        "queries": "query", "loops": "loop", "canonicals": "canonical", "titles": "title"}
_VERB = {"have": "has", "are": "is", "share": "shares", "return": "returns", "get": "gets", "point": "points", "compete": "competes"}


def normalize_url(url: str) -> str:
    """Match key for a URL: the URL with trailing slashes stripped.

    GSC reports a page as …/page/ while the crawler stores …/page (and
    vice versa), so both sides compare on this form. Only the trailing
    slash is normalized — scheme, host, path case, query and fragment
    still have to match exactly.
    """
    return url.rstrip("/") if url else url


def singular(title: str) -> str:
    """'1 pages have no H1' -> '1 page has no H1'."""
    m = re.match(r"^1 ((?:[\w/]+ ){0,2}?)(pages|URLs|chains|pairs|links|images|queries|loops|canonicals|titles)\b(.*)$", title)
    if not m:
        return title
    rest = re.sub(r"^( \(.*?\))? (have|are|share|return|get|point|compete)\b", lambda x: f"{x.group(1) or ''} {_VERB[x.group(2)]}", m.group(3))
    return f"1 {m.group(1)}{_ONE[m.group(2)]}{rest}"


def severity(impact: int) -> str:
    return "critical" if impact >= 5 else "high" if impact >= 4 else "medium" if impact >= 3 else "low"


def category(impact: int, effort: int) -> str:
    if impact >= 5:
        return "Critical"
    if impact >= 3 and effort <= 2:
        return "Quick win"
    if impact >= 3:
        return "Strategic"
    return "Nice to have"


def score(issues: list[dict], ctx) -> list[dict]:
    clicks: dict[str, float] = {}
    for r in (ctx.gsc or {}).get("rows", []):
        key = normalize_url(r["page"])
        clicks[key] = clicks.get(key, 0) + r["clicks"]
    max_clicks = max([1, *clicks.values()])

    def importance(url):
        p = ctx.by_url.get(url) or {}
        base = 3 if p.get("depth") == 0 else 2 if p.get("depth") == 1 else 1
        return round(base + 2 * clicks.get(normalize_url(url), 0) / max_clicks, 2)

    page_tpl = {p["url"]: p["template_id"] for p in ctx.pages}
    tpl = {t.id: t for t in ctx.templates}
    total = max(1, sum(1 for p in ctx.pages if p["source"] == "crawl"))
    for i in issues:
        i["title"] = singular(i["title"])
        hits: dict[int, int] = {}
        for u in i["pages"]:
            t = page_tpl.get(u)
            if t:
                hits[t] = hits.get(t, 0) + 1
        all_t = sorted(({"id": t, "name": tpl[t].name, "pattern": tpl[t].pattern, "hits": n, "total": tpl[t].page_count} for t, n in hits.items() if t in tpl), key=lambda x: -x["hits"])
        i["templates"] = {"all": all_t, "fix": [t for t in all_t if t["total"] >= 3 and t["hits"] / t["total"] >= 0.6]}
        n = len(i["pages"])
        imp = max(importance(u) for u in i["pages"][:500]) if n else 2
        pages_weight = 1 + math.log10(n) if n else 1 + math.log10(total)
        i["priority"] = round(i["impact"] * pages_weight * imp / i["effort"], 1)
        i["severity"] = severity(i["impact"])
        i["category"] = category(i["impact"], i["effort"])
    issues.sort(key=lambda i: (CATEGORY_ORDER[i["category"]], -i["priority"]))
    return issues


def health(issues: list[dict], total_pages: int) -> int:
    cost = 0.0
    for i in issues:
        if (i["module"] or "").strip().lower() == "opportunity":
            continue
        share = min(1, len(i["pages"]) / max(1, total_pages)) if i["pages"] else 1
        cost += WEIGHT[i["impact"]] * (0.5 + 0.5 * share) * (0.4 if (i["confidence"] or "").strip().lower() == "needs manual check" else 1)
    return max(0, round(100 - cost))

"""Google PageSpeed Insights API v5: CrUX field data (real users) and Lighthouse lab data."""
import httpx

from config import settings

CRUX = {
    "LARGEST_CONTENTFUL_PAINT_MS": ("LCP", "ms", 2500, 4000, 1),
    "INTERACTION_TO_NEXT_PAINT": ("INP", "ms", 200, 500, 1),
    "CUMULATIVE_LAYOUT_SHIFT_SCORE": ("CLS", "", 0.1, 0.25, 100),
    "FIRST_CONTENTFUL_PAINT_MS": ("FCP", "ms", 1800, 3000, 1),
    "EXPERIMENTAL_TIME_TO_FIRST_BYTE": ("TTFB", "ms", 800, 1800, 1),
}


def parse_crux(le: dict | None) -> dict | None:
    if not le or not le.get("metrics"):
        return None
    metrics = []
    for key, (name, unit, good, poor, scale) in CRUX.items():
        m = le["metrics"].get(key)
        if m:
            metrics.append({"metric": name, "p75": m["percentile"] / scale, "unit": unit, "category": m.get("category"), "good": good, "poor": poor})
    return {"overall": le.get("overall_category"), "origin_fallback": bool(le.get("origin_fallback")), "metrics": metrics}


def summarize_lab(lhr: dict | None) -> dict | None:
    if not lhr:
        return None
    audits = lhr.get("audits", {})
    perf = lhr["categories"]["performance"]
    metrics = []
    for ref in perf["auditRefs"]:
        if ref.get("weight"):
            a = audits[ref["id"]]
            metrics.append({"id": ref["id"], "title": a["title"], "value": a.get("displayValue"), "score": a.get("score"),
                            "weight": ref["weight"], "points_lost": round(ref["weight"] * (1 - (a.get("score") or 0)), 1)})
    opps = []
    for a in audits.values():
        d = a.get("details") or {}
        saving = d.get("overallSavingsMs") or (a.get("metricSavings") or {}).get("LCP") or 0
        if a.get("score") is not None and a["score"] < 0.9 and (saving or d.get("overallSavingsBytes")):
            opps.append({"id": a["id"], "title": a["title"], "savings_ms": saving, "savings_bytes": d.get("overallSavingsBytes") or 0, "display": a.get("displayValue", "")})
    opps.sort(key=lambda o: (-o["savings_ms"], -o["savings_bytes"]))
    lcp = audits.get("largest-contentful-paint-element", {}).get("details", {}).get("items", [{}])
    lcp_el = ""
    try:
        lcp_el = lcp[0]["items"][0]["node"]["snippet"]
    except (KeyError, IndexError, TypeError):
        pass
    return {"score": round((perf.get("score") or 0) * 100), "metrics": metrics, "opportunities": opps[:10], "lcp_element": lcp_el}


def pagespeed(url: str, strategy: str = "mobile", key: str | None = None) -> dict:
    params = {"url": url, "strategy": strategy, "category": "performance"}
    if key or settings.psi_api_key:
        params["key"] = key or settings.psi_api_key
    r = httpx.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed", params=params, timeout=120)
    d = r.json()
    if r.status_code != 200:
        raise RuntimeError(d.get("error", {}).get("message", f"PageSpeed API {r.status_code}"))
    return {"url": url, "strategy": strategy, "field": parse_crux(d.get("loadingExperience")),
            "origin_field": parse_crux(d.get("originLoadingExperience")), "lab": summarize_lab(d.get("lighthouseResult"))}

"""File outputs for the linking CLI: CSV files plus a standalone HTML report.

Everything is written to a new output directory; no existing file is
touched. The HTML report is self-contained (inline CSS, no external
assets) so Johna can open it without any dashboard change.
"""
import csv
import html
import json
from pathlib import Path


def _csv_safe(value):
    """Neutralise CSV formula injection. Page titles, anchors and URLs
    come from crawled (attacker-influenced) content; a cell starting
    with =, +, -, @, tab or CR opens as a formula in Excel/Sheets.
    Prefix such string cells with a single quote. Numeric values pass
    through untouched so scores stay numeric."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _rows_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: _csv_safe(r.get(k, "")) for k in fieldnames})
    return path


def write_csvs(result, outdir):
    """Write the five CSV files. Returns {name: path}."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    files["classifications"] = _rows_csv(
        out / "classifications.csv",
        ["url", "classification", "reason_code", "evidence"],
        [{**c, "evidence": json.dumps(c["evidence"], ensure_ascii=False)} for c in result["classifications"]])
    files["recommendations"] = _rows_csv(
        out / "recommendations.csv",
        ["source_url", "target_url", "score", "similarity", "shared_terms",
         "suggested_anchor", "anchor_source", "reason", "target_inlinks", "components"],
        [{**r, "shared_terms": "; ".join(r["shared_terms"]),
          "components": json.dumps(r["components"], ensure_ascii=False)} for r in result["recommendations"]])
    files["redirects"] = _rows_csv(
        out / "redirects.csv",
        ["source_url", "target_url", "code", "reason", "evidence"],
        [{**r, "evidence": json.dumps(r["evidence"], ensure_ascii=False)} for r in result["redirects"]])
    files["cannibalization"] = _rows_csv(
        out / "cannibalization.csv",
        ["group_id", "source", "confidence", "shared_keyword", "winner_url",
         "winner_reason", "urls", "losers", "recommendation"],
        [{**g, "urls": "; ".join(g["urls"]),
          "losers": "; ".join(f"{l['url']} ({l['action']})" for l in g["losers"])}
         for g in result["cannibalization"]["groups"]])
    files["clusters"] = _rows_csv(
        out / "clusters.csv",
        ["cluster_id", "label", "urls", "top_terms"],
        [{**c, "urls": "; ".join(c["urls"]), "top_terms": "; ".join(c["top_terms"])}
         for c in result["clusters"]])
    return files


def _esc(value):
    return html.escape("" if value is None else str(value))


def _table(headers, rows):
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def write_html(result, outdir):
    """Write linking-report.html. Returns the path."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    s = result["summary"]
    can = result["cannibalization"]
    parts = ["""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">"""
             """<title>Linking report</title><style>"""
             """body{font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#111}"""
             """table{border-collapse:collapse;width:100%;margin:1rem 0}th,td{border:1px solid #ccc;padding:.4rem;text-align:left;font-size:.9rem;vertical-align:top}"""
             """th{background:#f0f0f0}pre{background:#f6f6f6;padding:1rem;overflow:auto}h2{margin-top:2rem}"""
             """.pill{display:inline-block;padding:.1rem .5rem;border:1px solid #999;border-radius:1rem;font-size:.8rem}"""
             """</style></head><body>"""]
    parts.append(f"<h1>Linking report: crawl {s['crawl_id']}</h1>")
    parts.append(f"<p>Local analysis only, no AI key, no re-crawl. Pages: {s['total_pages']}, "
                 f"valid: {s['valid_pages']}, classifications: {json.dumps(s['classifications'])}, "
                 f"clusters: {s['clusters']}, recommendations: {s['total_recommendations']}, "
                 f"redirects: {s['redirects_total']} ({s['redirects_301']} x 301, {s['redirects_302']} x 302), "
                 f"cannibalization groups: {s['cannibalization_groups']} "
                 f"({s['cannibalization_gsc_groups']} GSC-confirmed, {s['cannibalization_crawl_groups']} crawl-only).</p>")
    if s["orphan_pages"]:
        parts.append("<h2>Orphan pages (valid, no internal links)</h2>")
        parts.append("<ul>" + "".join(f"<li>{_esc(u)}</li>" for u in s["orphan_pages"]) + "</ul>")
    parts.append("<h2>URL classifications</h2>")
    parts.append(_table(["URL", "Classification", "Reason", "Evidence"],
                        [[c["url"], c["classification"], c["reason_code"],
                          json.dumps(c["evidence"], ensure_ascii=False)[:300]] for c in result["classifications"]]))
    parts.append("<h2>Similarity clusters (valid URLs only)</h2>")
    parts.append(_table(["Cluster", "Label", "URLs", "Top terms"],
                        [[c["cluster_id"], c["label"], ", ".join(c["urls"]), ", ".join(c["top_terms"])]
                         for c in result["clusters"]]))
    parts.append("<h2>Internal link recommendations</h2>")
    parts.append(_table(["Source", "Target", "Score", "Similarity %", "Anchor", "Anchor source", "Reason", "Target inlinks"],
                        [[r["source_url"], r["target_url"], r["score"], r["similarity"], r["suggested_anchor"],
                          r["anchor_source"], r["reason"], r["target_inlinks"]] for r in result["recommendations"]]))
    if s["pages_with_no_recommendations"]:
        parts.append("<h2>Pages with no recommendations</h2>")
        parts.append(_table(["URL", "Why"],
                            [[u, w] for u, w in s["pages_with_no_recommendations"].items()]))
    parts.append("<h2>Redirect recommendations</h2>")
    parts.append(_table(["Source", "Target", "Code", "Reason"],
                        [[r["source_url"], r["target_url"], r["code"], r["reason"]] for r in result["redirects"]]))
    parts.append("<h2>Cannibalization groups</h2>")
    if not can["groups"]:
        parts.append("<p>None found.</p>")
    for g in can["groups"]:
        parts.append(f"<h3>{_esc(g['group_id'])}: {_esc(g['shared_keyword'] or '')} "
                     f"<span class=\"pill\">{_esc(g['source'])} / {_esc(g['confidence'])}</span></h3>")
        parts.append(f"<p>Winner: {_esc(g['winner_url'])} ({_esc(g['winner_reason'])}). "
                     f"{_esc(g['recommendation'])}</p>")
        parts.append(_table(["URL", "Action"],
                            [[u, ("winner" if u == g["winner_url"] else
                                 next((l["action"] for l in g["losers"] if l["url"] == u), "loser"))]
                             for u in g["urls"]]))
    if can["different_intent_pairs"]:
        parts.append("<h2>Same topic, different intent (link them, not cannibalization)</h2>")
        parts.append(_table(["Page A", "Page B", "Shared keyword", "Reason"],
                            [[p["page_a"], p["page_b"], p["shared_keyword"], p["reason"]]
                             for p in can["different_intent_pairs"]]))
    parts.append("<h2>Server rules (generated, review before applying, never auto-applied)</h2>")
    parts.append("<h3>Apache (.htaccess)</h3><pre>" + _esc(result["server_rules"]["apache"]) + "</pre>")
    parts.append("<h3>nginx</h3><pre>" + _esc(result["server_rules"]["nginx"]) + "</pre>")
    parts.append("</body></html>")
    path = out / "linking-report.html"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path

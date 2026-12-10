"""Convert a Spider CSV export into one xlsx workbook. New file only;
no existing file is touched.

Johna asked (2026-12-06) for the full Spider View expert detail, the
same detail the dashboard shows when a tab such as Meta Description
is clicked, as an xlsx or csv sheet. The 23 CSV files already exist
(run_spider_export.py); this script packs those same 23 files into a
single workbook, one sheet per tab, so the report opens as one file.

Usage (from this folder, after the CSV export has run):
    python run_spider_export_xlsx.py <crawl_id>
    python run_spider_export_xlsx.py <crawl_id> --csv-dir spider-export-output/crawl-1
    python run_spider_export_xlsx.py 12 --out C:\\Users\\MBS\\Downloads\\spider-12.xlsx

Reads only the CSV files in the export folder; it never touches the
database and never re-crawls. Writes spider-export-crawl-<id>.xlsx
next to the CSVs unless --out is given.

Needs openpyxl (one command if it is missing):
    pip install openpyxl
"""
import argparse
import csv
import re
import sys
from pathlib import Path

# Same order as checks/spider_export.py EXPORT_NAMES, so the workbook
# sheets line up with the CSV set and the dashboard tab order.
TAB_KEYS = ("internal", "response", "url", "titles", "meta", "h1", "h2",
            "content", "images", "canonicals", "directives", "hreflang",
            "js", "links", "schema", "social", "local", "tech", "security",
            "external", "sitemaps")
EXPORT_NAMES = TAB_KEYS + ("summary", "issues")

TAB_LABELS = {
    "internal": "Internal", "response": "Response Codes", "url": "URL",
    "titles": "Page Titles", "meta": "Meta Description", "h1": "H1",
    "h2": "H2", "content": "Content", "images": "Images",
    "canonicals": "Canonicals", "directives": "Directives",
    "hreflang": "Hreflang", "js": "JavaScript", "links": "Links",
    "schema": "Structured Data", "social": "Open Graph", "local": "Local",
    "tech": "Development", "security": "Security", "external": "External",
    "sitemaps": "Sitemaps", "summary": "Summary", "issues": "Issues",
}

# Headers whose cells are plain counts / measures, safe to write as
# Excel numbers so they sort and filter numerically. Anything else
# (addresses, titles, URLs) stays text, even if it looks numeric.
NUMERIC_HEADERS = {
    "status", "word count", "crawl depth", "inlinks", "outlinks",
    "response ms", "size kb", "length", "count", "total", "pages",
    "issues", "rows",
}
_NUMBER_RE = re.compile(r"^-?\d+(\.\d+)?$")


def _cell(header, value):
    """Convert one CSV cell to an xlsx value.

    Empty stays blank. Numeric-looking cells under a numeric header
    become int/float. A cell starting with =, +, - or @ is prefixed
    with a single quote so Excel never treats crawled content as a
    formula (the CSV export already does this; this is the same guard
    applied again at the workbook layer).
    """
    if value is None or value == "":
        return None
    if value[0] in ("=", "+", "-", "@"):
        return "'" + value
    if header and header.strip().lower() in NUMERIC_HEADERS \
            and _NUMBER_RE.match(value.strip()):
        try:
            return int(value) if "." not in value else float(value)
        except ValueError:
            return value
    return value


def build_workbook(csv_dir, out_path):
    """Read the 23 CSVs in csv_dir and write one workbook to out_path.

    Returns {sheet_label: data_row_count}. A missing CSV is skipped
    with a warning on stderr; if no CSV is found at all, ValueError.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        raise SystemExit(
            "openpyxl is not installed. Install it once with:\n"
            "    pip install openpyxl\n"
            "then run this script again.")
    csv_dir = Path(csv_dir)
    if not csv_dir.is_dir():
        raise ValueError(f"no export folder: {csv_dir}")
    wb = Workbook()
    wb.remove(wb.active)
    counts = {}
    for name in EXPORT_NAMES:
        path = csv_dir / f"{name}.csv"
        if not path.is_file():
            print(f"warning: {path.name} not found, skipping sheet",
                  file=sys.stderr)
            continue
        with path.open(newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
        if not rows:
            continue
        label = TAB_LABELS[name]
        ws = wb.create_sheet(label)
        headers = rows[0]
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
        for row in rows[1:]:
            ws.append([_cell(headers[i] if i < len(headers) else "",
                             value)
                       for i, value in enumerate(row)])
        counts[label] = len(rows) - 1
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col, header in enumerate(headers, start=1):
            width = len(header)
            for (value,) in ws.iter_rows(min_col=col, max_col=col,
                                         values_only=True):
                if value is not None:
                    width = max(width, len(str(value)))
            ws.column_dimensions[
                ws.cell(row=1, column=col).column_letter].width = \
                min(width + 2, 60)
    if not counts:
        raise ValueError(f"no export CSVs found in {csv_dir}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Pack a Spider CSV export into one xlsx workbook.")
    parser.add_argument("crawl_id", type=int)
    parser.add_argument("--csv-dir", default=None,
                        help="folder with the 23 CSVs "
                             "(default: ./spider-export-output/crawl-<id>/)")
    parser.add_argument("--out", default=None,
                        help="workbook path "
                             "(default: <csv-dir>/spider-export-crawl-<id>.xlsx)")
    args = parser.parse_args(argv)
    csv_dir = Path(args.csv_dir) if args.csv_dir else (
        Path("spider-export-output") / f"crawl-{args.crawl_id}")
    out_path = Path(args.out) if args.out else (
        csv_dir / f"spider-export-crawl-{args.crawl_id}.xlsx")
    try:
        counts = build_workbook(csv_dir, out_path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    total = sum(counts.values())
    print(f"crawl {args.crawl_id}: {len(counts)} sheets, "
          f"{total} data rows -> {out_path}")
    for label, count in counts.items():
        print(f"  {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

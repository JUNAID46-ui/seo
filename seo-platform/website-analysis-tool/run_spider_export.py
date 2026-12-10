"""CLI entry point for the full SEO Spider report export. New file;
no existing file is touched.

Usage:
    python run_spider_export.py <crawl_id> [--out DIR] [--database-url URL]

Reads a finished crawl read-only and writes, for that crawl:
  - one CSV per Spider tab (21 files): internal, response, url,
    titles, meta, h1, h2, content, images, canonicals, directives,
    hreflang, js, links, schema, social, local, tech, security,
    external, sitemaps
  - summary.csv: crawl status, site, totals and per-tab row counts
  - issues.csv: every issue for the crawl
  - spider-export-crawl-<id>.zip: all 23 CSVs in one file

Default output directory: ./spider-export-output/crawl-<crawl_id>/
Database: the configured database_url unless --database-url is given.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from checks.spider_export import EXPORT_NAMES, write_spider_export  # noqa: E402
from db.models import Crawl  # noqa: E402


def run(crawl_id, outdir, session_factory):
    """Build the export and write files. Returns {tables, files}."""
    session = session_factory()
    try:
        crawl = session.get(Crawl, crawl_id)
        if crawl is None:
            raise ValueError(f"no crawl with id {crawl_id}")
        if crawl.status != "done":
            print(f"warning: crawl {crawl_id} status is '{crawl.status}', not 'done'; "
                  "exporting the stored data as-is", file=sys.stderr)
        return write_spider_export(session, crawl_id, outdir)
    finally:
        session.close()  # read-only: no commit on the export path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Full SEO Spider report export for a finished crawl.")
    parser.add_argument("crawl_id", type=int)
    parser.add_argument("--out", default=None,
                        help="output directory (default: ./spider-export-output/crawl-<id>/)")
    parser.add_argument("--database-url", default=None,
                        help="SQLAlchemy URL (default: configured database_url)")
    args = parser.parse_args(argv)
    if args.database_url:
        engine = create_engine(args.database_url, future=True)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
    else:
        from db.session import SessionLocal  # noqa: E402
        factory = SessionLocal
    outdir = args.out or (Path("spider-export-output") / f"crawl-{args.crawl_id}")
    try:
        outcome = run(args.crawl_id, outdir, factory)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    tables = outcome["tables"]
    print(f"crawl {args.crawl_id}: {len(tables['internal']['rows'])} pages, "
          f"{len(tables['issues']['rows'])} issues, "
          f"{len(EXPORT_NAMES)} CSVs")
    print(f"files: {outdir}/")
    for name, path in outcome["files"].items():
        print(f"  {name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

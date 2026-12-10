"""CLI entry point for the linking feature. New file; no existing file
is touched by this feature.

Usage:
    python run_linking.py <crawl_id> [--out DIR] [--database-url URL] [--files-only]

Reads a finished crawl read-only (Pages, Links, PageHtml, GscData) and
writes, for that crawl:
  - CSV files: classifications, recommendations, redirects,
    cannibalization, clusters
  - linking-report.html: standalone report, open it in a browser, no
    dashboard change needed
  - the four new linking tables (url_classifications,
    link_recommendations, redirect_recommendations,
    cannibalization_groups), but ONLY when the migration has been
    applied. Without the migration the CLI still works and writes the
    files above instead.

Default output directory: ./linking-output/crawl-<crawl_id>/
Database: the configured database_url unless --database-url is given.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from checks.linking import analyze_crawl  # noqa: E402
from checks.linking.report import write_csvs, write_html  # noqa: E402
from checks.linking.store import tables_exist, write_results  # noqa: E402
from db.models import Crawl  # noqa: E402


def run(crawl_id, outdir, session_factory, engine=None, write_db=True):
    """Run the analysis and write files (+ DB rows when possible).

    Returns {"result", "files", "html", "db_counts", "db_written"}.
    The analysis itself never writes to the crawl tables.
    """
    session = session_factory()
    try:
        crawl = session.get(Crawl, crawl_id)
        if crawl is None:
            raise ValueError(f"no crawl with id {crawl_id}")
        if crawl.status != "done":
            print(f"warning: crawl {crawl_id} status is '{crawl.status}', not 'done'; "
                  "analysing the stored data as-is", file=sys.stderr)
        result = analyze_crawl(session, crawl_id)
    finally:
        session.close()  # read-only: no commit on the analysis path

    outdir = Path(outdir)
    files = write_csvs(result, outdir)
    html_path = write_html(result, outdir)
    db_counts, db_written = {}, False
    if write_db and engine is not None and tables_exist(engine):
        session = session_factory()
        try:
            db_counts = write_results(session, crawl_id, result)
            session.commit()
            db_written = True
        finally:
            session.close()
    elif write_db:
        print("note: linking tables are not present (run `alembic upgrade head`); "
              "wrote CSV/HTML files only", file=sys.stderr)
    return {"result": result, "files": files, "html": html_path,
            "db_counts": db_counts, "db_written": db_written}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local linking analysis for a finished crawl.")
    parser.add_argument("crawl_id", type=int)
    parser.add_argument("--out", default=None, help="output directory (default: ./linking-output/crawl-<id>/)")
    parser.add_argument("--database-url", default=None, help="override the configured database_url")
    parser.add_argument("--files-only", action="store_true", help="skip writing the linking tables")
    args = parser.parse_args(argv)

    if args.database_url:
        engine = create_engine(args.database_url, future=True)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
    else:
        from db.session import SessionLocal, engine  # noqa: E402
        factory = SessionLocal
    outdir = args.out or (Path("linking-output") / f"crawl-{args.crawl_id}")
    try:
        outcome = run(args.crawl_id, outdir, factory, engine=engine, write_db=not args.files_only)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    s = outcome["result"]["summary"]
    print(f"crawl {args.crawl_id}: {s['total_pages']} pages, {s['valid_pages']} valid, "
          f"{s['total_recommendations']} recommendations, {s['redirects_total']} redirects, "
          f"{s['cannibalization_groups']} cannibalization groups")
    print(f"files: {outdir}/")
    for name, path in outcome["files"].items():
        print(f"  {name}: {path}")
    print(f"  html: {outcome['html']}")
    if outcome["db_written"]:
        print(f"database rows written: {outcome['db_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI entry point for the content extraction / migration export. New file;
no existing file is touched.

Usage:
    python run_content_export.py <crawl_id> [--out DIR] [--database-url URL]

Reads a finished crawl read-only and writes, for that crawl:
  - one .md file per internal HTML page (YAML frontmatter metadata +
    Markdown body), in ./content-export-output/crawl-<crawl_id>/
  - index.csv: every page, its file (or skipped reason)
  - content-export-crawl-<crawl_id>.zip: all .md files + index.csv

Default output directory: ./content-export-output/crawl-<crawl_id>/
Database: the configured database_url unless --database-url is given.

On Johna's Docker install the wat-api container is read-only except
/tmp, so run it inside the container with --out under /tmp and copy
the zip out (see CONTENT_EXPORT.md). No migration, no rebuild of the
crawler or dashboard; the wat-api image only needs one rebuild after
these new files are extracted, so the container has them.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from checks.content_extract import write_content_export  # noqa: E402
from db.models import Crawl  # noqa: E402


def run(crawl_id, outdir, session_factory):
    """Build the export and write files. Returns the outcome dict."""
    session = session_factory()
    try:
        crawl = session.get(Crawl, crawl_id)
        if crawl is None:
            raise ValueError(f"no crawl with id {crawl_id}")
        if crawl.status != "done":
            print(f"warning: crawl {crawl_id} status is '{crawl.status}', not 'done'; "
                  "exporting the stored data as-is", file=sys.stderr)
        return write_content_export(session, crawl_id, outdir)
    finally:
        session.close()  # read-only: no commit on the export path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Content extraction export for a finished crawl: one "
                    ".md file per page plus a zip.")
    parser.add_argument("crawl_id", type=int)
    parser.add_argument("--out", default=None,
                        help="output directory (default: ./content-export-output/crawl-<id>/)")
    parser.add_argument("--database-url", default=None,
                        help="SQLAlchemy URL (default: configured database_url)")
    args = parser.parse_args(argv)
    if args.database_url:
        engine = create_engine(args.database_url, future=True)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
    else:
        from db.session import SessionLocal  # noqa: E402
        factory = SessionLocal
    outdir = args.out or (Path("content-export-output") / f"crawl-{args.crawl_id}")
    try:
        outcome = run(args.crawl_id, outdir, factory)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"crawl {args.crawl_id}: {outcome['exported']} pages exported, "
          f"{outcome['skipped']} skipped, {outcome['total']} total")
    print(f"files: {outdir}/")
    for name in sorted(outcome["files"]):
        if name != "zip":
            print(f"  {name}: {outcome['files'][name]}")
    print(f"  zip: {outcome['zip']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

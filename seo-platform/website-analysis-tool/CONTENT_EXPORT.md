# Content Export (migration export)

One Markdown file per crawled page, for moving a site off WordPress
(or any CMS) to custom pages. New files only; no existing file is
touched, no migration, no dashboard change, no API change.

## What it does

Reads the HTML a finished crawl already stored (`page_html`, one row
per page) and writes, for that crawl:

- one `.md` file per internal HTML page, with YAML frontmatter
  (`url`, `slug`, `title`, `meta_description`, `h1`, `canonical`,
  `crawled_at`, `word_count`, `status`) and the page's main content
  as Markdown
- `index.csv`: every internal page, its file (or why it was skipped)
- `content-export-crawl-<id>.zip`: all `.md` files + `index.csv`

Main content is chosen with readability-style heuristics, in order:
article / main / `[role=main]` / a known content container
(WordPress `.entry-content`, `.post-content`, `.page-content`,
`.site-content`, plus `.content-area`, `.main-content`,
`.article-body`, `.post-body`), else the densest `<div>` /
`<section>`, else `<body>`. Score is `text_chars - 2 * link_chars`,
so menus and link farms never win. Nav, header, footer, sidebar,
comments, related posts, share buttons, newsletter, cookie and ad
blocks are stripped; headings, paragraphs, lists, tables, images
(`![alt](src)`) and links (`[text](href)`) are kept. Relative URLs
are resolved against the page URL.

Skipped pages get no `.md` file but are listed in `index.csv`:
`non_200` (not HTTP 200), `non_html` (PDF / image / other type),
`no_stored_html` (crawl has no stored HTML for the page),
`empty_content` (no extractable text). External pages are not
exported at all, same as the linking feature.

No AI key, no network, no re-crawl: only stored data is read, and
the run is read-only on the database. Parsing is selectolax, already
in `requirements.txt`.

## Install (Johna's Windows machine, CMD)

Extract `wat-content-export.zip` with replace into the
website-analysis-tool folder:

```
C:\Users\MBS\Downloads\seo-platform-complete-source\seo-platform\website-analysis-tool
```

These are new files only (`run_content_export.py`,
`checks\content_extract.py`, `tests\test_content_export.py`,
`CONTENT_EXPORT.md`), nothing is overwritten. Then rebuild wat-api
once, so the container has the new files:

```
cd C:\Users\MBS\Downloads\seo-platform-complete-source\seo-platform
docker compose -f docker-compose.full-platform.yml up -d --build wat-api
```

Optional: the tamper-proof integrity check only verifies files listed
in `scripts\SHA256SUMS`, and it is not run at container startup, so
the new files do not break it. To add them to the manifest, run once
inside the container:
`python scripts/integrity_check.py generate`

## Run

The wat-api container is read-only except `/tmp`, so write the
output under `/tmp` and copy the zip out. Find the crawl id in the
dashboard (Spider View shows it) or the crawl list. In CMD, from the
platform folder, with Docker Desktop started:

```
docker compose -f docker-compose.full-platform.yml exec wat-api python run_content_export.py <crawl_id> --out /tmp/content-export-output/crawl-<crawl_id>
docker compose -f docker-compose.full-platform.yml cp wat-api:/tmp/content-export-output/crawl-<crawl_id>/content-export-crawl-<crawl_id>.zip C:\Users\MBS\Downloads\content-export-crawl-<crawl_id>.zip
```

Example output:

```
crawl 12: 171 pages exported, 3 skipped, 174 total
files: /tmp/content-export-output/crawl-12/
  zip: /tmp/content-export-output/crawl-12/content-export-crawl-12.zip
```

No rebuild of the crawler, worker or dashboard is needed. The export
uses the crawl as stored; pages crawled before this feature was added
work fine, as long as the crawl stored page HTML (the default).

## Tests

```
pytest tests/test_content_export.py -q
```

Seeded SQLite crawls only, no live crawl, no network. Covers
article vs chrome selection, WordPress `.entry-content`, dense-block
fallback, Markdown conversion (headings, lists, links, images,
tables, quotes, code), frontmatter, filename sanitising and
deduping, skipped pages, zip contents, and the CLI summary.

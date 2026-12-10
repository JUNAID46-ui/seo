Spider export as one xlsx workbook (new files only, no existing file touched)

Johna asked (2026-12-06) for the full Spider View expert detail, the
same detail the dashboard shows when a tab such as Meta Description
is clicked, as an xlsx or csv sheet. The 23 CSV files already cover
it (run_spider_export.py). This adds the single-workbook version he
was offered as an alternative: the same 23 CSVs packed into one
.xlsx file, one sheet per tab, in the same order.

What is in this zip
- run_spider_export_xlsx.py (new file, WAT folder)
- tests/test_spider_export_xlsx.py (new file, tests folder)
- this file

Install
Extract wat-spider-export-xlsx.zip into the website-analysis-tool
folder, same paths as in the zip. No migration, no rebuild, no
existing file is changed. One dependency, install once:
    pip install openpyxl

Run (from the website-analysis-tool folder, after the CSV export)
    python run_spider_export.py <crawl_id>
    python run_spider_export_xlsx.py <crawl_id>

That writes spider-export-crawl-<crawl_id>.xlsx next to the 23 CSVs,
in spider-export-output/crawl-<crawl_id>/. A different folder:
    python run_spider_export_xlsx.py 12 --out C:\Users\MBS\Downloads\spider-12.xlsx

Workbook contents
23 sheets, in this order: Internal, Response Codes, URL, Page
Titles, Meta Description, H1, H2, Content, Images, Canonicals,
Directives, Hreflang, JavaScript, Links, Structured Data, Open
Graph, Local, Development, Security, External, Sitemaps, Summary,
Issues. Header row bold, frozen, with an auto-filter. Counts such
as Status, Length and Word count are real Excel numbers, so they
sort numerically. Cells starting with =, +, - or @ are guarded so
Excel never treats crawled content as a formula.

Verified here (2026-12-07, seeded crawl-1 export, no live crawl)
- pytest tests/test_spider_export_xlsx.py: 6 passed, 0 failed
- CLI on seeded crawl-1: 23 sheets, 91 data rows, Meta Description
  sheet present with 2 rows, Status stored as number 200
- Not live tested: no live Postgres, no live crawl, no real crawl
  data here. First real check is on a finished crawl on Johna's
  machine, for example herbalgiza crawl 12 after the retry fix.

Not in this zip
Custom Search and Custom Extraction tabs are not in the 23 CSVs
either, so they are not in this workbook. The dashboard Download
full report button is a separate change: it would touch SpiderView
and api/spider.py, which needs Johna's approval under his no-touch
rule, so it is not built here.

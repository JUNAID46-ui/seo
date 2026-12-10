"""Tests for the single-workbook Spider xlsx export (new file only).

Self-contained: the 23 CSVs are generated from the same seeded crawl
that tests/test_spider_export.py uses, so no fixture directory needs
to exist in the tree. No database, no live crawl, no network.
Run: pytest tests/test_spider_export_xlsx.py -q
"""
import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import run_spider_export  # noqa: E402
import run_spider_export_xlsx as xlsx  # noqa: E402
from db.models import Base  # noqa: E402
from test_linking import _seed_crawl, _sqlite_engine  # noqa: E402
from test_spider_export import _seed_rich  # noqa: E402


@pytest.fixture()
def seeded_csvs(tmp_path):
    """The 23 spider CSVs for the seeded crawl-1, built in tmp_path."""
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    _seed_rich(session, crawl_id)
    session.close()
    outdir = tmp_path / "export"
    run_spider_export.run(crawl_id, outdir, factory)
    return outdir


def test_sheet_order_and_labels(seeded_csvs, tmp_path):
    out = tmp_path / "spider-export-crawl-1.xlsx"
    counts = xlsx.build_workbook(seeded_csvs, out)
    assert out.is_file()
    wb = load_workbook(out)
    assert wb.sheetnames == [xlsx.TAB_LABELS[n] for n in xlsx.EXPORT_NAMES]
    assert len(wb.sheetnames) == 23
    assert counts["Meta Description"] == 2
    assert counts["Internal"] == 8
    assert counts["Summary"] == 32


def test_headers_bold_frozen_and_filtered(seeded_csvs, tmp_path):
    out = tmp_path / "out.xlsx"
    xlsx.build_workbook(seeded_csvs, out)
    ws = load_workbook(out)["Meta Description"]
    assert ws["A1"].value == "Address"
    assert ws["A1"].font.bold is True
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref is not None
    assert ws.max_row == 3


def test_numeric_cells_are_numbers_not_text(seeded_csvs, tmp_path):
    out = tmp_path / "out.xlsx"
    xlsx.build_workbook(seeded_csvs, out)
    ws = load_workbook(out)["Internal"]
    status_col = next(c.column for c in ws[1] if c.value == "Status")
    assert ws.cell(row=2, column=status_col).value == 200
    assert isinstance(ws.cell(row=2, column=status_col).value, int)


def test_formula_guard(tmp_path):
    assert xlsx._cell("Title 1", "=2+2").startswith("'")
    assert xlsx._cell("Title 1", "plain title") == "plain title"
    assert xlsx._cell("Length", "") is None


def test_missing_folder_errors():
    with pytest.raises(ValueError):
        xlsx.build_workbook(Path("/nonexistent-crawl-999"), Path("/tmp/x.xlsx"))


def test_cli_writes_default_name(seeded_csvs, tmp_path, monkeypatch):
    import shutil
    csv_dir = tmp_path / "crawl-1"
    shutil.copytree(seeded_csvs, csv_dir, ignore=shutil.ignore_patterns("*.xlsx"))
    monkeypatch.chdir(tmp_path)
    assert xlsx.main(["1", "--csv-dir", str(csv_dir)]) == 0
    assert (csv_dir / "spider-export-crawl-1.xlsx").is_file()

"""Root-cause rule for exposed-file (round 36). Run: pytest -q

The exposed-file check reuses one issue key for two findings
(round 35): Confirmed when a sensitive file was actually found,
Likely when paths could not be checked because the server did not
answer inside the probe budget. The exposed-files cause must fire
only on the Confirmed finding: a host that merely did not answer
is not a confirmed exposure and must not appear in the report as
one. Mocks only: every issue is a hand-built dict, no crawl and
no API.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scoring.root_cause import Engine  # noqa: E402

HOME = "https://packboxes.co.uk/"
ENV = "https://packboxes.co.uk/.env"
GIT_HEAD = "https://packboxes.co.uk/.git/HEAD"
WP_CONFIG = "https://packboxes.co.uk/wp-config.php"


def _engine(issues):
    ctx = SimpleNamespace(html=[], links=[], by_url={}, pages=[], templates=[],
                          indexable=[], sitemap=set(), site=SimpleNamespace(cms="WordPress"))
    return Engine(ctx, issues)


def _found_row(url, path, found="HTTP 200, contains KEY=value lines"):
    return {"Path": path, "URL": url, "Found": found}


def _unchecked_row(url, path):
    return {"Path": path, "URL": url, "Found": "not checked before probe budget expired"}


def _confirmed_issue(rows, checked=6):
    return {"key": "exposed-file", "impact": 4, "pages": [r["URL"] for r in rows],
            "title": "2 sensitive files are publicly reachable",
            "confidence": "Confirmed",
            "evidence": {"files": rows, "checked": checked,
                         "unchecked": sum(1 for r in rows if r["Found"].startswith("not checked"))}}


def _likely_issue(rows):
    return {"key": "exposed-file", "impact": 3, "pages": [r["URL"] for r in rows],
            "title": "6 sensitive files could not be checked, the server did not respond (6 of 6 unchecked)",
            "confidence": "Likely",
            "evidence": {"files": rows, "checked": 0, "unchecked": len(rows)}}


def _issue_with_confidence(rows, confidence, checked=6):
    issue = _confirmed_issue(rows, checked=checked)
    issue["confidence"] = confidence
    return issue


def test_confirmed_exposed_file_fires_with_paths_named():
    rows = [_found_row(ENV, "/.env"), _found_row(GIT_HEAD, "/.git/HEAD", "HTTP 200, contains a git ref")]
    e = _engine([_confirmed_issue(rows)])
    e.exposed_files()
    assert [c["key"] for c in e.causes] == ["exposed-files"]
    cause = e.causes[0]
    assert set(cause["issue_keys"]) == {"exposed-file"}
    assert "/.env" in cause["summary"] and "/.git/HEAD" in cause["summary"]
    assert cause["pages_affected"] == 2
    assert len(cause["evidence"]) == 2
    assert "Remove these files from the web root" in " ".join(cause["fix_steps"])
    assert "block the paths" in " ".join(cause["fix_steps"])


def test_likely_unchecked_only_produces_no_cause():
    rows = [_unchecked_row(ENV, "/.env"), _unchecked_row(GIT_HEAD, "/.git/HEAD"),
            _unchecked_row(WP_CONFIG, "/wp-config.php")]
    e = _engine([_likely_issue(rows)])
    e.exposed_files()
    assert e.causes == []


def test_likely_unchecked_only_produces_no_cause_in_full_run():
    rows = [_unchecked_row(ENV, "/.env"), _unchecked_row(GIT_HEAD, "/.git/HEAD")]
    causes = _engine([_likely_issue(rows)]).run()
    assert [c["key"] for c in causes] == []
    assert not any("exposed" in c["key"] for c in causes)


def test_mixed_found_and_unchecked_counts_only_confirmed():
    # The check emits at most one exposed-file issue per audit, so a
    # Confirmed issue and a Likely issue never co-exist as two dicts
    # (Engine keys issues by key, they would collapse). The real
    # mixed case is the round-35 partial cut-off: one Confirmed issue
    # whose evidence mixes found rows with unchecked rows. The cause
    # must fire once and count only the found row.
    rows = [_found_row(ENV, "/.env"), _unchecked_row(GIT_HEAD, "/.git/HEAD"),
            _unchecked_row(WP_CONFIG, "/wp-config.php")]
    e = _engine([_confirmed_issue(rows, checked=4)])
    e.exposed_files()
    assert [c["key"] for c in e.causes] == ["exposed-files"]
    cause = e.causes[0]
    assert cause["pages_affected"] == 1
    assert "/.env" in cause["summary"]
    assert "/.git/HEAD" not in cause["summary"] and "wp-config.php" not in cause["summary"]
    assert [r["Path"] for r in cause["evidence"]] == ["/.env"]
    assert "not checked" not in " ".join(str(r) for r in cause["evidence"])


def test_renamed_confidence_with_found_row_still_fires():
    # Round 39: the cause is gated on the evidence, not the
    # confidence label — confidence is a free string, so a renamed
    # value must not suppress a cause the evidence proves. A
    # lowercase "confirmed" with one found row still fires once.
    rows = [_found_row(ENV, "/.env")]
    e = _engine([_issue_with_confidence(rows, "confirmed")])
    e.exposed_files()
    assert [c["key"] for c in e.causes] == ["exposed-files"]
    assert e.causes[0]["pages_affected"] == 1
    assert "/.env" in e.causes[0]["summary"]


def test_unknown_confidence_with_found_row_still_fires():
    # Same point with a label that is not a case variant of
    # "Confirmed" at all: the evidence proves the file was found,
    # so the cause fires regardless of what the label says.
    rows = [_found_row(ENV, "/.env")]
    e = _engine([_issue_with_confidence(rows, "Very likely")])
    e.exposed_files()
    assert [c["key"] for c in e.causes] == ["exposed-files"]
    assert e.causes[0]["pages_affected"] == 1


def test_mixed_issue_with_renamed_confidence_counts_only_found():
    # Renamed confidence plus the round-35 partial cut-off: the
    # cause fires once and counts only the row the probe found.
    rows = [_found_row(ENV, "/.env"), _unchecked_row(GIT_HEAD, "/.git/HEAD"),
            _unchecked_row(WP_CONFIG, "/wp-config.php")]
    e = _engine([_issue_with_confidence(rows, "Very likely", checked=4)])
    e.exposed_files()
    assert [c["key"] for c in e.causes] == ["exposed-files"]
    cause = e.causes[0]
    assert cause["pages_affected"] == 1
    assert "/.env" in cause["summary"]
    assert "/.git/HEAD" not in cause["summary"] and "wp-config.php" not in cause["summary"]
    assert [r["Path"] for r in cause["evidence"]] == ["/.env"]
    assert "not checked" not in " ".join(str(r) for r in cause["evidence"])


def test_no_exposed_file_issue_produces_no_cause():
    e = _engine([{"key": "img-broken", "impact": 3, "pages": [HOME], "evidence": {"images": []}}])
    e.exposed_files()
    assert e.causes == []


def test_confirmed_issue_with_no_found_rows_produces_no_cause():
    # A Confirmed issue whose evidence carries no row the probe
    # actually found (e.g. evidence lost or malformed) names no
    # exposed path, so there is nothing to report as exposed.
    issue = {"key": "exposed-file", "impact": 4, "pages": [ENV],
             "title": "1 sensitive file is publicly reachable",
             "confidence": "Confirmed",
             "evidence": {"files": [_unchecked_row(ENV, "/.env")], "checked": 5, "unchecked": 1}}
    e = _engine([issue])
    e.exposed_files()
    assert e.causes == []


def test_full_run_confirmed_exposed_file_fires_once():
    rows = [_found_row(ENV, "/.env")]
    causes = _engine([_confirmed_issue(rows)]).run()
    assert [c["key"] for c in causes] == ["exposed-files"]
    assert causes[0]["confidence"] == "Confirmed"

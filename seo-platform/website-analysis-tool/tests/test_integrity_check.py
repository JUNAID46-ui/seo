"""Tamper-proofing: integrity manifest detects changed / missing files.

Uses a throwaway directory (mocked filesystem), never the real tree and
never any live service.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

TREE_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = TREE_ROOT / "scripts" / "integrity_check.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("integrity_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_tree(tmp_path: Path) -> Path:
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (tmp_path / "api" / "__pycache__").mkdir()
    (tmp_path / "api" / "__pycache__" / "main.cpython-312.pyc").write_bytes(b"junk")
    (tmp_path / ".env").write_text("SECRET=x\n", encoding="utf-8")
    return tmp_path


def test_verify_passes_on_untouched_tree(tmp_path):
    mod = _load_module()
    root = _fake_tree(tmp_path)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text("\n".join(mod.generate_manifest(root)) + "\n", encoding="utf-8")
    tampered, missing = mod.verify_manifest(manifest, root)
    assert tampered == [] and missing == []


def test_verify_detects_tampered_file(tmp_path):
    mod = _load_module()
    root = _fake_tree(tmp_path)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text("\n".join(mod.generate_manifest(root)) + "\n", encoding="utf-8")
    (root / "api" / "main.py").write_text("print('pwned')\n", encoding="utf-8")
    tampered, missing = mod.verify_manifest(manifest, root)
    assert tampered == ["api/main.py"]
    assert missing == []


def test_verify_detects_missing_file(tmp_path):
    mod = _load_module()
    root = _fake_tree(tmp_path)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text("\n".join(mod.generate_manifest(root)) + "\n", encoding="utf-8")
    (root / "api" / "main.py").unlink()
    tampered, missing = mod.verify_manifest(manifest, root)
    assert tampered == []
    assert missing == ["api/main.py"]


def test_verify_cli_exits_nonzero_on_tamper(tmp_path):
    # The CLI resolves the tree from the script location (the real wat
    # tree), so a manifest built from a fake tree must mismatch the real
    # api/main.py and exit 1.
    mod = _load_module()
    root = _fake_tree(tmp_path)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text("\n".join(mod.generate_manifest(root)) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "verify", "--manifest", str(manifest)],
        capture_output=True, text=True, cwd=root,
    )
    assert proc.returncode == 1
    assert "TAMPERED" in proc.stdout


def test_verify_cli_missing_manifest_exits_2(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "verify", "--manifest", str(tmp_path / "NOPE")],
        capture_output=True, text=True,
    )
    assert proc.returncode == 2
    assert "manifest not found" in proc.stderr


def test_main_verify_returns_1_on_tamper(tmp_path, monkeypatch):
    """main() verify path returns 1 (non-zero) on a tampered file."""
    mod = _load_module()
    root = _fake_tree(tmp_path)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text("\n".join(mod.generate_manifest(root)) + "\n", encoding="utf-8")
    (root / "api" / "main.py").write_text("print('pwned')\n", encoding="utf-8")
    monkeypatch.setattr(mod, "TREE_ROOT", root)
    assert mod.main(["verify", "--manifest", str(manifest)]) == 1


def test_generate_excludes_pycache_and_env(tmp_path):
    mod = _load_module()
    root = _fake_tree(tmp_path)
    rels = [p.as_posix() for p in mod.collect_files(root)]
    assert rels == ["api/main.py"]

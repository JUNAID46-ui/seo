#!/usr/bin/env python3
"""Integrity check for the Website Analysis Tool code tree.

Reads a SHA256SUMS manifest (``scripts/SHA256SUMS``) and verifies every
listed file still matches its recorded hash. Any mismatch, missing file,
or extra hash failure means the file was changed after the manifest was
generated — treat that as tampering until proven otherwise.

Usage (run from the wat tree root, or anywhere — paths are resolved
relative to this script's parent tree)::

    python scripts/integrity_check.py verify
    python scripts/integrity_check.py generate [--out scripts/SHA256SUMS]

``generate`` (re)builds the manifest from the current tree. Regenerate it
after EVERY deploy or patch, or the next ``verify`` will flag your own
legitimate update as tampering. ``verify`` is an explicit operator-run
check: it is deliberately NOT wired into container startup, so the API
keeps starting even when no manifest exists yet (verify then exits 2
with a clear message instead of failing the boot).

Exit codes: 0 = all files match, 1 = tampering detected (mismatch or
missing file), 2 = usage error / manifest missing or unreadable.
Only the standard library is used, so this runs on any machine with
Python 3. No network, no keys, no live services.
"""

import argparse
import hashlib
import sys
from pathlib import Path

TREE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = Path(__file__).resolve().parent / "SHA256SUMS"

# Shipped code that must not change silently. Directories are walked
# recursively; single files are hashed as-is.
HASHED_DIRS = (
    "api",
    "crawler",
    "checks",
    "scoring",
    "db",
    "integrations",
    "reports",
    "worker",
    "tests",
    "scripts",
    "dashboard/app",
    "dashboard/lib",
)
HASHED_FILES = (
    "pipeline.py",
    "config.py",
    "Dockerfile",
    "docker-compose.yml",
    "alembic.ini",
    "requirements.txt",
    "dashboard/next.config.mjs",
    "dashboard/package.json",
    "dashboard/Dockerfile",
)

# Never hashed: generated caches, secrets, logs, data, vendored deps.
EXCLUDED_DIRS = {"__pycache__", "node_modules", ".next", ".git", "data", "logs"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
EXCLUDED_NAMES = {".env", "SHA256SUMS", ".DS_Store"}


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(root: Path = TREE_ROOT) -> list[Path]:
    """All shipped code files under ``root``, sorted, as relative paths."""
    found: set[Path] = set()
    for rel_dir in HASHED_DIRS:
        d = root / rel_dir
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            if EXCLUDED_DIRS & set(p.relative_to(root).parts):
                continue
            if p.suffix in EXCLUDED_SUFFIXES or p.name in EXCLUDED_NAMES:
                continue
            found.add(p.relative_to(root))
    for rel_file in HASHED_FILES:
        p = root / rel_file
        if p.is_file():
            found.add(p.relative_to(root))
    return sorted(found)


def generate_manifest(root: Path = TREE_ROOT) -> list[str]:
    """``sha256  <relpath>`` lines, one per shipped code file."""
    lines = []
    for rel in collect_files(root):
        lines.append(f"{_hash_file(root / rel)}  {rel.as_posix()}")
    return lines


def verify_manifest(manifest: Path, root: Path = TREE_ROOT) -> tuple[list[str], list[str]]:
    """Return (tampered, missing): files whose hash differs, and files gone.

    Raises FileNotFoundError if the manifest itself does not exist and
    ValueError if a line is malformed.
    """
    tampered: list[str] = []
    missing: list[str] = []
    for lineno, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            digest, rel = line.split(None, 1)
        except ValueError:
            raise ValueError(f"{manifest}:{lineno}: malformed line: {raw!r}") from None
        rel = rel.lstrip("*").strip()
        target = root / rel
        if not target.is_file():
            missing.append(rel)
        elif _hash_file(target) != digest:
            tampered.append(rel)
    return tampered, missing


def cmd_generate(args: argparse.Namespace) -> int:
    lines = generate_manifest()
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(lines)} hashes to {args.out}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    manifest: Path = args.manifest
    if not manifest.is_file():
        print(
            f"ERROR: manifest not found: {manifest}\n"
            "Generate one after deploying with:\n"
            "  python scripts/integrity_check.py generate\n"
            "The API starts without a manifest on purpose; this check is\n"
            "operator-run only, never a startup gate.",
            file=sys.stderr,
        )
        return 2
    try:
        tampered, missing = verify_manifest(manifest)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if tampered:
        print("TAMPERED (hash mismatch):")
        for rel in tampered:
            print(f"  {rel}")
    if missing:
        print("MISSING (listed in manifest, not on disk):")
        for rel in missing:
            print(f"  {rel}")
    if tampered or missing:
        print(
            f"FAILED: {len(tampered)} tampered, {len(missing)} missing. "
            "Do not trust this tree until the change is explained.",
            file=sys.stderr,
        )
        return 1
    print(f"OK: all {sum(1 for _ in manifest.read_text().splitlines() if _.strip() and not _.startswith('#'))} files match the manifest.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify WAT code integrity against a SHA256 manifest.")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="Build (or rebuild) the SHA256SUMS manifest from the current tree.")
    gen.add_argument("--out", type=Path, default=DEFAULT_MANIFEST, help="Manifest path to write (default: scripts/SHA256SUMS).")
    gen.set_defaults(func=cmd_generate)
    ver = sub.add_parser("verify", help="Check the tree against the manifest; exit non-zero on any mismatch.")
    ver.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Manifest path to read (default: scripts/SHA256SUMS).")
    ver.set_defaults(func=cmd_verify)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

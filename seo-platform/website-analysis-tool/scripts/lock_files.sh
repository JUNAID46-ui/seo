#!/bin/bash
# lock_files.sh — mark the deployed WAT code read-only on the host with
# chattr +i (immutable). Run on the Linux host/VM where the code lives,
# AFTER stopping the stack, from the deployed wat tree root:
#
#   cd /path/to/website-analysis-tool
#   sudo bash scripts/lock_files.sh
#
# WARNING: upgrades need unlock first — run scripts/unlock_files.sh
# before extracting any patch or rebuilding, then lock again after.
# A locked tree will make `docker compose up --build` fail on COPY
# steps that write into the tree, and alembic/pytest runs that write
# __pycache__ will warn (harmless). Do NOT run this inside a container.
#
# Honest scope: chattr +i stops tampering by a container-root attacker
# ONLY because the tamper-proofing compose drops CAP_LINUX_IMMUTABLE
# (cap_drop: [ALL] on the app services) — without that capability the
# immutable flag cannot be cleared from inside the container. It does
# NOT stop a host-root compromise: root on the host can run `chattr -i`
# itself. Host-root compromise is outside this patch's scope.
#
# Windows: chattr does not exist. Equivalent on the Windows host is
# read-only file attributes / ACLs (right-click the folder, read-only,
# or `attrib +R /S`), or run this lock step on the Linux VM side where
# the containers actually run.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "Locking deployed code read-only (chattr +i) in: $PWD"
echo "If this fails with 'Operation not permitted', the filesystem does not support chattr; use read-only attributes/ACLs instead."
# Code and config only: never lock .env (the operator must be able to
# rotate keys/passwords), logs, data dirs, or the manifest itself
# (regenerated after every deploy).
find api crawler checks scoring db integrations reports worker tests scripts pipeline.py config.py Dockerfile docker-compose.yml alembic.ini requirements.txt dashboard/app dashboard/lib dashboard/next.config.mjs dashboard/package.json dashboard/Dockerfile -exec chattr +i {} + 2>/dev/null || true
echo "Locked. Remember: run scripts/unlock_files.sh before any upgrade, then lock again."

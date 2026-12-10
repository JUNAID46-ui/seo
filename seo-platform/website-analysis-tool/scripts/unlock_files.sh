#!/bin/bash
# unlock_files.sh — remove the immutable flag set by lock_files.sh.
# Run BEFORE extracting any patch, rebuilding, or regenerating the
# integrity manifest, from the deployed wat tree root:
#
#   cd /path/to/website-analysis-tool
#   sudo bash scripts/unlock_files.sh
#   # ... apply the patch / rebuild ...
#   sudo bash scripts/lock_files.sh
#
# After unlocking, re-run the integrity check to confirm the tree is
# exactly what you expect before locking it again:
#   python scripts/integrity_check.py generate
#   python scripts/integrity_check.py verify
set -euo pipefail
cd "$(dirname "$0")/.."
echo "Unlocking deployed code (chattr -i) in: $PWD"
find api crawler checks scoring db integrations reports worker tests scripts pipeline.py config.py Dockerfile docker-compose.yml alembic.ini requirements.txt dashboard/app dashboard/lib dashboard/next.config.mjs dashboard/package.json dashboard/Dockerfile -exec chattr -i {} + 2>/dev/null || true
echo "Unlocked. Lock again with scripts/lock_files.sh after the upgrade."

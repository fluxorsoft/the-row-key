#!/usr/bin/env bash
# Verification for chapter 22: an undeleted table's authorized view and the view's IAM grant, listed at once and
# every minute for 15 minutes. Scratch table vfy_undelete, deleted at the end (protection off first).
#   bash labs/verify/run_ch22_undelete_view.sh 2>&1 | tee labs/verify/run_ch22_undelete_view.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
trap 'py labs/verify/undelete_view.py drop; exec >&- 2>&-; wait' EXIT
say "1. a scratch table with an authorized view, and a grant on the view"
py labs/verify/undelete_view.py setup
say "2. delete the table, undelete it"
py labs/verify/undelete_view.py delete-undelete
say "3. the authorized views, every minute for 15 minutes"
py labs/verify/undelete_view.py watch
say "4. delete the scratch table"

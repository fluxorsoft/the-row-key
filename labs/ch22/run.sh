#!/usr/bin/env bash
# Chapter 22, backup, restore and recovery, on the trial instance (free): a standard and a hot backup, restores
# timed and checked, undelete, the automated backup policy, and a recovery drill with the time measured.
# The steps that need a second region ran in the chapter 19 session: labs/ch22/across.out.txt.
# Run from the repo root: bash labs/ch22/run.sh 2>&1 | tee labs/ch22/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch22/backups.py "$@"; }
trap 'lab cleanup >/dev/null 2>&1 || true; exec >&- 2>&-; wait' EXIT

say "1. two backups of card_profile: standard and hot (kept one day)"
lab backups
gcloud bigtable backups list --instance "$BT_INSTANCE" --project "$BT_PROJECT" \
  --format="table(name.basename(),sourceTable.basename(),backupType,state,sizeBytes)"

say "2. restore each to a new table; compare rows and cells with the source"
lab restore

say "3. delete a table by mistake, then undelete it: what comes back?"
lab undelete

say "4. the automated backup policy (on the undeleted table)"
lab policy

say "5. a recovery drill, timed: lost rows put back from the backup"
lab drill

say "6. clean up: the temporary tables and the backups"
lab cleanup

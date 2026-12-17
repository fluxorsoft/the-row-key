#!/usr/bin/env bash
# Chapter 22, the steps that need a second region. Run by labs/ch19/run.sh while its paid instance is up
# (BT_INSTANCE=rowkey-repl); not on its own.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO" BT_INSTANCE="${BT_INSTANCE_PAID:-rowkey-repl}"
hide_project
lab() { py labs/ch22/across.py "$@"; }

say "1. copies of a backup: another region, another instance"
lab copies || echo "(this step failed: see the error above)"

say "2. a mistake that replication copies, and the recovery drill from the backup copy"
lab mistake || echo "(this step failed: see the error above)"

say "3. the backups that exist now"
lab list

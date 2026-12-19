#!/usr/bin/env bash
# Chapter 22 (and 26), on a PAID instance in London: a hot and a standard restore of a table of real size (about
# 4 GB), each from a backup at least an hour old, timed until the table leaves the optimizing state, with read latency
# on the restored table for its first 30 minutes. While the backups age, the chapter 26 test runs on the same
# instance: GoogleSQL through a Data Boost app profile from Python (labs/ch26/boost_sql.out.txt).
# One Enterprise Plus instance serves both: SQL through Data Boost needs Enterprise Plus, and one instance for about
# 3.5 hours costs less than two. Everything paid is deleted at the end, also if a step fails.
# Run from the repo root: bash labs/ch22/real_size.sh 2>&1 | tee labs/ch22/real_size.out.txt
# Cost: about 4 node-hours of Enterprise Plus in London (USD 4.08), a few cents of storage, backups and Data Boost.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO" BT_INSTANCE=rowkey-dr EDITION=ENTERPRISE_PLUS
hide_project
B26=labs/ch26/boost_sql.out.txt
g() { gcloud --project "$BT_PROJECT" "$@"; }
teardown() {
  echo; echo "== teardown (runs also if a step failed)"
  py labs/ch22/real_size.py drop || true
  date -u +"instance deleted %Y-%m-%d %H:%M UTC"
  echo "left in the project:"
  echo "  instances: [$(g bigtable instances list --format="value(name.basename())" | tr '\n' ' ')]"
  echo "  backups on $BT_INSTANCE: [$(g bigtable backups list --instance "$BT_INSTANCE" --format="value(name.basename())" 2>&1 | tr '\n' ' ' | cut -c1-120)]"
  echo "  app profiles on $BT_INSTANCE: [$(g bigtable app-profiles list --instance "$BT_INSTANCE" --format="value(name.basename())" 2>&1 | tr '\n' ' ' | cut -c1-120)]"
}
trap 'teardown; exec >&- 2>&-; wait' EXIT

say "1. the instance: one node in London, SSD, Enterprise Plus"
date -u +"started %Y-%m-%d %H:%M UTC"
py labs/ch22/real_size.py create

say "2. a table of real size: about 4 GB of 1 KB random values, written from this laptop"
py labs/ch22/real_size.py load
loaded=$(date +%s)

say "3. a standard backup and a hot backup of it"
py labs/ch22/real_size.py backups
backed=$(date +%s)

say "4. read latency on the source table, as a baseline"
py labs/ch22/real_size.py baseline

say "5. (chapter 26) while the backups age: SQL through a Data Boost profile; see $B26"
{
  echo "Chapter 26: GoogleSQL through a Data Boost app profile, from Python (run inside labs/ch22/real_size.sh)"
  echo "instance $BT_INSTANCE: Enterprise Plus, one node in europe-west2-b; table big (loaded in that session)"
  say "1. two app profiles: Data Boost, and a standard one for comparison"
  py labs/ch26/boost_sql.py profiles
  say "2. wait until Data Boost can read the table (it reads what is more than about 35 minutes old)"
  py labs/ch26/boost_sql.py ready
  say "3. the same SQL scan through each profile"
  ran=$(date +%s)
  py labs/ch26/boost_sql.py run
  say "4. two more queries through boost, to see what the memory limit is about"
  py labs/ch26/boost_sql.py variants
  say "5. what Cloud Monitoring saw (after 4 minutes, so the last points are in)"
  sleep 240
  MINUTES=$(( ($(date +%s) - ran) / 60 + 3 )) py labs/ch26/boost_sql.py metrics
} 2>&1 | sed "s/$BT_PROJECT/your-project-id/g" | tee "$B26" || echo "the chapter 26 part FAILED: see $B26"

wait_for=$(( backed + 3660 - $(date +%s) ))
say "6. wait until the backups are more than an hour old ($(( wait_for > 0 ? wait_for / 60 : 0 )) min more)"
[ "$wait_for" -gt 0 ] && sleep "$wait_for"
date -u +"waited until %H:%M UTC"

say "7. restore the STANDARD backup; poll it until the table is READY; read it every minute for 30 minutes"
py labs/ch22/real_size.py restore std

say "8. restore the HOT backup; the same"
py labs/ch22/real_size.py restore hot

say "9. the server's own read latency on each table, minute by minute (Cloud Monitoring, after 4 minutes)"
sleep 240
py labs/ch22/real_size.py server

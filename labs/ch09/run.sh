#!/usr/bin/env bash
# Chapter 9, writing data: one row, a batch, conditional writes, read-modify-write, counters, timestamps, deletes.
# Run from the repo root (after the chapter 6 lab): bash labs/ch09/run.sh 2>&1 | tee labs/ch09/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch09/writing.py "$@"; }

say "1. a scratch table for the steps that should not touch the bank's tables"
lab cleanup > /dev/null 2>&1 || true
lab setup

say "2. one row: a payment for card 0000 (Q1)"
lab single

say "3. many rows in one request; then a request with one wrong row in it (the errors are expected)"
lab batch

say "4. a conditional write: block the card only if it is still active"
lab conditional

say "5. read-modify-write: increment and append on the server"
lab rmw

say "6. counters: payments in the last 10 minutes (Q4), with an aggregate family"
lab counters

say "7. timestamps: who chooses them, and what 'newest' means"
lab timestamps

say "8. deletes: cells, a column, a family, a row, and every row with a prefix"
lab deletes

say "9. remove card 0000 and the scratch table"
lab cleanup

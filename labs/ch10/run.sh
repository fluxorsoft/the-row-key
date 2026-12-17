#!/usr/bin/env bash
# Chapter 10, reading data: point reads, prefix and range scans, reverse scans, filters and their price, paging.
# Run from the repo root (after the chapter 6 lab): bash labs/ch10/run.sh 2>&1 | tee labs/ch10/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch10/reading.py "$@"; }

say "1. point reads: one key, a missing key, twenty keys"
lab point

say "2. scans: a prefix, a range of time, a range of cards"
lab scans

say "3. reverse scans: the card's FIRST five payments (one refusal is expected)"
lab reverse
bt read payments prefix="card#1042#" reversed=true count=2 columns=tx:amount

say "4. filters: what each one returns, and what it costs"
lab filters

say "5. paging through one card's payments"
lab paging

say "6. paging through one wide row"
lab wide-row

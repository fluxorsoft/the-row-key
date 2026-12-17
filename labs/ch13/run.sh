#!/usr/bin/env bash
# Chapter 13, garbage collection and the data lifecycle: the four kinds of rule, what a read returns before a
# rule has been applied, a rule changed afterwards, and erasing one card everywhere.
# Run from the repo root (after the chapter 12 lab): bash labs/ch13/run.sh 2>&1 | tee labs/ch13/run.out.txt
# It leaves the small table ch13_gc in place: run `bash labs/ch13/later.sh` hours or days later to see what
# garbage collection has removed by then.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch13/lifecycle.py "$@"; }

say "1. the rules of the design, as Bigtable holds them"
lab design

say "2. a table with one family for each kind of rule (Python), and the same rules read with cbt"
lab create
bt ls ch13_gc

say "3. six cells in every family, three of them already older than an hour"
lab write

say "4. read straight away: what comes back, what the rule would keep, and a read filter that matches the rule"
lab read

say "5. change a rule on a family that already holds data (with Python, then with cbt)"
lab retighten
bt setgcpolicy ch13_gc v "maxversions=1 or maxage=30m"
bt ls ch13_gc
lab read

say "6. erasing a customer: card 0000 is created with 278 payments, a profile, a score and a counter"
lab erase-setup

say "7. erase card 0000 from both tables, and see what follows by itself"
lab erase

say "8. what is left at the end"
bt ls

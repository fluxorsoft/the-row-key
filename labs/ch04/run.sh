#!/usr/bin/env bash
# Chapter 4, rows, column families, columns and cells: the four words, versions, sparse rows, bytes, limits.
# Run from the repo root: bash labs/ch04/run.sh 2>&1 | tee labs/ch04/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch04/data_model.py "$@"; }

say "1. a table with three column families: tx keeps 1 version, risk keeps 3, notes has no rule"
lab create
bt ls ch04_cells

say "2. the four words: a row, its families, their columns, and a cell with a timestamp"
lab four-words

say "3. versions: the same cell written five times with five timestamps"
lab versions

say "4. sparse rows: each row has only the columns it was given"
lab sparse

say "5. everything is bytes: 1250 pence as text and as a 64-bit integer"
lab bytes
bt lookup ch04_cells "card#6000" columns=tx:amount_int,tx:amount_text

say "6. limits, tried for real: what is accepted and what is refused"
lab limits

say "7. the garbage-collection rules again, then delete the table"
bt ls ch04_cells
lab drop

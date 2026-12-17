#!/usr/bin/env bash
# Chapter 6, modelling the card activity store: create the tables, load 90 days of payments, measure two designs.
# Run from the repo root: bash labs/ch06/run.sh 2>&1 | tee labs/ch06/run.out.txt
# It leaves `payments` and `card_profile` loaded: the later chapters use them.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch06/model.py "$@"; }

say "1. the tables of the design, and a rival design to measure against"
lab create
bt ls payments
bt ls card_profile

say "2. load the bank: 200 cards, 90 days of payments, the same rows in both designs"
lab load

say "3. what one card looks like in each table"
lab look

say "4. the bank's questions, measured on both designs"
lab measure

say "5. a payment is reversed: change one field of one payment"
lab change

say "6. delete the rival; payments and card_profile stay, loaded"
lab drop-wide
bt ls

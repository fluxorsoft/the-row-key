#!/usr/bin/env bash
# Chapter 13, later: read the table the lab left behind and see what garbage collection has removed since.
# Run from the repo root, hours or days after labs/ch13/run.sh: bash labs/ch13/later.sh
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project

say "what ch13_gc returns now, with no read filter"
date -u +"read at %Y-%m-%d %H:%M UTC"
py labs/ch13/lifecycle.py read

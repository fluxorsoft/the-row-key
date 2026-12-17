#!/usr/bin/env bash
# Verification for chapter 28: is nearest-neighbour search in Bigtable SQL exact? Creates table knn_test, compares
# SQL with brute force, then deletes the table.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
say "1. write 5,000 known vectors (64 dimensions, 4-byte big-endian floats)"
py labs/verify/knn_exact.py --setup
say "2. 40 queries: SQL's 10 nearest against a brute-force ranking of the same stored vectors"
py labs/verify/knn_exact.py
say "3. delete the test table"
bt deletetable knn_test

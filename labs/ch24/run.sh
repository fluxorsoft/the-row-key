#!/usr/bin/env bash
# Chapter 24, what it costs: what the book's labs really cost (the billing export, through the BigQuery REST API),
# then the card store's monthly bill from list prices and the levers that change it.
# Run from the repo root: bash labs/ch24/run.sh 2>&1 | tee labs/ch24/run.out.txt
# Needs a Cloud Billing export to BigQuery in the project (dataset billing_export, or set BILLING_DATASET).
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project

say "1. the bill so far: the book's services in this project since 2026-12-17, by SKU (gross, credits)"
py labs/ch24/cost.py billing

say "2. the card store's monthly bill from list prices, line by line, and the levers"
py labs/ch24/cost.py model

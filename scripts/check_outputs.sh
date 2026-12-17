#!/usr/bin/env bash
# Before a commit: recorded outputs must not carry a project id, a machine name, a home path or an address.
# Usage: bash scripts/check_outputs.sh   (exit 1 if anything is found)
. "$(dirname "$0")/lib.sh"
cd "$REPO"
pattern="$BT_PROJECT|$(hostname)|/Users/|\\\\Users\\\\|/home/|@gmail|Traceback"
if git ls-files -co --exclude-standard | grep -vE '^scripts/check_outputs.sh$' | xargs grep -nIiE "$pattern" 2>/dev/null; then
  echo "FOUND: clean the lines above before committing." >&2; exit 1
fi
echo "clean: $(git ls-files -co --exclude-standard | wc -l) files checked"

#!/usr/bin/env bash
# Chapter 8, client libraries: the data client and the admin client, timeouts, retries, app profiles, batching,
# and the same code tested against the emulator.
# Run from the repo root (after the chapter 6 lab): bash labs/ch08/run.sh 2>&1 | tee labs/ch08/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch08/clients.py "$@"; }

say "1. two clients, two APIs"
lab two-clients

say "2. the first call of a new client is the slow one"
lab first-call

say "3. timeouts and retries: the defaults, and your own"
lab timeouts

say "4. calls that fail, on purpose (each error is expected)"
lab failures

say "5. an app profile: a named way in, with its own rules"
lab profile

say "6. batching: 300 single writes against one bulk request and a batcher"
lab batching

say "7. the same code against the emulator: start it, run the tests, stop it"
EMULATOR="$(gcloud info --format='value(installation.sdk_root)')/platform/bigtable-emulator/cbtemulator"
if (echo > /dev/tcp/localhost/8086) 2>/dev/null; then
  echo "port 8086 is already in use: not starting an emulator, and not running the emulator tests"
elif [ ! -x "$EMULATOR" ] && [ ! -x "$EMULATOR.exe" ]; then
  echo "no emulator found: install it with 'gcloud components install bigtable' (or run: gcloud beta emulators bigtable start)"
else
  # the same program 'gcloud beta emulators bigtable start --host-port=localhost:8086' runs; started directly
  # so that this script knows its process id and stops that process and no other
  "$EMULATOR" -host=localhost -port=8086 > /dev/null 2>&1 &
  EMULATOR_PID=$!
  for _ in 1 2 3 4 5 6 7 8 9 10; do (echo > /dev/tcp/localhost/8086) 2>/dev/null && break; sleep 1; done
  echo "emulator listening on localhost:8086"
  BIGTABLE_EMULATOR_HOST=localhost:8086 BT_PROJECT=local-project BT_INSTANCE=local-instance \
    py -m pytest tests/test_emulator.py -v -p no:cacheprovider 2>&1 | grep -E "PASSED|FAILED|ERROR|SKIPPED|passed|failed|error" | sed -E 's/ in [0-9.]+s//' || true
  kill "$EMULATOR_PID"
  echo "emulator stopped"
fi

say "8. the same tests with no emulator: skipped, not failed"
py -m pytest tests -q -p no:cacheprovider 2>&1 | tail -1 | sed -E 's/ in [0-9.]+s//'

"""Verification for chapter 31, section 31.5: are changes written while the change-streams job is still starting
lost, or delivered late? Every write gives the test card 0031 a distinct risk score 0.5NN, so each message on the
alert topic says which write it was.

Usage (from labs/verify/run_ch31_warmup.sh):
  write N WHY        write risk:score 0.5NN for card 0031 and print when
  collect N SECONDS  pull the alert subscription for up to SECONDS (stop early once writes 1..N have all arrived and
                     a minute more has passed), then say for every write 0..N when it arrived, or that it did not
"""
import datetime
import sys
import time

from google.cloud.bigtable.data import SetCell

from rowkey.clients import data_client
from rowkey.config import INSTANCE

sys.path.insert(0, "labs/ch31")
from end_to_end import PROFILE_KEY, UTC, pull, session, stamp  # noqa: E402  (the chapter 31 lab's own helpers)

step = sys.argv[1]


def value(n: int) -> str:
    return f"0.5{n:02d}"


if step == "write":
    n, why = int(sys.argv[2]), sys.argv[3]
    with data_client() as client:
        client.get_table(INSTANCE, "card_profile").mutate_row(PROFILE_KEY, [SetCell("risk", b"score", value(n).encode())])
    print(f"  write {n}: risk:score {value(n)} at {stamp(datetime.datetime.now(UTC))} UTC ({why})", flush=True)

elif step == "collect":
    last, seconds = int(sys.argv[2]), float(sys.argv[3])
    http = session()
    start, arrived, done_at = time.time(), {}, None
    print(f"  pulling from {stamp(datetime.datetime.now(UTC))} UTC for up to {seconds:.0f} s", flush=True)
    while time.time() - start < seconds:
        for published, msg, received in pull(http, 20):
            v = msg.get("value", "")
            applied = datetime.datetime.fromtimestamp(int(msg["timestamp"]) / 1e6, UTC)
            print(f"    message: {msg.get('columnFamily')}:{msg.get('column')} = {v}, cell written {stamp(applied)},"
                  f" published {stamp(published)} UTC ({(published - applied).total_seconds():.0f} s later)", flush=True)
            if v.startswith("0.5") and len(v) == 5:
                arrived.setdefault(int(v[3:]), published)
        if done_at is None and all(n in arrived for n in range(1, last + 1)):
            done_at = time.time()
        if done_at and time.time() - done_at > 60:
            break
    print(f"  stopped pulling at {stamp(datetime.datetime.now(UTC))} UTC, {time.time() - start:.0f} s after the pull began")
    for n in range(0, last + 1):
        when = arrived.get(n)
        print(f"  write {n} ({value(n)}): " + (f"delivered, published {stamp(when)} UTC" if when else "NOT delivered"))

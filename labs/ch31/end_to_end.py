"""Chapter 31: Fernhollow end to end. One payment for a test card followed through everything the book built, the
risk alert from a change stream, and the bad-day drills. The test card is 0031: it is not one of the 200 cards.

Usage: python labs/ch31/end_to_end.py <step>
  follow        the payment: write, count, the fraud check's three reads, the merchant totals catching up
  teams         the fraud team through fraud_view, and SQL on the logical view card_risk (needs FRAUD_TOKEN)
  wait-stream   change the test card's score every 20 s until the first alert arrives (the pipeline is warming up)
  alert         the score jumps: time from the write to the message
  counter       how an AddToCell on the aggregate family vel shows in the stream (the open question)
  late SECONDS  pull the subscription again: did anything arrive late?
  counter-ignored  the same with the family vel ignored by the job (a second job)
  dlq           what the template put in its dead-letter folder
  protect       drill 1: a schema change gone wrong, caught by deletion protection
  checksum T    rows and a checksum of a table (for the restore drill)
  cleanup       remove everything the lab added for the test card, and wait for merchant_daily to drop it
"""
import base64
import datetime
import hashlib
import json
import os
import sys
import time

import google.auth
import google.oauth2.credentials
from google.api_core import exceptions
from google.auth.transport.requests import AuthorizedSession
from google.cloud import bigtable_admin_v2 as adm
from google.cloud.bigtable.data import AddToCell, BigtableDataClient, DeleteAllFromRow, ReadRowsQuery, RowRange, SetCell
from google.cloud.bigtable.data.row_filters import FamilyNameRegexFilter

from rowkey import keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE, PROJECT

CARD = "0031"
PROFILE_KEY = keys.profile_key(CARD)
MERCHANT = "m-900"  # not one of the 40 merchants (m-001 to m-040): the test row in merchant_daily is its own
SUB = f"projects/{PROJECT}/subscriptions/rowkey-ch31-risk-sub"
BUCKET = f"{PROJECT}-rowkey-ch31"
UTC = datetime.timezone.utc
step = sys.argv[1]


def now() -> datetime.datetime:
    return datetime.datetime.now(UTC)


def stamp(t: datetime.datetime) -> str:
    return t.strftime("%H:%M:%S.%f")[:-3]


def ms(t0: float) -> str:
    return f"{(time.perf_counter() - t0) * 1000:.0f} ms"


def session() -> AuthorizedSession:
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return AuthorizedSession(creds)


def pull(http: AuthorizedSession, seconds: float) -> list[tuple[datetime.datetime, dict, datetime.datetime]]:
    """Pull the alert subscription for up to `seconds`; returns (publish time, message, time received here)."""
    out, deadline = [], time.time() + seconds
    while time.time() < deadline:
        r = http.post(f"https://pubsub.googleapis.com/v1/{SUB}:pull", json={"maxMessages": 100}, timeout=30)
        r.raise_for_status()
        got = r.json().get("receivedMessages", [])
        if got:
            received = now()
            http.post(f"https://pubsub.googleapis.com/v1/{SUB}:acknowledge", json={"ackIds": [m["ackId"] for m in got]}, timeout=30)
            for m in got:
                published = datetime.datetime.fromisoformat(m["message"]["publishTime"].replace("Z", "+00:00"))
                out.append((published, json.loads(base64.b64decode(m["message"]["data"])), received))
        elif out:
            break
    return out


def show_message(msg: dict) -> str:
    keep = ("rowKey", "modType", "columnFamily", "column", "value", "commitTimestamp", "timestamp")
    return json.dumps({k: msg[k] for k in keep if k in msg})


if step == "follow":
    with data_client() as client:
        payments, profiles = client.get_table(INSTANCE, "payments"), client.get_table(INSTANCE, "card_profile")
        # the test card's profile, as the card system would have written it when the card was issued
        profiles.mutate_row(PROFILE_KEY, [SetCell("profile", b"segment", b"standard"), SetCell("profile", b"limit", keys.pence_to_bytes(300_000)),
                                          SetCell("profile", b"opened", b"2026-12-17"), SetCell("profile", b"status", b"active"),
                                          SetCell("risk", b"score", b"0.12"), SetCell("risk", b"reason", b"none"), SetCell("risk", b"model", b"fraud-v3")])
        print(f"test card {CARD}: profile and a risk score of 0.12 written to card_profile")

        when = now()
        cells = {"amount": keys.pence_to_bytes(2_750), "currency": b"GBP", "merchant": MERCHANT.encode(), "mcc": b"5812",
                 "channel": b"contactless", "country": b"GB", "status": b"approved"}
        key = keys.payment_key(CARD, keys.to_ms(when))
        t0 = time.perf_counter()
        payments.mutate_row(key, [SetCell("tx", n, v, timestamp_micros=keys.to_ms(when) * 1000) for n, v in cells.items()])
        print(f"1. the payment (Q1): 27.50 GBP at {MERCHANT}, written to payments as {key.decode()} in {ms(t0)}")
        written = time.perf_counter()

        bucket, bucket_ts = keys.velocity_bucket(when)
        t0 = time.perf_counter()
        profiles.mutate_row(PROFILE_KEY, [AddToCell("vel", bucket, 1, timestamp_micros=bucket_ts)])
        print(f"2. the fraud counter (Q4): AddToCell vel:{bucket.decode()} +1 in {ms(t0)}")

        print("3. the fraud check's three reads:")
        t0 = time.perf_counter()
        latest = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(keys.card_prefix(CARD), keys.prefix_end(keys.card_prefix(CARD))), limit=5))
        print(f"   latest payments of the card (Q2): {len(latest)} row(s), newest {keys.from_ms(keys.parse_payment_key(latest[0].row_key)[1]):%H:%M:%S}, {ms(t0)}")
        t0 = time.perf_counter()
        prof = profiles.read_row(PROFILE_KEY, row_filter=FamilyNameRegexFilter("profile|risk"))
        got = {f"{c.family}:{c.qualifier.decode()}": c.value for c in prof.cells}
        print(f"   the profile and risk score (Q5): status {got['profile:status'].decode()}, limit {keys.pence_from_bytes(got['profile:limit'])},"
              f" score {got['risk:score'].decode()}, {ms(t0)}")
        t0 = time.perf_counter()
        vel = profiles.read_row(PROFILE_KEY, row_filter=FamilyNameRegexFilter("vel"))
        print(f"   payments in the last 10 minutes (Q4): {sum(keys.pence_from_bytes(c.value) for c in vel.cells)}, {ms(t0)}")
        print(f"   from the payment's write to the end of the fraud check: {(time.perf_counter() - written) * 1000:.0f} ms")

        sql = "SELECT payments, pence FROM merchant_daily WHERE merchant = @m AND day = @d"
        t0 = time.perf_counter()
        while True:
            rows = [dict(r.fields) for r in client.execute_query(sql, INSTANCE, parameters={"m": MERCHANT, "d": f"{when:%Y-%m-%d}"})]
            if rows or time.perf_counter() - t0 > 120:
                break
            time.sleep(0.5)
        print(f"4. merchant_daily (Q6) showed {MERCHANT} on {when:%Y-%m-%d}: {rows} {time.perf_counter() - written:.1f} s after the write")

elif step == "teams":
    fraud = BigtableDataClient(project=PROJECT, credentials=google.oauth2.credentials.Credentials(token=os.environ["FRAUD_TOKEN"]))
    with fraud:
        view = fraud.get_authorized_view(INSTANCE, "card_profile", "fraud_view")
        row = view.read_row(PROFILE_KEY)
        shown = [f"{c.family}:{c.qualifier.decode()}={keys.pence_from_bytes(c.value) if c.family == 'vel' else c.value.decode()}" for c in row.cells]
        print(f"5. the fraud team (rowkey-fraud) through fraud_view: {', '.join(shown)}  (no profile family)")
        try:
            fraud.get_table(INSTANCE, "card_profile").read_row(PROFILE_KEY)
            print("   the same identity on the table: ALLOWED (unexpected)")
        except exceptions.PermissionDenied as err:
            print(f"   the same identity on the table: REFUSED ({err.message})")
        rows = [dict(r.fields) for r in fraud.execute_query("SELECT card_id, score, reason FROM card_risk WHERE card_id = @c", INSTANCE, parameters={"c": CARD})]
        print(f"6. SQL on the logical view card_risk, with the reader grant on the view only: {rows}")

elif step == "wait-stream":
    # The pipeline reports Running a few minutes before it reads the stream. Write, pull, repeat.
    http = session()
    start = time.time()
    with data_client() as client:
        profiles = client.get_table(INSTANCE, "card_profile")
        n = 0
        while time.time() - start < 900:
            n += 1
            profiles.mutate_row(PROFILE_KEY, [SetCell("risk", b"score", f"0.1{n % 10}".encode())])
            got = pull(http, 20)
            if got:
                print(f"the first alert arrived {time.time() - start:.0f} s after this step began ({n} score change(s) written)")
                pull(http, 10)  # drain anything else from the warm-up
                break
        else:
            print("no alert in 15 minutes")
            sys.exit(1)

elif step == "alert":
    http = session()
    with data_client() as client:
        profiles = client.get_table(INSTANCE, "card_profile")
        written = now()
        profiles.mutate_row(PROFILE_KEY, [SetCell("risk", b"score", b"0.91"), SetCell("risk", b"reason", b"velocity"),
                                          SetCell("profile", b"status", b"review")])
        returned = now()
        print(f"the fraud model writes ONE mutation for card {CARD}: risk:score 0.12 -> 0.91, risk:reason velocity, "
              f"profile:status review (write returned at {stamp(returned)} on this machine)")
        got = pull(http, 30)
        print(f"{len(got)} message(s) on the alert topic:")
        for published, msg, received in got:
            applied = datetime.datetime.fromtimestamp(int(msg["timestamp"]) / 1e6, UTC)  # the cell's time, set by Bigtable
            print(f"    {show_message(msg)}")
            print(f"      cell written {stamp(applied)} (Bigtable's clock), published {stamp(published)} (Pub/Sub's clock):"
                  f" {(published - applied).total_seconds():.2f} s; received here {(received - returned).total_seconds():.2f} s after the write returned")
        if not any(m.get("columnFamily") == "profile" for _, m, _ in got):
            print("    nothing from family profile: the job ignores it (bigtableChangeStreamIgnoreColumnFamilies=profile)")

elif step == "counter":
    http = session()
    with data_client() as client:
        profiles = client.get_table(INSTANCE, "card_profile")
        bucket, bucket_ts = keys.velocity_bucket(now())
        profiles.mutate_row(PROFILE_KEY, [AddToCell("vel", bucket, 1, timestamp_micros=bucket_ts)])
        print(f"(a) a mutation with only an AddToCell: vel:{bucket.decode()} +1, written at {stamp(now())}")
        got = pull(http, 45)
        print(f"    messages in 45 s: {len(got)}" + "".join(f"\n    {show_message(m)}" for _, m, _ in got))
        profiles.mutate_row(PROFILE_KEY, [SetCell("risk", b"reason", b"velocity-check"), AddToCell("vel", bucket, 1, timestamp_micros=bucket_ts)])
        print(f"(b) ONE mutation with a SetCell on risk:reason AND an AddToCell on vel, written at {stamp(now())}")
        got = pull(http, 45)
        print(f"    messages in 45 s: {len(got)}" + "".join(f"\n    {show_message(m)}" for _, m, _ in got))
        profiles.mutate_row(PROFILE_KEY, [SetCell("risk", b"reason", b"after-the-counter")])
        print(f"(c) a plain SetCell again, to show the job is still running, written at {stamp(now())}")
        got = pull(http, 45)
        print(f"    messages in 45 s: {len(got)}" + "".join(f"\n    {show_message(m)}" for _, m, _ in got))
        row = profiles.read_row(PROFILE_KEY, row_filter=FamilyNameRegexFilter("vel"))
        print(f"    the counter in the table: {', '.join(f'vel:{c.qualifier.decode()}={keys.pence_from_bytes(c.value)}' for c in row.cells)}")

elif step == "late":
    got = pull(session(), float(sys.argv[2]))
    print(f"messages that arrived late, pulled for {sys.argv[2]} s: {len(got)}" + "".join(f"\n    {show_message(m)}" for _, m, _ in got))

elif step == "counter-ignored":
    http = session()
    with data_client() as client:
        profiles = client.get_table(INSTANCE, "card_profile")
        bucket, bucket_ts = keys.velocity_bucket(now())
        profiles.mutate_row(PROFILE_KEY, [AddToCell("vel", bucket, 1, timestamp_micros=bucket_ts)])
        print(f"(d) with vel ignored too: an AddToCell vel:{bucket.decode()} +1, written at {stamp(now())}")
        time.sleep(5)
        profiles.mutate_row(PROFILE_KEY, [SetCell("risk", b"score", b"0.95")])
        print(f"(e) then a plain SetCell risk:score 0.95, written at {stamp(now())}")
        got = pull(http, 60)
        print(f"    messages in 60 s: {len(got)}" + "".join(f"\n    {show_message(m)}" for _, m, _ in got))

elif step == "dlq":
    http = session()
    r = http.get(f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o", params={"prefix": "dlq/"}, timeout=30)
    r.raise_for_status()
    items = r.json().get("items", [])
    print(f"objects under gs://<bucket>/dlq/: {len(items)}")
    for o in items:
        print(f"    {o['name']}  ({o['size']} bytes)")
        if int(o["size"]) == 0:
            continue
        body = http.get(f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o/{o['name'].replace('/', '%2F')}", params={"alt": "media"}, timeout=30).text
        for line in body.splitlines()[:4]:
            try:
                rec = json.loads(line)
            except ValueError:
                print(f"      {line[:300]}")
                continue
            print(f"      error: {str(rec.get('error_message', rec.get('errorMessage', '')))[:300]}")
            print(f"      message: {str(rec.get('message', rec))[:600]}")

elif step == "protect":
    admin = admin_client().table_admin_client
    name = schema.table_name("ch31_drill")
    schema.drop_table(admin_client(), "ch31_drill")
    admin.create_table(parent=schema.PARENT, table_id="ch31_drill", table=adm.Table(
        column_families={"profile": schema.family(schema.keep_versions(1)), "risk": schema.family(schema.keep_versions(5)),
                         "vel": schema.sum_family(schema.keep_days(1))}, deletion_protection=True))
    with data_client() as client:
        t = client.get_table(INSTANCE, "ch31_drill")
        for card in ("1042", "2718", "3141"):
            t.mutate_row(keys.profile_key(card), [SetCell("risk", b"score", b"0.20"), SetCell("profile", b"status", b"active")])
    print("table ch31_drill: families profile, risk, vel; 3 rows; deletion protection ON")
    print("a change script that should have dropped an unused family drops 'risk' instead:")
    try:
        admin.modify_column_families(name=name, modifications=[adm.ModifyColumnFamiliesRequest.Modification(id="risk", drop=True)])
        print("    ALLOWED (the family is gone)")
    except exceptions.GoogleAPICallError as err:
        print(f"    REFUSED: {type(err).__name__}: {err.message}")
    print("... and then tries to delete the table:")
    try:
        admin.delete_table(name=name)
        print("    ALLOWED")
    except exceptions.GoogleAPICallError as err:
        print(f"    REFUSED: {type(err).__name__}: {err.message}")
    t = admin.get_table(name=name)
    print(f"afterwards: families {sorted(t.column_families)}; the 3 rows are still there")

elif step == "checksum":
    table_id = sys.argv[2]
    with data_client() as client:
        rows = client.get_table(INSTANCE, table_id).read_rows(ReadRowsQuery())
    h = hashlib.sha256()
    for row in rows:
        for c in row.cells:
            h.update(row.row_key + c.family.encode() + c.qualifier + c.value)
    print(f"{table_id}: {len(rows)} rows, {sum(len(r.cells) for r in rows)} cells, checksum {h.hexdigest()[:16]}")

elif step == "cleanup":
    with data_client() as client:
        payments, profiles = client.get_table(INSTANCE, "payments"), client.get_table(INSTANCE, "card_profile")
        mine = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(keys.card_prefix(CARD), keys.prefix_end(keys.card_prefix(CARD)))))
        for row in mine:
            payments.mutate_row(row.row_key, [DeleteAllFromRow()])
        profiles.mutate_row(PROFILE_KEY, [DeleteAllFromRow()])
        left = len(payments.read_rows(ReadRowsQuery(row_ranges=RowRange(keys.card_prefix(CARD), keys.prefix_end(keys.card_prefix(CARD))))))
        print(f"test card {CARD}: {len(mine)} payment row(s) and the card_profile row deleted; payment rows left: {left};"
              f" card_profile row left: {profiles.read_row(PROFILE_KEY) is not None}")
        sql = "SELECT payments FROM merchant_daily WHERE merchant = @m"
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 120:
            rows = list(client.execute_query(sql, INSTANCE, parameters={"m": MERCHANT}))
            if not rows:
                break
            time.sleep(0.5)
        print(f"merchant_daily: {MERCHANT} {'gone' if not rows else 'STILL THERE'} after {time.perf_counter() - t0:.1f} s")
        total = list(client.execute_query("SELECT SUM(payments) AS n FROM merchant_daily", INSTANCE))[0]["n"]
        print(f"merchant_daily now counts {total:,} payments")

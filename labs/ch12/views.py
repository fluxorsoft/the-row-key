"""Chapter 12: three kinds of view. An authorized view for the fraud team, a logical view for analysts, and a
continuous materialized view that keeps the merchants' daily totals up to date."""
import datetime
import os
import sys
import time

import google.oauth2.credentials
from google.api_core import exceptions
from google.cloud import bigtable_admin_v2 as adm
from google.cloud.bigtable.data import (AddToCell, BigtableDataClient, DeleteAllFromFamily, DeleteAllFromRow,
                                        MutationsExceptionGroup, ReadRowsQuery, RowMutationEntry, SetCell)
from google.cloud.bigtable.data.execute_query import SqlType
from google.iam.v1 import policy_pb2

from rowkey import data, keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE, PROJECT

FRAUD_VIEW, CARD_RISK, MERCHANT_DAILY, BY_MERCHANT = "fraud_view", "card_risk", "merchant_daily", "ch12_by_merchant"
FRAUD_SA = f"serviceAccount:rowkey-fraud@{PROJECT}.iam.gserviceaccount.com"
PROFILE = schema.table_name("card_profile")
MIDNIGHT = int(datetime.datetime.now(keys.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * 1_000_000

CARD_RISK_SQL = """SELECT SPLIT(CAST(_key AS STRING), '#')[OFFSET(1)] AS card_id,
       CAST(CAST(risk['score'] AS STRING) AS FLOAT64) AS score,
       CAST(risk['reason'] AS STRING) AS reason
FROM `card_profile`"""

MERCHANT_DAILY_SQL = """SELECT CAST(tx['merchant'] AS STRING) AS merchant,
       FORMAT_TIMESTAMP('%Y-%m-%d', TIMESTAMP_MILLIS(9999999999999 - CAST(SPLIT(CAST(_key AS STRING), '#')[OFFSET(2)] AS INT64))) AS day,
       COUNT(*) AS payments,
       SUM(TO_INT64(tx['amount'])) AS pence
FROM `payments`
GROUP BY merchant, day"""

step = sys.argv[1]
admin = admin_client()
tables, instances = admin.table_admin_client, admin.instance_admin_client


def attempt(who: str, what: str, fn) -> bool:
    try:
        print(f"ALLOWED  {who:<6} {what}: {str(fn())[:150]}")
        return True
    except MutationsExceptionGroup as group:
        cause = group.exceptions[0].__cause__
        print(f"REFUSED  {who:<6} {what}: {group.message} First: {type(cause).__name__}: {str(getattr(cause, 'message', cause))[:170]}")
    except Exception as err:  # noqa: BLE001
        print(f"REFUSED  {who:<6} {what}: {type(err).__name__}: {str(getattr(err, 'message', err))[:210]}")
    return False


def rows_of(client, sql: str, **params):
    # a Python float has no single SQL type (FLOAT32 or FLOAT64), so it is named; the others are inferred
    types = {name: SqlType.Float64() for name, value in params.items() if isinstance(value, float)}
    return [dict(r.fields) for r in client.execute_query(sql, INSTANCE, parameters=params or None, parameter_types=types or None)]


def grant(service, resource: str, role: str) -> None:
    """Add one binding to a resource's own policy, keeping whatever is already there."""
    policy = service.get_iam_policy(request={"resource": resource})
    if not any(b.role == role and FRAUD_SA in b.members for b in policy.bindings):
        policy.bindings.append(policy_pb2.Binding(role=role, members=[FRAUD_SA]))
        service.set_iam_policy(request={"resource": resource, "policy": policy})


if step == "fresh":
    for label, fn in [(FRAUD_VIEW, lambda: tables.delete_authorized_view(name=f"{PROFILE}/authorizedViews/{FRAUD_VIEW}")),
                      (CARD_RISK, lambda: instances.delete_logical_view(name=f"{schema.PARENT}/logicalViews/{CARD_RISK}")),
                      (MERCHANT_DAILY, lambda: instances.delete_materialized_view(name=f"{schema.PARENT}/materializedViews/{MERCHANT_DAILY}"))]:
        try:
            fn()
            print(f"deleted {label}")
        except exceptions.NotFound:
            print(f"{label}: not there")

elif step == "create":
    start = time.perf_counter()
    try:
        # every row of card_profile, but only the families risk and vel (any column in them)
        any_column = adm.AuthorizedView.FamilySubsets(qualifier_prefixes=[b""])
        view = adm.AuthorizedView(subset_view=adm.AuthorizedView.SubsetView(
            row_prefixes=[b""], family_subsets={"risk": any_column, "vel": any_column}))
        tables.create_authorized_view(parent=PROFILE, authorized_view_id=FRAUD_VIEW, authorized_view=view).result(timeout=120)
        print(f"authorized view {FRAUD_VIEW} on card_profile: created in {time.perf_counter() - start:.1f} s")
    except exceptions.AlreadyExists:
        print(f"authorized view {FRAUD_VIEW}: already there")
    start = time.perf_counter()
    try:
        instances.create_logical_view(parent=schema.PARENT, logical_view_id=CARD_RISK,
                                      logical_view=adm.LogicalView(query=CARD_RISK_SQL)).result(timeout=120)
        print(f"logical view {CARD_RISK}: created in {time.perf_counter() - start:.1f} s")
    except exceptions.AlreadyExists:
        print(f"logical view {CARD_RISK}: already there")
    print("    " + CARD_RISK_SQL.replace("\n", "\n    "))
    start = time.perf_counter()
    try:
        instances.create_materialized_view(parent=schema.PARENT, materialized_view_id=MERCHANT_DAILY,
                                           materialized_view=adm.MaterializedView(query=MERCHANT_DAILY_SQL)).result(timeout=900)
        print(f"materialized view {MERCHANT_DAILY}: created in {time.perf_counter() - start:.0f} s")
    except exceptions.AlreadyExists:
        print(f"materialized view {MERCHANT_DAILY}: already there")
    print("    " + MERCHANT_DAILY_SQL.replace("\n", "\n    "))

elif step == "grant-logical-view":
    grant(instances, f"{schema.PARENT}/logicalViews/{CARD_RISK}", "roles/bigtable.reader")
    print(f"granted roles/bigtable.reader on logical view {CARD_RISK} (set_iam_policy: gcloud has no command for it)")

elif step == "who-holds-what":
    for label, service, resource in [("instance", instances, schema.PARENT), ("table card_profile", tables, PROFILE),
                                     (f"authorized view {FRAUD_VIEW}", tables, f"{PROFILE}/authorizedViews/{FRAUD_VIEW}"),
                                     (f"logical view {CARD_RISK}", instances, f"{schema.PARENT}/logicalViews/{CARD_RISK}"),
                                     (f"materialized view {MERCHANT_DAILY}", instances, f"{schema.PARENT}/materializedViews/{MERCHANT_DAILY}")]:
        roles = [b.role for b in service.get_iam_policy(request={"resource": resource}).bindings if FRAUD_SA in b.members]
        print(f"    rowkey-fraud on {label:<34} {', '.join(r.replace(PROJECT, 'your-project-id') for r in roles) or '(nothing)'}")

elif step == "fraud":
    # the fraud team's own identity: a short-lived token from the environment, never printed, never stored
    fraud_login = google.oauth2.credentials.Credentials(token=os.environ["FRAUD_TOKEN"])
    with BigtableDataClient(project=PROJECT, credentials=fraud_login) as fraud, data_client() as owner:
        table = fraud.get_table(INSTANCE, "card_profile")
        view = fraud.get_authorized_view(INSTANCE, "card_profile", FRAUD_VIEW)
        deadline = time.time() + 240
        start = time.time()
        while True:  # a new grant can take a couple of minutes to arrive
            try:
                view.read_row(keys.profile_key("1042"))
                break
            except exceptions.PermissionDenied:
                if time.time() > deadline:
                    raise
                time.sleep(5)
        print(f"(the grants were in force {time.time() - start:.0f} s after this step started)")

        def read(target, key=keys.profile_key("1042")):
            row = target.read_row(key)
            shown = [f"{c.family}:{c.qualifier.decode()}={keys.pence_from_bytes(c.value) if c.qualifier == b'limit' else c.value.decode()}" for c in row.cells]
            return f"{row.row_key.decode()}: " + ", ".join(shown)

        attempt("fraud", "read card 1042 from the TABLE", lambda: read(table))
        attempt("fraud", "read card 1042 through the view", lambda: read(view))
        attempt("owner", "read card 1042 from the table", lambda: read(owner.get_table(INSTANCE, "card_profile")))
        new_score = [SetCell("risk", b"score", b"0.87", timestamp_micros=MIDNIGHT), SetCell("risk", b"reason", b"velocity", timestamp_micros=MIDNIGHT)]
        card = keys.profile_key("0000")  # a card of the lab's own, removed below
        attempt("fraud", "write a risk score for card 0000 through the view", lambda: view.mutate_row(card, new_score) or "written")
        attempt("fraud", "count a payment for card 0000 (AddToCell on vel)", lambda: view.mutate_row(card, [AddToCell("vel", b"pay#202612171430", 1, timestamp_micros=MIDNIGHT)]) or "written")
        attempt("fraud", "set profile:status through the view", lambda: view.mutate_row(card, [SetCell("profile", b"status", b"blocked")]))
        attempt("fraud", "a batch of two rows, one of them with a profile column", lambda: view.bulk_mutate_rows([
            RowMutationEntry(keys.profile_key("0001"), new_score),
            RowMutationEntry(keys.profile_key("0002"), [SetCell("profile", b"status", b"blocked")])]))
        attempt("fraud", "was the good row of that batch written? read card 0001", lambda: read(view, keys.profile_key("0001")))
        attempt("fraud", "scan the view, 2 rows", lambda: [r.row_key.decode() + " " + "/".join(sorted({c.family for c in r.cells})) for r in view.read_rows(ReadRowsQuery(limit=2))])
        attempt("fraud", "delete the whole row of card 0000 through the view", lambda: view.mutate_row(card, [DeleteAllFromRow()]))
        attempt("fraud", "delete its own families from that row", lambda: view.mutate_row(card, [DeleteAllFromFamily("risk"), DeleteAllFromFamily("vel")]) or "deleted")
        attempt("fraud", "SQL on the table card_profile", lambda: rows_of(fraud, "SELECT _key FROM card_profile LIMIT 1"))
        attempt("fraud", f"SQL on the logical view {CARD_RISK}", lambda: rows_of(fraud, f"SELECT * FROM {CARD_RISK} ORDER BY score DESC LIMIT 2"))
        attempt("fraud", f"SQL on the materialized view {MERCHANT_DAILY}", lambda: rows_of(fraud, f"SELECT * FROM {MERCHANT_DAILY} LIMIT 1"))
        for leftover in ("0000", "0001", "0002"):
            owner.get_table(INSTANCE, "card_profile").mutate_row(keys.profile_key(leftover), [DeleteAllFromRow()])

elif step == "logical":
    with data_client() as client:
        print("the five cards with the highest score, through the view:")
        for row in rows_of(client, f"SELECT card_id, score, reason FROM {CARD_RISK} ORDER BY score DESC LIMIT 5"):
            print(f"    card {row['card_id']}  score {row['score']:.2f}  reason {row['reason']}")
        print(f"cards with a score of 0.30 or more: {rows_of(client, f'SELECT COUNT(*) AS n FROM {CARD_RISK} WHERE score >= @floor', floor=0.3)[0]['n']}")
        attempt("owner", "ask the view for a column it does not show (profile)", lambda: rows_of(client, f"SELECT profile FROM {CARD_RISK} LIMIT 1"))
        attempt("owner", "read the logical view with the data API", lambda: client.get_table(INSTANCE, CARD_RISK).read_rows(ReadRowsQuery(limit=1)))

elif step == "materialized":
    with data_client() as client:
        start = time.perf_counter()
        while True:  # a new view fills in the background
            try:
                groups = rows_of(client, f"SELECT COUNT(*) AS n, SUM(payments) AS payments, SUM(pence) AS pence FROM {MERCHANT_DAILY}")[0]
                if groups["payments"] and groups["payments"] >= 53_924:
                    break
            except exceptions.GoogleAPICallError as err:
                print(f"    not ready: {type(err).__name__}: {err.message[:120]}")
            time.sleep(10)
        print(f"the view holds every payment {time.perf_counter() - start:.0f} s after this step started: "
              f"{groups['n']:,} rows (merchant, day), {groups['payments']:,} payments, {groups['pence']:,} pence")
        direct = rows_of(client, "SELECT COUNT(*) AS payments, SUM(TO_INT64(tx['amount'])) AS pence FROM payments")[0]
        print(f"the same totals straight from the table:        {direct['payments']:,} payments, {direct['pence']:,} pence")
        print("m-007 on the last three days (Q6):")
        for row in rows_of(client, f"SELECT day, payments, pence FROM {MERCHANT_DAILY} WHERE merchant = 'm-007' ORDER BY day DESC LIMIT 3"):
            print(f"    {row['day']}  {row['payments']:>3} payments  {row['pence'] / 100:>9,.2f}")
        from rowkey import timing
        slow = "SELECT COUNT(*) AS payments, SUM(TO_INT64(tx['amount'])) AS pence FROM payments WHERE CAST(tx['merchant'] AS STRING) = 'm-007'"
        results = timing.compare({
            "Q6 one merchant's days, from the view": lambda: rows_of(client, f"SELECT day, payments, pence FROM {MERCHANT_DAILY} WHERE merchant = 'm-007'"),
            "the same total worked out from payments": lambda: rows_of(client, slow),
        }, 10, warm_up=1)
        for label, m in results.items():
            print(timing.line(label, m))
        # the view is also a table of its own: the data API can read it
        view = client.get_materialized_view(INSTANCE, MERCHANT_DAILY)
        print("the first two rows of the view through the data API (its row key is built from the GROUP BY columns):")
        for row in view.read_rows(ReadRowsQuery(limit=2)):
            print(f"    key {row.row_key!r}")
            for c in row.cells:
                print(f"        {c.family}:{c.qualifier.decode():<9} {c.value!r}")
        attempt("owner", "write to the view", lambda: view.mutate_row(b"x", [SetCell("default", b"pence", b"1")]))

elif step == "catch-up":
    with data_client() as client:
        payments = client.get_table(INSTANCE, "payments")
        now = datetime.datetime.now(keys.UTC)
        p = data.Payment("0000", keys.to_ms(now), 4_200, "GBP", "m-001", "5411", "chip", "GB", "approved")
        sql = f"SELECT payments, pence FROM {MERCHANT_DAILY} WHERE merchant = 'm-001' AND day = @day"

        def wait_for(expected):
            start = time.perf_counter()
            while True:
                got = rows_of(client, sql, day=p.day)
                if (got[0]["payments"] if got else 0) == expected:
                    return time.perf_counter() - start, got
                if time.perf_counter() - start > 600:
                    return None, got
                time.sleep(0.5)

        before = rows_of(client, sql, day=p.day)
        base = before[0]["payments"] if before else 0
        print(f"m-001 on {p.day} in the view before: {before or 'no row'}")
        cells = {"amount": keys.pence_to_bytes(p.amount), "currency": p.currency, "merchant": p.merchant, "mcc": p.mcc,
                 "channel": p.channel, "country": p.country, "status": p.status}
        payments.mutate_row(p.key, [SetCell("tx", n, v, timestamp_micros=p.epoch_ms * 1000) for n, v in cells.items()])
        took, got = wait_for(base + 1)
        print(f"a payment of 42.00 at m-001 written to payments; the view showed it after {took:.1f} s: {got}")
        delays = []
        for i in range(1, 6):  # five more, to see how steady the delay is
            payments.mutate_row(keys.payment_key("0000", p.epoch_ms + i), [SetCell("tx", n, v, timestamp_micros=p.epoch_ms * 1000) for n, v in cells.items()])
            delays.append(wait_for(base + 1 + i)[0])
        print(f"five more payments, one at a time; delay until the view counted each: {', '.join(f'{d:.1f} s' for d in delays)}")
        for i in range(6):
            payments.mutate_row(keys.payment_key("0000", p.epoch_ms + i), [DeleteAllFromRow()])
        took, got = wait_for(base)
        print(f"the six test payments deleted from payments; the view was back to {got or 'no row'} after {took:.1f} s")

elif step == "index":
    # the other use of a materialized view: the same payments under another key (an asynchronous secondary index)
    from rowkey import timing

    name = f"{schema.PARENT}/materializedViews/{BY_MERCHANT}"
    by_merchant = """SELECT CAST(tx['merchant'] AS STRING) AS merchant, _key AS payment, TO_INT64(tx['amount']) AS pence
FROM `payments`
ORDER BY merchant, payment"""
    print("    " + by_merchant.replace("\n", "\n    "))
    try:
        instances.delete_materialized_view(name=name)
    except exceptions.NotFound:
        pass
    start = time.perf_counter()
    instances.create_materialized_view(parent=schema.PARENT, materialized_view_id=BY_MERCHANT,
                                       materialized_view=adm.MaterializedView(query=by_merchant)).result(timeout=900)
    print(f"a second materialized view on payments, {BY_MERCHANT}: created in {time.perf_counter() - start:.0f} s")
    with data_client() as client:
        while rows_of(client, f"SELECT COUNT(*) AS n FROM {BY_MERCHANT}")[0]["n"] < 53_924:
            time.sleep(10)
        print(f"it holds all 53,924 payments {time.perf_counter() - start:.0f} s after the create call")
        view = client.get_materialized_view(INSTANCE, BY_MERCHANT)
        first = view.read_rows(ReadRowsQuery(limit=1))[0]
        print(f"its first row key: {first.row_key!r}  (the merchant now leads the key)")
        indexed = f"SELECT payment, pence FROM {BY_MERCHANT} WHERE merchant = 'm-007'"
        scanned = "SELECT _key AS payment, TO_INT64(tx['amount']) AS pence FROM payments WHERE CAST(tx['merchant'] AS STRING) = 'm-007'"
        print(f"payments at m-007: {len(rows_of(client, indexed)):,} through the index, {len(rows_of(client, scanned)):,} by scanning payments")
        results = timing.compare({"payments at m-007, through the index": lambda: rows_of(client, indexed),
                                  "payments at m-007, scanning all 53,924": lambda: rows_of(client, scanned)}, 10, warm_up=1)
        for label, m in results.items():
            print(timing.line(label, m))
    instances.delete_materialized_view(name=name)
    print(f"deleted {BY_MERCHANT} (the design keeps one materialized view)")

elif step == "list":
    for listed in tables.list_authorized_views(parent=PROFILE):
        view = tables.get_authorized_view(request=adm.GetAuthorizedViewRequest(name=listed.name, view=adm.AuthorizedView.ResponseView.FULL))
        subset = view.subset_view
        print(f"authorized view    {view.name.split('/')[-1]:<15} on card_profile: row prefixes {[p.decode() for p in subset.row_prefixes]}, families {sorted(subset.family_subsets)}")
    for view in instances.list_logical_views(parent=schema.PARENT):
        print(f"logical view       {view.name.split('/')[-1]}")
    for view in instances.list_materialized_views(parent=schema.PARENT):
        print(f"materialized view  {view.name.split('/')[-1]}")

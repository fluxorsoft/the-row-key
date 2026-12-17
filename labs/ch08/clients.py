"""Chapter 8: the Python client. Two clients, timeouts and retries, app profiles, a call that fails, batching."""
import sys
import time

from google.api_core import exceptions
from google.cloud import bigtable_admin_v2 as adm
from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, SetCell
from google.cloud.bigtable.data.row_filters import CellsRowLimitFilter

from rowkey import data, keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

BATCH_TABLE, PROFILE = "ch08_batch", "ch08-reports"
step = sys.argv[1]
admin = admin_client()


def failure(label: str, fn) -> None:
    start = time.perf_counter()
    try:
        fn()
        print(f"{label}: no error")
    except Exception as err:  # noqa: BLE001  (the lab wants to show whatever comes back)
        message = str(getattr(err, "message", err)).replace("\n", " ")
        print(f"{label}:\n    {type(err).__name__} after {time.perf_counter() - start:.2f} s: {message[:230]}")


if step == "two-clients":
    with data_client() as client:
        table = client.get_table(INSTANCE, "payments")
        print(f"data client   {type(client).__name__:<28} talks to {client._gapic_client.transport.host}")
        print(f"    a table from it can: {', '.join(n for n in dir(table) if not n.startswith('_') and callable(getattr(table, n)))}")
    for service, things in ((admin.table_admin_client, "tables, column families, authorized views, backups"),
                            (admin.instance_admin_client, "instances, clusters, app profiles, logical and materialized views")):
        verbs = sorted({n.split("_")[0] for n in dir(service) if not n.startswith("_") and "_" in n and n.split("_")[0] in
                        ("create", "delete", "update", "modify", "drop", "list", "get", "undelete", "check", "generate")})
        print(f"admin client  {type(service).__name__:<28} talks to {service.transport.host}\n    it can {', '.join(verbs)}: {things}")
    print("the data client has no create_table; the admin client has no read_rows. Two APIs, two sets of permissions:")
    print("    data:  bigtable.tables.readRows, bigtable.tables.mutateRows, ...   (role: Bigtable User)")
    print("    admin: bigtable.tables.create, bigtable.tables.update, ...          (role: Bigtable Administrator or a custom one)")

elif step == "first-call":
    # a new client opens connections and warms them up; the first call pays for it
    start = time.perf_counter()
    with data_client() as client:
        table = client.get_table(INSTANCE, "card_profile")
        made = time.perf_counter()
        table.read_row(keys.profile_key("1042"))
        first = time.perf_counter()
        later = []
        for _ in range(20):
            t0 = time.perf_counter()
            table.read_row(keys.profile_key("1042"))
            later.append(time.perf_counter() - t0)
    print(f"create the client and the table object: {1000 * (made - start):6.0f} ms")
    print(f"first read:                             {1000 * (first - made):6.0f} ms")
    print(f"each of the next 20 reads (median):     {1000 * sorted(later)[10]:6.0f} ms")
    print("so: make one client when the application starts and keep it; never one per request.")

elif step == "timeouts":
    with data_client() as client:
        table = client.get_table(INSTANCE, "payments")
        print("the defaults of a table object (seconds): the whole operation, and each attempt inside it")
        for kind in ("", "read_rows_", "mutate_rows_"):
            name = kind.rstrip("_") or "single-row calls"
            print(f"    {name:<17} operation {getattr(table, f'default_{kind}operation_timeout'):>4}   attempt {getattr(table, f'default_{kind}attempt_timeout'):>3}"
                  f"   retried on: {', '.join(e.__name__ for e in getattr(table, f'default_{kind}retryable_errors'))}")
        # your own defaults for one table object
        strict = client.get_table(INSTANCE, "payments", default_operation_timeout=2, default_attempt_timeout=0.5,
                                  default_read_rows_operation_timeout=5, default_read_rows_attempt_timeout=1)
        row = strict.read_row(data.payments(["1042"])[-1].key)
        print(f"a table object with stricter defaults (2 s for a single-row call, 0.5 s an attempt) read {row.row_key.decode()}")
        # or for one call
        rows = table.read_rows(ReadRowsQuery(limit=3, row_filter=CellsRowLimitFilter(1)), operation_timeout=3, attempt_timeout=1)
        print(f"one call with its own timeout (3 s): {len(rows)} rows")

elif step == "failures":
    with data_client() as client:
        table = client.get_table(INSTANCE, "payments")
        failure("1. read all 53,924 payments with 50 ms to do it in",
                lambda: table.read_rows(ReadRowsQuery(), operation_timeout=0.05))
        failure("2. the same with 2 s for the operation and 0.2 s for each attempt (the client retries until the 2 s are gone)",
                lambda: table.read_rows(ReadRowsQuery(), operation_timeout=2, attempt_timeout=0.2))
        failure("3. a table that does not exist (not retried: trying again cannot help)",
                lambda: client.get_table(INSTANCE, "no_such_table").read_row(b"x"))
        failure("4. a column family that does not exist",
                lambda: table.mutate_row(keys.payment_key("0000", 1), [SetCell("nosuch", b"c", b"v")]))
        failure("5. an app profile that does not exist",
                lambda: client.get_table(INSTANCE, "payments", app_profile_id="no-such-profile").read_row(b"x"))

elif step == "profile":
    from google.cloud.bigtable.data.row_filters import PassAllFilter

    instances = admin.instance_admin_client
    name = f"{schema.PARENT}/appProfiles/{PROFILE}"
    try:
        instances.delete_app_profile(request=adm.DeleteAppProfileRequest(name=name, ignore_warnings=True))
    except exceptions.NotFound:
        pass
    cluster = instances.list_clusters(parent=schema.PARENT).clusters[0].name.split("/")[-1]
    instances.create_app_profile(parent=schema.PARENT, app_profile_id=PROFILE, app_profile=adm.AppProfile(
        description="Reports: reads only, no single-row transactions",
        single_cluster_routing=adm.AppProfile.SingleClusterRouting(cluster_id=cluster, allow_transactional_writes=False)))
    print(f"created app profile {PROFILE}: routes to {cluster}, single-row transactions NOT allowed")
    time.sleep(5)
    with data_client() as client:
        reports = client.get_table(INSTANCE, "card_profile", app_profile_id=PROFILE)
        row = reports.read_row(keys.profile_key("1042"))
        print(f"a read through it works: {row.row_key.decode()}, {len(row.cells)} cells")
        failure("a conditional write through it (a single-row transaction)",
                lambda: reports.check_and_mutate_row(keys.profile_key("1042"), PassAllFilter(True),
                                                     true_case_mutations=[SetCell("profile", b"status", b"active")]))
    instances.delete_app_profile(request=adm.DeleteAppProfileRequest(name=name, ignore_warnings=True))
    print(f"deleted app profile {PROFILE}")

elif step == "batching":
    schema.create_table(admin, BATCH_TABLE, {"tx": schema.family(schema.keep_versions(1))}, replace=True)
    payments = data.payments(data.cards()[:20])

    def entry(p):
        return RowMutationEntry(p.key, [SetCell("tx", b"amount", keys.pence_to_bytes(p.amount), timestamp_micros=p.epoch_ms * 1000),
                                        SetCell("tx", b"merchant", p.merchant, timestamp_micros=p.epoch_ms * 1000)])

    with data_client() as client:
        table = client.get_table(INSTANCE, BATCH_TABLE)
        start = time.perf_counter()
        for p in payments[:300]:
            table.mutate_row(p.key, list(entry(p).mutations))
        took = time.perf_counter() - start
        print(f"one request per row (mutate_row):        300 rows in {took:5.1f} s = {300 / took:7,.0f} rows a second")
        start = time.perf_counter()
        table.bulk_mutate_rows([entry(p) for p in payments])
        took = time.perf_counter() - start
        print(f"one request, all rows (bulk_mutate_rows): {len(payments)} rows in {took:5.1f} s = {len(payments) / took:7,.0f} rows a second")
        start = time.perf_counter()
        with table.mutations_batcher(flush_limit_mutation_count=1000, flush_interval=1) as batcher:
            for p in payments:  # hand rows over one at a time, as a stream would; the batcher groups and sends them
                batcher.append(entry(p))
        took = time.perf_counter() - start
        print(f"a mutations batcher fed row by row:       {len(payments)} rows in {took:5.1f} s = {len(payments) / took:7,.0f} rows a second")
    print(f"deleted {BATCH_TABLE}: {schema.drop_table(admin, BATCH_TABLE)}")

"""Chapter 19: replication and app profiles, on a PAID instance with two clusters (London and Belgium).

Steps (python labs/ch19/replication.py <step>): create, load, lag, conflict, transactions, isolation, boost, drop.
BT_INSTANCE must name the paid instance (session.sh sets it).
"""
import os
import statistics
import sys
import threading
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import AddToCell, ReadRowsQuery, RowRange, SetCell
from google.cloud.bigtable.data.read_modify_write_rules import IncrementRule
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter, LiteralValueFilter, RowFilterChain, ColumnQualifierRegexFilter

from rowkey import cardstore, data, keys
from rowkey.admin import create_instance, delete_instance, describe_instance, instance_admin, instance_path, table_admin, types
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

LON, BEL = f"{INSTANCE}-lon", f"{INSTANCE}-bel"
CARDS = data.cards()[:20]
step = sys.argv[1] if __name__ == "__main__" else "child"
LATEST = CellsColumnLimitFilter(1)


def ms(seconds: float) -> str:
    return f"{seconds * 1000:,.0f} ms"


def summary(values: list[float]) -> str:
    v = sorted(values)
    return f"median {ms(statistics.median(v))}, p95 {ms(v[min(len(v) - 1, int(len(v) * 0.95))])}, max {ms(v[-1])} ({len(v)} writes)"


def profile(pid: str, ap: types.AppProfile) -> None:
    ap.name = f"{instance_path(INSTANCE)}/appProfiles/{pid}"
    try:
        instance_admin().create_app_profile(request={"parent": instance_path(INSTANCE), "app_profile_id": pid,
                                                     "app_profile": ap, "ignore_warnings": True})
    except exceptions.AlreadyExists:
        pass


def scan_forever(pid: str, stop) -> None:
    from google.cloud.bigtable.data.row_filters import ValueRegexFilter
    with data_client() as c:
        tb = c.get_table(INSTANCE, "payments", app_profile_id=pid)
        while not stop.is_set():
            tb.read_rows(ReadRowsQuery(row_filter=ValueRegexFilter(b"no such value")))


def table_path(table: str) -> str:
    return f"{instance_path(INSTANCE)}/tables/{table}"


def wait_consistent(table: str, **mode) -> float:
    """Ask for a consistency token now, then poll check_consistency until every cluster has caught up to it."""
    ta = table_admin()
    start = time.perf_counter()
    token = ta.generate_consistency_token(name=table_path(table)).consistency_token
    while not ta.check_consistency(request={"name": table_path(table), "consistency_token": token, **mode}).consistent:
        time.sleep(0.1)
        if time.perf_counter() - start > 600:
            raise TimeoutError("not consistent after 10 minutes")
    return time.perf_counter() - start


if step == "child":
    pass
elif step == "create":
    start = time.perf_counter()
    try:
        create_instance(INSTANCE, {LON: {"zone": "europe-west2-b"}, BEL: {"zone": "europe-west1-b"}})
        print(f"instance {INSTANCE} with clusters in London and Belgium, one node each: {time.perf_counter() - start:.0f} s")
    except exceptions.AlreadyExists:
        print(f"instance {INSTANCE} is already there (clusters in London and Belgium, one node each)")
    cardstore.create_tables(admin_client())
    S = types.AppProfile.SingleClusterRouting
    profile("lon-only", types.AppProfile(description="serving in London", single_cluster_routing=S(cluster_id=LON, allow_transactional_writes=True)))
    profile("bel-only", types.AppProfile(description="reads in Belgium", single_cluster_routing=S(cluster_id=BEL)))
    profile("any", types.AppProfile(description="nearest cluster, fail over", multi_cluster_routing_use_any=types.AppProfile.MultiClusterRoutingUseAny()))
    profile("batch", types.AppProfile(description="batch jobs: Belgium, low priority", single_cluster_routing=S(cluster_id=BEL),
                                      standard_isolation=types.AppProfile.StandardIsolation(priority=types.AppProfile.Priority.PRIORITY_LOW)))
    print("tables payments and card_profile; app profiles lon-only, bel-only, any, batch")
    describe_instance(INSTANCE)
    sys.exit()

elif step == "drop":
    print(f"deleted {INSTANCE}: {delete_instance(INSTANCE)}")
    sys.exit()

if step not in ("child", "create", "drop"):
    with data_client() as client:
        t = {p: client.get_table(INSTANCE, "payments", app_profile_id=p) for p in ("lon-only", "bel-only", "any", "batch")}
        prof = {p: client.get_table(INSTANCE, "card_profile", app_profile_id=p) for p in ("lon-only", "bel-only", "any")}

        if step == "load":
            entries = [cardstore.payment_entry(p) for p in data.payments(CARDS)]
            start = time.perf_counter()
            cardstore.load(t["lon-only"], entries)
            cardstore.load(prof["lon-only"], cardstore.profile_entries(CARDS))
            print(f"loaded through London: {len(entries):,} payments of {len(CARDS)} cards and their profiles in {time.perf_counter() - start:.1f} s")
            print(f"consistency token: every cluster had caught up {wait_consistent('payments'):.1f} s after the token was asked for")
            n = sum(1 for _ in t["bel-only"].read_rows_stream(ReadRowsQuery(row_filter=LATEST)))
            print(f"rows read in Belgium afterwards: {n:,}")

        elif step == "lag":
            # write through one cluster, read at the other straight away, then keep reading until the write is there
            for src, dst in (("lon-only", "bel-only"), ("bel-only", "lon-only")):
                delays, missing = [], 0
                for i in range(20):
                    key = keys.profile_key("0000")
                    value = f"{src}-{i}-{time.time_ns()}"
                    prof[src].mutate_row(key, SetCell("profile", "status", value))
                    written = time.perf_counter()
                    tries = 0
                    while True:
                        row = prof[dst].read_row(key, row_filter=RowFilterChain([ColumnQualifierRegexFilter(b"status"), LATEST]))
                        tries += 1
                        if row and row.cells[0].value.decode() == value:
                            break
                    missing += tries > 1
                    delays.append(time.perf_counter() - written)
                print(f"written via {src}, read via {dst}: old value on the first read {missing} of 20 times;"
                      f" new value seen after {summary(delays)}")
            print(f"(each read is a round trip from this laptop of about 20 to 30 ms, so a figure is the lag plus up to one read)")
            token_waits = []
            for i in range(5):
                prof["lon-only"].mutate_row(keys.profile_key("0000"), SetCell("profile", "status", f"token-{i}"))
                token_waits.append(wait_consistent("card_profile"))
            print(f"one write, then a consistency token until both clusters have it: {summary(token_waits).replace('writes', 'tries')}")

        elif step == "conflict":
            # the same cell written through both clusters: the newest TIMESTAMP wins everywhere, not the last arrival
            key = keys.profile_key("0000")
            now_us = int(time.time() * 1000) * 1000
            prof["lon-only"].mutate_row(key, SetCell("profile", "status", "blocked", timestamp_micros=now_us + 1000))
            prof["bel-only"].mutate_row(key, SetCell("profile", "status", "active", timestamp_micros=now_us))
            print("London wrote 'blocked' (timestamp T+1 ms) FIRST; Belgium wrote 'active' (timestamp T) a moment AFTER")
            wait_consistent("card_profile")
            f = RowFilterChain([ColumnQualifierRegexFilter(b"status"), LATEST])
            for p in ("lon-only", "bel-only"):
                print(f"  after both clusters caught up, read via {p}: {prof[p].read_row(key, row_filter=f).cells[0].value.decode()}")
            prof["lon-only"].mutate_row(key, SetCell("profile", "status", "same-ts-lon", timestamp_micros=now_us + 5000))
            prof["bel-only"].mutate_row(key, SetCell("profile", "status", "same-ts-bel", timestamp_micros=now_us + 5000))
            wait_consistent("card_profile")
            seen = {p: prof[p].read_row(key, row_filter=f).cells[0].value.decode() for p in ("lon-only", "bel-only")}
            print(f"  the SAME timestamp written through both clusters, after catching up: London {seen['lon-only']}, Belgium {seen['bel-only']}")

        elif step == "transactions":
            key = keys.profile_key("0000")
            for label, call in (
                ("check_and_mutate_row (block the card if active)", lambda tb: tb.check_and_mutate_row(
                    key, RowFilterChain([ColumnQualifierRegexFilter(b"status"), LATEST, LiteralValueFilter(b"active")]),
                    true_case_mutations=SetCell("profile", "status", "blocked"))),
                ("read_modify_write_row (increment a counter)", lambda tb: tb.read_modify_write_row(key, IncrementRule("profile", "n", 1))),
                ("AddToCell on the aggregate family vel", lambda tb: tb.mutate_row(key, AddToCell("vel", b"pay#test", 1, timestamp_micros=int(time.time()) * 1_000_000))),
            ):
                for p in ("lon-only", "any"):
                    try:
                        call(prof[p])
                        print(f"  {label:<50} via {p:<8}: allowed")
                    except exceptions.GoogleAPICallError as e:
                        print(f"  {label:<50} via {p:<8}: {type(e).__name__}: {e.message}")

        elif step == "isolation":
            # serving reads in London while a batch job scans: on the same cluster, then through the batch profile.
            # The scans run in other processes (so they do not slow this one down) and use a filter that matches
            # nothing: the cluster reads every row, the network carries almost nothing back.
            import multiprocessing as mp

            def serve(seconds=20):
                times, end = [], time.time() + seconds
                i = 0
                while time.time() < end:
                    key = keys.profile_key(CARDS[i % len(CARDS)]); i += 1
                    s = time.perf_counter(); prof["lon-only"].read_row(key); times.append((time.perf_counter() - s) * 1000)
                times.sort()
                return f"median {statistics.median(times):5.1f} ms, p95 {times[int(len(times) * 0.95)]:5.1f} ms ({len(times)} reads)"

            print(f"  serving reads in London, nothing else running           : {serve()}")
            for label, pid in (("8 scans on the SAME cluster (lon-only)", "lon-only"), ("8 scans in Belgium (batch, low priority)", "batch")):
                stop = mp.Event()
                procs = [mp.Process(target=scan_forever, args=(pid, stop), daemon=True) for _ in range(8)]
                for p in procs:
                    p.start()
                time.sleep(10)
                print(f"  serving reads in London, {label:<31}: {serve()}")
                stop.set()
                for p in procs:
                    p.join(timeout=30)
            print("  (cluster CPU by app profile for these minutes: chapter 20, metric cpu_load_by_app_profile_by_method_by_table)")

        elif step == "boost":
            P = f"{instance_path(INSTANCE)}/appProfiles/boost"
            try:
                profile("boost", types.AppProfile(description="Data Boost: reads without the nodes",
                                              single_cluster_routing=types.AppProfile.SingleClusterRouting(cluster_id=BEL),
                                                  data_boost_isolation_read_only=types.AppProfile.DataBoostIsolationReadOnly(
                                                      compute_billing_owner=types.AppProfile.DataBoostIsolationReadOnly.ComputeBillingOwner.HOST_PAYS)))
                print("created app profile boost (single-cluster routing to Belgium, Data Boost, read only, the host project pays)")
            except exceptions.GoogleAPICallError as e:
                print(f"create a Data Boost profile: {type(e).__name__}: {e.message}")
            tb = client.get_table(INSTANCE, "payments", app_profile_id="boost")
            prefix = keys.card_prefix(CARDS[0])
            for label, fn in (("scan one card", lambda: len(tb.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=prefix, end_key=keys.prefix_end(prefix))), operation_timeout=60))),
                              ("scan the whole table", lambda: sum(1 for _ in tb.read_rows_stream(ReadRowsQuery(row_filter=LATEST), operation_timeout=60))),
                              ("write a row", lambda: tb.mutate_row(keys.profile_key("0000"), SetCell("tx", "x", "1"), operation_timeout=60))):
                s = time.perf_counter()
                try:
                    print(f"  via boost, {label}: {fn()} rows in {ms(time.perf_counter() - s)}")
                except exceptions.GoogleAPICallError as e:
                    print(f"  via boost, {label}: {type(e).__name__}: {e.message[:100]}")
            # the generated client, announcing the features a newer client has (a workaround to try, not a supported call)
            import base64
            from google.cloud import bigtable_v2
            from google.cloud.bigtable_v2.types import FeatureFlags
            flags = FeatureFlags(reverse_scans=True, mutate_rows_rate_limit=True, mutate_rows_rate_limit2=True, last_scanned_row_responses=True,
                                 routing_cookie=True, retry_info=True, client_side_metrics_enabled=True, peer_info=True)
            s = time.perf_counter()
            try:
                n = sum(len(r.chunks) for r in bigtable_v2.BigtableClient().read_rows(
                    request={"table_name": table_path("payments"), "app_profile_id": "boost", "rows_limit": 1000},
                    metadata=[("bigtable-features", base64.urlsafe_b64encode(FeatureFlags.serialize(flags)).decode())], timeout=60))
                print(f"  via boost, the generated client with feature flags sent by hand: {n} cells in {ms(time.perf_counter() - s)}")
            except exceptions.GoogleAPICallError as e:
                print(f"  via boost, the generated client with feature flags sent by hand: {type(e).__name__}: {e.message[:100]}")
            s = time.perf_counter()
            try:
                prof["lon-only"].mutate_row(keys.profile_key("0000"), SetCell("profile", "status", "boost-test"))
                wait = wait_consistent("card_profile", data_boost_read_local_writes=types.DataBoostReadLocalWrites())
                print(f"  consistency token in Data Boost mode (are my writes visible to Data Boost?): yes after {wait:.1f} s")
            except (exceptions.GoogleAPICallError, TimeoutError) as e:
                print(f"  consistency token in Data Boost mode: {type(e).__name__}: {e}")

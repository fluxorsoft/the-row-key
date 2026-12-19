"""Chapter 26: GoogleSQL through a Data Boost app profile, from Python, on a PAID Enterprise Plus instance.

Run inside the chapter 22 session (labs/ch22/real_size.sh), on its table `big` (about 4 GB, loaded more than 35
minutes earlier). Steps (python labs/ch26/boost_sql.py <step>): profiles, ready, run, metrics.
Does the cluster's CPU rise when the same scan runs through Data Boost, and when it runs on the nodes?
"""
import base64
import datetime
import os
import sys
import time

from google.api_core import exceptions
from google.cloud import bigtable_v2, monitoring_v3
from google.cloud.bigtable_v2.types import FeatureFlags, ProtoRows

from rowkey.admin import describe_instance, instance_admin, instance_path, routing, table_admin, types
from rowkey.clients import data_client
from rowkey.config import INSTANCE, PROJECT

TABLE = "big"
CLUSTER_ID = f"{INSTANCE}-c1"
SQL = f"SELECT COUNT(*) AS row_count, SUM(LENGTH(d['v'])) AS value_bytes FROM `{TABLE}`"
SECONDS = int(os.environ.get("PHASE_SECONDS", "180"))
P = types.AppProfile


def hms():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S")


def profile(pid, p):
    ia = instance_admin()
    try:
        ia.delete_app_profile(request={"name": f"{instance_path(INSTANCE)}/appProfiles/{pid}", "ignore_warnings": True})
    except exceptions.NotFound:
        pass
    made = ia.create_app_profile(request={"parent": instance_path(INSTANCE), "app_profile_id": pid, "app_profile": p, "ignore_warnings": True})
    print(f"  app profile {pid}: {routing(made)}")


def generated(profile_id):
    """The generated v2 client, announcing a newer client's features by hand (chapter 19's workaround): prepare, then
    execute, and decode the one result row."""
    flags = FeatureFlags(reverse_scans=True, mutate_rows_rate_limit=True, mutate_rows_rate_limit2=True, last_scanned_row_responses=True,
                         routing_cookie=True, retry_info=True, client_side_metrics_enabled=True, peer_info=True)
    md = [("bigtable-features", base64.urlsafe_b64encode(FeatureFlags.serialize(flags)).decode())]
    c = bigtable_v2.BigtableClient()
    prep = c.prepare_query(request={"instance_name": instance_path(INSTANCE), "app_profile_id": profile_id, "query": SQL,
                                    "proto_format": {}}, metadata=md, timeout=60)
    data = b""
    for r in c.execute_query(request={"instance_name": instance_path(INSTANCE), "app_profile_id": profile_id,
                                      "prepared_query": prep.prepared_query}, metadata=md, timeout=900):
        if "results" in r and r.results.proto_rows_batch.batch_data:
            data += r.results.proto_rows_batch.batch_data
    values = ProtoRows.deserialize(data).values
    return values[0].int_value, values[1].int_value


def handwritten(profile_id):
    with data_client() as c:
        rows = list(c.execute_query(SQL, INSTANCE, app_profile_id=profile_id, operation_timeout=900, attempt_timeout=900))
        return rows[0]["row_count"], rows[0]["value_bytes"]


def attempt(label, fn):
    s = time.perf_counter()
    try:
        n, b = fn()
        print(f"  {hms()}  {label}: {n:,} rows, {b / 1e9:.2f} GB of values, in {time.perf_counter() - s:.1f} s", flush=True)
        return True
    except exceptions.GoogleAPICallError as e:
        print(f"  {hms()}  {label}: REFUSED after {time.perf_counter() - s:.1f} s: {type(e).__name__}: {e.message}", flush=True)
        return False


def series(metric, start, end, aligner, extra="", group=()):
    mon = monitoring_v3.MetricServiceClient()
    A = monitoring_v3.Aggregation
    agg = {"alignment_period": {"seconds": 60}, "per_series_aligner": aligner}
    if group:
        agg.update(cross_series_reducer=A.Reducer.REDUCE_SUM, group_by_fields=list(group))
    out = {}
    for s in mon.list_time_series(request={
            "name": f"projects/{PROJECT}", "aggregation": agg,
            "filter": f'metric.type="bigtable.googleapis.com/{metric}" AND resource.labels.instance="{INSTANCE}"{extra}',
            "interval": {"start_time": {"seconds": int(start)}, "end_time": {"seconds": int(end)}}}):
        lab = dict(s.metric.labels)
        for p in s.points:
            v = p.value.double_value if p.value._pb.WhichOneof("value") == "double_value" else p.value.int64_value
            out.setdefault(p.interval.end_time.replace(second=0, microsecond=0), {})[lab.get("app_profile", "")] = v
    return out


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "profiles":
        profile("boost", P(description="Data Boost: SQL without the nodes",
                           single_cluster_routing=P.SingleClusterRouting(cluster_id=CLUSTER_ID),
                           data_boost_isolation_read_only=P.DataBoostIsolationReadOnly(compute_billing_owner=P.DataBoostIsolationReadOnly.ComputeBillingOwner.HOST_PAYS)))
        profile("nodes", P(description="the same SQL on the cluster's nodes", single_cluster_routing=P.SingleClusterRouting(cluster_id=CLUSTER_ID)))
        describe_instance(INSTANCE)

    elif step == "ready":
        # Data Boost reads only what reached the cluster more than about 35 minutes ago: ask with a consistency token
        ta = table_admin()
        name = f"{instance_path(INSTANCE)}/tables/{TABLE}"
        token = ta.generate_consistency_token(name=name).consistency_token
        s = time.time()
        while True:
            ok = ta.check_consistency(request={"name": name, "consistency_token": token,
                                               "data_boost_read_local_writes": types.DataBoostReadLocalWrites()}).consistent
            if ok or time.time() - s > 40 * 60:
                break
            time.sleep(60)
        print(f"  {hms()}  check_consistency in Data Boost mode for {TABLE}: {'consistent' if ok else 'NOT consistent'} after {time.time() - s:.0f} s")

    elif step == "run":
        print(f"  the query: {SQL}")
        print(f"  {hms()}  phase 1: through the Data Boost profile `boost`, again and again for {SECONDS} s")
        attempt("handwritten client execute_query(app_profile_id='boost')", lambda: handwritten("boost"))
        end = time.time() + SECONDS
        while time.time() < end and attempt("generated client, features sent by hand, profile boost", lambda: generated("boost")):
            pass
        quiet = int(os.environ.get("QUIET_SECONDS", "300"))
        print(f"  {hms()}  quiet for {quiet} s, so the two phases fall in different minutes of the metrics")
        time.sleep(quiet)
        print(f"  {hms()}  phase 2: the same query through the standard profile `nodes`, for {SECONDS} s")
        end = time.time() + SECONDS
        while time.time() < end and attempt("handwritten client execute_query(app_profile_id='nodes')", lambda: handwritten("nodes")):
            pass
        attempt("generated client, features sent by hand, profile nodes", lambda: generated("nodes"))

    elif step == "variants":
        # the whole-table aggregate was stopped by a memory limit on Data Boost: is it the aggregate, or the size?
        for sql in (f"SELECT COUNT(*) AS row_count, COUNT(*) AS again FROM `{TABLE}`",):
            SQL = sql
            print(f"  the query: {SQL}")
            attempt("generated client, features sent by hand, profile boost", lambda: generated("boost"))
        sql = f"SELECT _key, LENGTH(d['v']) AS n FROM `{TABLE}` WHERE _key < b'01'"
        print(f"  the query: {sql}  (a key range: 1/256 of the table, rows streamed back, no aggregate)")
        flags = FeatureFlags(reverse_scans=True, mutate_rows_rate_limit=True, mutate_rows_rate_limit2=True, last_scanned_row_responses=True,
                             routing_cookie=True, retry_info=True, client_side_metrics_enabled=True, peer_info=True)
        md = [("bigtable-features", base64.urlsafe_b64encode(FeatureFlags.serialize(flags)).decode())]
        c, s = bigtable_v2.BigtableClient(), time.perf_counter()
        try:
            prep = c.prepare_query(request={"instance_name": instance_path(INSTANCE), "app_profile_id": "boost", "query": sql, "proto_format": {}}, metadata=md, timeout=60)
            nb = msgs = 0
            for r in c.execute_query(request={"instance_name": instance_path(INSTANCE), "app_profile_id": "boost", "prepared_query": prep.prepared_query}, metadata=md, timeout=70):
                msgs += 1
                nb += len(r.results.proto_rows_batch.batch_data)
            print(f"  {hms()}  generated client, profile boost: {msgs} responses, {nb:,} bytes of rows in {time.perf_counter() - s:.1f} s")
        except exceptions.GoogleAPICallError as e:
            print(f"  {hms()}  generated client, profile boost: REFUSED after {time.perf_counter() - s:.1f} s: {type(e).__name__}: {e.message}")

    elif step == "metrics":
        A = monitoring_v3.Aggregation.Aligner
        minutes = int(os.environ.get("MINUTES", "25"))
        end = float(os.environ.get("END_EPOCH", time.time()))
        start = end - minutes * 60
        cpu = series("cluster/cpu_load", start, end, A.ALIGN_MAX)
        # SQL requests carry no table label on this metric (it reads <unspecified>), so filter by instance only
        spu = series("server/data_boost/spu_usage", start, end, A.ALIGN_MAX, "", ("metric.labels.app_profile",))
        byp = series("cluster/cpu_load_by_app_profile_by_method_by_table", start, end, A.ALIGN_MAX, "", ("metric.labels.app_profile",))
        print("  minute by minute (UTC): cluster CPU (cluster/cpu_load, max in the minute); SPUs in use on profile boost"
              " (server/data_boost/spu_usage, max); cluster CPU by app profile (cpu_load_by_app_profile_by_method_by_table)")
        for t in sorted(set(cpu) | set(spu) | set(byp)):
            c = cpu.get(t, {}).get("", float("nan"))
            s = spu.get(t, {}).get("boost", 0)
            by = ", ".join(f"{k or '?'} {v * 100:.1f}%" for k, v in sorted(byp.get(t, {}).items()) if v) or "-"
            print(f"  {t:%H:%M}  CPU {c * 100:5.1f}%   SPUs on boost {s:6}   CPU by profile: {by}")

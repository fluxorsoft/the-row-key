"""Chapter 20: monitoring. The metrics that matter, read with Python from Cloud Monitoring; the client's own
metrics; what one request read (request stats); a table big enough for the hot tablets tool; an alert policy.

Steps (python labs/ch20/monitoring.py <step>): metrics, replicated, client, request-stats, bulk, hot, alert,
drop-bulk.
"""
import concurrent.futures
import os
import sys
import time

from google.api_core import exceptions
from google.cloud import bigtable_v2, monitoring_v3
from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell
from google.protobuf import duration_pb2

from rowkey import schema
from rowkey.admin import instance_admin, instance_path, table_admin
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE, PROJECT

BULK = "ch20_bulk"
A = monitoring_v3.Aggregation
mon = monitoring_v3.MetricServiceClient()
step = sys.argv[1] if __name__ == "__main__" else "child"
HOURS = float(os.environ.get("HOURS", "6"))


def query(metric, instance=INSTANCE, hours=HOURS, aligner=A.Aligner.ALIGN_MAX, reducer=None, group=(), extra=""):
    now = int(time.time())
    agg = {"alignment_period": {"seconds": int(hours * 3600)}, "per_series_aligner": aligner}
    if reducer:
        agg.update(cross_series_reducer=reducer, group_by_fields=list(group))
    return list(mon.list_time_series(request={
        "name": f"projects/{PROJECT}", "aggregation": agg,
        "filter": f'metric.type="bigtable.googleapis.com/{metric}" AND resource.labels.instance="{instance}"{extra}',
        "interval": {"start_time": {"seconds": now - int(hours * 3600)}, "end_time": {"seconds": now}}}))


def value(p):
    v = p.value
    return v.double_value if v._pb.WhichOneof("value") == "double_value" else v.int64_value


def hammer(seconds):
    from google.cloud.bigtable.data.row_filters import ValueRegexFilter
    end, n = time.time() + seconds, 0

    def loop(_):
        nonlocal n
        with data_client() as c:
            t = c.get_table(INSTANCE, BULK)
            while time.time() < end:
                t.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=b"00", end_key=b"08"), row_filter=ValueRegexFilter(b"no such value")), operation_timeout=60)
                n += 1
    with concurrent.futures.ThreadPoolExecutor(8) as threads:
        list(threads.map(loop, range(8)))
    return n


def one(metric, **kw):
    series = query(metric, **kw)
    return max((value(s.points[0]) for s in series if s.points), default=None)


if step == "metrics":
    print(f"rowkey-lab, the last {HOURS:g} hours (each figure is the largest one-minute value unless it says otherwise):")
    print(f"  cluster/cpu_load               {100 * (one('cluster/cpu_load') or 0):6.1f}%   (keep under 70% for one cluster)")
    print(f"  cluster/cpu_load_hottest_node  {100 * (one('cluster/cpu_load_hottest_node') or 0):6.1f}%   (keep under 90%)")
    print(f"  cluster/storage_utilization    {100 * (one('cluster/storage_utilization', extra=' AND metric.labels.storage_type=\"ssd\"') or 0):6.2f}%   (of what the nodes may hold; keep under 70%)")
    print(f"  disk/bytes_used                {(one('disk/bytes_used') or 0) / 1e6:8.1f} MB")
    for s in query("server/latencies", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_99, group=["metric.label.method"]):
        method = s.metric.labels["method"].split(".")[-1]
        p50 = query("server/latencies", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_50,
                    group=["metric.label.method"], extra=f' AND metric.labels.method="{s.metric.labels["method"]}"')
        n = query("server/request_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM,
                  group=["metric.label.method"], extra=f' AND metric.labels.method="{s.metric.labels["method"]}"')
        count = sum(value(p) for x in n for p in x.points)
        print(f"  server/latencies {method:<18} p50 {value(p50[0].points[0]):7.1f} ms  p99 {value(s.points[0]):7.1f} ms  ({count:,} requests)")
    errors = query("server/error_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM, group=["metric.label.error_code"])
    print("  server/error_count by code     " + (", ".join(f"{s.metric.labels['error_code']} {sum(value(p) for p in s.points):,}" for s in errors) or "none"))
    for s in query("table/bytes_used", aligner=A.Aligner.ALIGN_MAX, reducer=A.Reducer.REDUCE_MAX, group=["resource.label.table"]):
        if value(s.points[0]) > 0:
            print(f"  table/bytes_used {s.resource.labels['table']:<14} {value(s.points[0]) / 1e6:9.1f} MB")
    d = one("materialized_view/max_delay", aligner=A.Aligner.ALIGN_MAX)
    print(f"  materialized_view/max_delay    {f'{d:g} s' if d is not None else 'no data'}")
    print("query stats (query_type/*): rows the server scanned against rows it returned, by kind of request")
    for s in query("query_type/scanned_rows_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM, group=["metric.label.query_type", "metric.label.method"]):
        qt, method = s.metric.labels["query_type"], s.metric.labels["method"].split(".")[-1]
        ret = query("query_type/returned_rows_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM,
                    group=["metric.label.query_type"], extra=f' AND metric.labels.query_type="{qt}" AND metric.labels.method="{s.metric.labels["method"]}"')
        scanned = sum(value(p) for p in s.points)
        returned = sum(value(p) for x in ret for p in x.points)
        if scanned:
            print(f"  {method:<18} {qt:<22} scanned {int(scanned):>10,}  returned {int(returned):>10,}")

elif step == "replicated":
    inst = os.environ.get("REPL_INSTANCE", "rowkey-repl")
    print(f"{inst} (deleted since; Cloud Monitoring keeps its metrics for six weeks), the last {HOURS:g} hours:")
    for s in query("replication/latency", instance=inst, aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_99, group=["resource.label.cluster", "metric.label.source_cluster"]):
        p50 = query("replication/latency", instance=inst, aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_50,
                    group=["resource.label.cluster"], extra=f' AND resource.labels.cluster="{s.resource.labels["cluster"]}" AND metric.labels.source_cluster="{s.metric.labels["source_cluster"]}"')
        print(f"  replication/latency {s.metric.labels['source_cluster']} -> {s.resource.labels['cluster']}: p50 {value(p50[0].points[0]):,.0f} ms, p99 {value(s.points[0]):,.0f} ms")
    for s in query("replication/max_delay", instance=inst, reducer=A.Reducer.REDUCE_MAX, group=["resource.label.cluster", "metric.label.source_cluster"]):
        print(f"  replication/max_delay {s.metric.labels['source_cluster']} -> {s.resource.labels['cluster']}: largest {value(s.points[0]):,.1f} s")
    fo = query("server/multi_cluster_failovers_count", instance=inst, aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM, group=["metric.label.app_profile"])
    print("  server/multi_cluster_failovers_count: " + ", ".join(f"{x.metric.labels['app_profile']} {sum(value(p) for p in x.points):,}" for x in fo))
    for s in query("server/data_boost/spu_usage", instance=inst, aligner=A.Aligner.ALIGN_SUM, reducer=A.Reducer.REDUCE_SUM, group=["metric.label.app_profile"]):
        print(f"  server/data_boost/spu_usage {s.metric.labels['app_profile']}: {sum(value(p) for p in s.points):,} SPU-seconds")
    for s in query("cluster/cpu_load", instance=inst, reducer=A.Reducer.REDUCE_MAX, group=["resource.label.cluster"]):
        print(f"  cluster/cpu_load {s.resource.labels['cluster']}: largest {100 * value(s.points[0]):.1f}%")
    rows = []
    for s in query("cluster/cpu_load_by_app_profile_by_method_by_table", instance=inst, reducer=A.Reducer.REDUCE_MAX,
                   group=["resource.label.cluster", "metric.label.app_profile", "metric.label.method"]):
        rows.append((value(s.points[0]), s.resource.labels["cluster"], s.metric.labels["app_profile"], s.metric.labels["method"].split(".")[-1]))
    print("  cluster CPU by app profile and method (largest one-minute share), the top 8:")
    for v, cluster, profile, method in sorted(rows, reverse=True)[:8]:
        print(f"    {cluster:<16} {profile:<10} {method:<20} {100 * v:5.1f}%")

elif step == "client":
    print(f"what the Python client itself reported (client/*, exported by the library), the last {HOURS:g} hours, rowkey-lab:")
    seen = set()
    for metric in ("client/operation_latencies", "client/attempt_latencies"):
        for s in query(metric, aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_50, group=["metric.label.method", "metric.label.client_name"]):
            m, who = s.metric.labels["method"], s.metric.labels["client_name"]
            seen.add(who)
            if not who.startswith("python"):
                continue
            p99 = query(metric, aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_PERCENTILE_99, group=["metric.label.method"],
                        extra=f' AND metric.labels.method="{m}" AND metric.labels.client_name="{who}"')
            print(f"  {metric.split('/')[1]:<19} {m.split('.')[-1]:<18} {who:<22} p50 {value(s.points[0]):7.1f} ms  p99 {value(p99[0].points[0]):7.1f} ms")
    for s in query("client/retry_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM, group=["metric.label.method", "metric.label.status"]):
        if sum(value(p) for p in s.points):
            print(f"  retry_count {s.metric.labels['method'].split('.')[-1]} {s.metric.labels['status']}: {sum(value(p) for p in s.points):,}")
    ce = query("client/connectivity_error_count", aligner=A.Aligner.ALIGN_DELTA, reducer=A.Reducer.REDUCE_SUM)
    print(f"  connectivity_error_count: {sum(value(p) for s in ce for p in s.points):,}")
    print(f"  clients that reported in this window: {', '.join(sorted(seen))} (cbt is go-bigtable)")

elif step == "request-stats":
    raw = bigtable_v2.BigtableClient()
    from google.cloud.bigtable_v2.types import RowFilter
    flt = RowFilter(chain=RowFilter.Chain(filters=[RowFilter(column_qualifier_regex_filter=b"status"), RowFilter(value_regex_filter=b"declined")]))
    for label, req in (("one card, prefix scan", dict(rows={"row_ranges": [{"start_key_closed": b"card#1042#", "end_key_open": b"card#1042$"}]})),
                       ("whole table, status = declined", dict(filter=flt)),
                       ("one card, status = declined", dict(rows={"row_ranges": [{"start_key_closed": b"card#1042#", "end_key_open": b"card#1042$"}]}, filter=flt))):
        stats = None
        for resp in raw.read_rows(request={"table_name": f"{instance_path(INSTANCE)}/tables/payments", "request_stats_view": "REQUEST_STATS_FULL", **req}):
            if resp.request_stats:
                stats = resp.request_stats.full_read_stats_view
        it = stats.read_iteration_stats
        print(f"  {label:<32} rows seen {it.rows_seen_count:>7,} returned {it.rows_returned_count:>6,};"
              f" cells seen {it.cells_seen_count:>8,} returned {it.cells_returned_count:>7,};"
              f" server {stats.request_latency_stats.frontend_server_latency.total_seconds() * 1000:6.1f} ms")

elif step == "bulk":
    gb = float(os.environ.get("BULK_GB", "1.5"))
    made = schema.create_table(admin_client(), BULK, {"d": schema.family(schema.keep_versions(1))})
    rows = int(gb * 1e9 / 1024)
    if not made and not os.environ.get("BULK_RELOAD"):
        size = one("table/bytes_used", hours=1, extra=f' AND resource.labels.table="{BULK}"') or 0
        print(f"{BULK}: already there ({size / 1e9:.2f} GB on disk by table/bytes_used); not loaded again (BULK_RELOAD=1 to do it)")
        sys.exit()
    # Fresh random bytes for every row: random bytes do not compress. (The first load used one random value for all
    # rows: Bigtable compressed 1.5 GB written to 0.16 GB on disk, below the 1 GB the tools need.)
    print(f"{BULK}: {'created' if made else 'already there'}; writing {rows:,} rows of about 1 KB ({gb} GB), keys spread by a hash prefix")
    start = time.perf_counter()

    def chunk(first):
        with data_client() as c:
            t = c.get_table(INSTANCE, BULK)
            for i in range(first, min(first + 50_000, rows), 1000):
                t.bulk_mutate_rows([RowMutationEntry(f"{n * 2654435761 % 2**32:08x}#{n:09d}".encode(), [SetCell("d", "v", os.urandom(1000))])
                                    for n in range(i, min(i + 1000, rows))])
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(chunk, range(0, rows, 50_000)))
    took = time.perf_counter() - start
    print(f"written in {took:.0f} s: {rows / took:,.0f} rows a second, {rows * 1024 / took / 1e6:.1f} MB a second from this laptop")

elif step == "hot":
    with data_client() as c:
        print(f"{BULK} has {len(c.get_table(INSTANCE, BULK).sample_row_keys())} tablet(s) by sample_row_keys")
    # A hotspot on purpose: 4 processes x 8 threads scan the same thirty-second of the keys again and again, with a
    # filter that matches nothing, so the node does the work and the laptop does not.
    seconds = int(os.environ.get("HOT_SECONDS", "300"))
    with concurrent.futures.ProcessPoolExecutor(4) as pool:
        scans = sum(pool.map(hammer, [seconds] * 4))
    print(f"{scans:,} scans of the key range 00 to 08 (a thirty-second of the table, about 46,000 rows), {seconds} s")
    time.sleep(90)
    for s in query("cluster/cpu_load_hottest_node", hours=0.15, aligner=A.Aligner.ALIGN_MAX):
        print("hottest node CPU, minute by minute: " + " ".join(f"{100 * value(p):.0f}%" for p in reversed(s.points)))
    hot = []
    for _ in range(10):
        hot = list(instance_admin().list_hot_tablets(parent=f"{instance_path(INSTANCE)}/clusters/{INSTANCE}-c1"))
        if hot:
            break
        time.sleep(30)
    for h in hot[:5]:
        print(f"  hot tablet {h.table_name.split('/')[-1]}: keys {h.start_key or '(start)'} to {h.end_key or '(end)'},"
              f" node CPU {h.node_cpu_usage_percent:.0f}%, {h.start_time:%H:%M} to {h.end_time:%H:%M} UTC")
    print(f"hot tablets listed: {len(hot)}")

elif step == "alert":
    al = monitoring_v3.AlertPolicyServiceClient()
    policy = monitoring_v3.AlertPolicy(
        display_name="rowkey-lab CPU over 70% (chapter 20)",
        combiner=monitoring_v3.AlertPolicy.ConditionCombinerType.OR,
        conditions=[monitoring_v3.AlertPolicy.Condition(
            display_name="cluster CPU above 70% for 5 minutes",
            condition_threshold=monitoring_v3.AlertPolicy.Condition.MetricThreshold(
                filter=f'metric.type="bigtable.googleapis.com/cluster/cpu_load" AND resource.type="bigtable_cluster" AND resource.labels.instance="{INSTANCE}"',
                comparison=monitoring_v3.ComparisonType.COMPARISON_GT, threshold_value=0.7,
                duration=duration_pb2.Duration(seconds=300),
                aggregations=[A(alignment_period=duration_pb2.Duration(seconds=60), per_series_aligner=A.Aligner.ALIGN_MEAN)]))])
    made = al.create_alert_policy(name=f"projects/{PROJECT}", alert_policy=policy)
    print(f"created alert policy: {made.display_name}")
    c = made.conditions[0].condition_threshold
    print(f"  condition: {made.conditions[0].display_name}; threshold {c.threshold_value} for {c.duration.total_seconds():.0f} s;"
          f" enabled {made.enabled}; notification channels: {len(made.notification_channels)} (none: add yours)")
    al.delete_alert_policy(name=made.name)
    left = [p.display_name for p in al.list_alert_policies(name=f"projects/{PROJECT}") if "chapter 20" in p.display_name]
    print(f"deleted it; policies of this lab left: {len(left)}")

elif step == "drop-bulk":
    print(f"deleted {BULK}: {schema.drop_table(admin_client(), BULK)}")

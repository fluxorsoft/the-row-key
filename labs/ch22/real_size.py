"""Chapter 22: standard and hot restores timed on a table of real size, on a PAID instance (labs/ch22/real_size.sh).

Steps (python labs/ch22/real_size.py <step>): create, load, backups, baseline, restore std|hot, server, drop.
The load leaves a small state file in the temp folder (which key ranges were written), so the read tests pick keys
that exist.
"""
import concurrent.futures
import datetime
import json
import multiprocessing as mp
import os
import random
import statistics
import sys
import tempfile
import threading
import time

from google.api_core import exceptions
from google.cloud import monitoring_v3
from google.cloud.bigtable.data import RowMutationEntry, SetCell
from google.protobuf import timestamp_pb2

from rowkey import schema
from rowkey.admin import create_instance, delete_instance, describe_instance, instance_path, table_admin, types
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE, PROJECT

TABLE = "big"
CLUSTER_ID = f"{INSTANCE}-c1"
CLUSTER = f"{instance_path(INSTANCE)}/clusters/{CLUSTER_ID}"
EDITION = types.Instance.Edition[os.environ.get("EDITION", "ENTERPRISE_PLUS")]
STATE = os.path.join(tempfile.gettempdir(), f"{INSTANCE}-real-size.json")
BACKUPS = {"std": (f"{TABLE}-std", types.Backup.BackupType.STANDARD), "hot": (f"{TABLE}-hot", types.Backup.BackupType.HOT)}
GB = float(os.environ.get("LOAD_GB", "4"))
LOAD_MINUTES = float(os.environ.get("LOAD_MINUTES", "40"))   # stop loading after this, whatever size was reached
PROCS, THREADS, BATCH = 6, 4, 1000


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def hms(t=None):
    return (t or now()).strftime("%H:%M:%S")


def key(n):
    return f"{n * 2654435761 % 2**32:08x}#{n:09d}".encode()


def tpath(t):
    return f"{instance_path(INSTANCE)}/tables/{t}"


def state(**update):
    s = json.load(open(STATE)) if os.path.exists(STATE) else {}
    if update:
        s.update(update)
        json.dump(s, open(STATE, "w"))
    return s


# ---------------------------------------------------------------- load: processes x threads, 1,000 rows a request
def load_process(first, last, deadline, q):
    # one process: THREADS threads, each a contiguous slice of this process's range
    step = -(-(last - first) // THREADS)
    slices = [(first + i * step, min(first + (i + 1) * step, last)) for i in range(THREADS)]

    def run(s):
        a, b = s
        with data_client() as c:
            t = c.get_table(INSTANCE, TABLE)
            n = a
            while n < b and time.time() < deadline:
                hi = min(n + BATCH, b)
                t.bulk_mutate_rows([RowMutationEntry(key(i), [SetCell("d", "v", os.urandom(1000))]) for i in range(n, hi)], operation_timeout=300)
                q.put(hi - n)
                n = hi
        return a, n
    with concurrent.futures.ThreadPoolExecutor(THREADS) as pool:
        q.put(("ranges", list(pool.map(run, slices))))


def existing_keys():
    return [tuple(r) for r in state()["ranges"]]


def pick(ranges, k, seed):
    """k existing row keys, the same k for the same seed (so every table is read at the same keys)."""
    rng = random.Random(seed)
    sizes = [b - a for a, b in ranges]
    out = []
    for _ in range(k):
        a, b = rng.choices(ranges, weights=sizes)[0]
        out.append(key(rng.randrange(a, b)))
    return out


# ---------------------------------------------------------------- reads, and what the service says about them
def round_of_reads(client, table, seed, k=200):
    t = client.get_table(INSTANCE, table)
    lat, missing = [], 0
    for rk in pick(existing_keys(), k, seed):
        s = time.perf_counter()
        try:
            row = t.read_row(rk, operation_timeout=30)
        except exceptions.GoogleAPICallError:
            missing += 1
            continue
        lat.append((time.perf_counter() - s) * 1000)
        missing += row is None
    lat.sort()
    return lat[len(lat) // 2], lat[int(len(lat) * 0.99) - 1], lat[-1], missing


def server_latency(table, start, end):
    """Server-side read latency per minute for one table (Cloud Monitoring server/latencies): p50 and p99 in ms."""
    mon = monitoring_v3.MetricServiceClient()
    A = monitoring_v3.Aggregation
    out = {}
    for pct, aligner in (("p50", A.Aligner.ALIGN_PERCENTILE_50), ("p99", A.Aligner.ALIGN_PERCENTILE_99)):
        for s in mon.list_time_series(request={
                "name": f"projects/{PROJECT}",
                "filter": f'metric.type="bigtable.googleapis.com/server/latencies" AND resource.labels.instance="{INSTANCE}"'
                          f' AND resource.labels.table="{table}"',
                "interval": {"start_time": {"seconds": int(start.timestamp())}, "end_time": {"seconds": int(end.timestamp())}},
                "aggregation": {"alignment_period": {"seconds": 60}, "per_series_aligner": aligner,
                                "cross_series_reducer": A.Reducer.REDUCE_MAX, "group_by_fields": ["metric.labels.method"]}}):
            if "ReadRow" not in s.metric.labels.get("method", ""):
                continue
            for p in s.points:
                out.setdefault(p.interval.end_time.replace(second=0, microsecond=0), {})[pct] = p.value.double_value
    return out


def measure(label, table, minutes, t0, seed0=1000, stop=None, log=None):
    """A round of 200 point reads at fresh random keys every minute; the same keys for the same minute on every table."""
    with data_client() as c:
        for m in range(minutes):
            start = time.time()
            p50, p99, mx, missing = round_of_reads(c, table, seed0 + m)
            extra = f"  {missing} keys not found or failed" if missing else ""
            line = f"  {hms()}  {(now() - t0).total_seconds() / 60:5.1f} min  {label:<14} p50 {p50:6.1f} ms  p99 {p99:7.1f} ms  max {mx:7.1f} ms{extra}"
            print(line, flush=True)
            if log is not None:
                log.append((m, p50, p99))
            if stop is not None and stop.is_set():
                return
            time.sleep(max(0.0, 60 - (time.time() - start)))


def table_state(ta, table):
    try:
        t = ta.get_table(request={"name": tpath(table), "view": types.Table.View.REPLICATION_VIEW})
        return t.cluster_states[CLUSTER_ID].replication_state.name
    except exceptions.NotFound:
        return "NOT_FOUND"


if __name__ == "__main__":
    step = sys.argv[1]
    ta = table_admin()

    if step == "create":
        s = time.perf_counter()
        create_instance(INSTANCE, {CLUSTER_ID: {"zone": "europe-west2-b", "nodes": 1}}, edition=EDITION)
        print(f"instance {INSTANCE}: one cluster in europe-west2-b, 1 node, SSD, {EDITION.name}: {time.perf_counter() - s:.0f} s")
        describe_instance(INSTANCE)

    elif step == "load":
        schema.create_table(admin_client(), TABLE, {"d": schema.family(schema.keep_versions(1))})
        rows = int(GB * 1e9 / 1000)
        print(f"{TABLE}: writing up to {rows:,} rows of 1,000 random bytes ({GB} GB; random bytes do not compress), keys spread by a"
              f" hash prefix, {PROCS} processes x {THREADS} threads, 1,000 rows a request; stop after {LOAD_MINUTES:.0f} min at most")
        deadline = time.time() + LOAD_MINUTES * 60
        step_rows = -(-rows // PROCS)
        q = mp.Queue()
        procs = [mp.Process(target=load_process, args=(i * step_rows, min((i + 1) * step_rows, rows), deadline, q)) for i in range(PROCS)]
        start = time.time()
        for p in procs:
            p.start()
        written, ranges, last_report = 0, [], time.time()
        while len(ranges) < PROCS * THREADS:
            try:
                item = q.get(timeout=5)
            except Exception:
                item = None
            if isinstance(item, int):
                written += item
            elif isinstance(item, tuple):
                ranges += item[1]
            if time.time() - last_report >= 300:
                last_report = time.time()
                print(f"  {hms()}  {written:,} rows ({written * 1e3 / 1e9:.2f} GB) after {(time.time() - start) / 60:.0f} min", flush=True)
        for p in procs:
            p.join()
        took = time.time() - start
        ranges = [r for r in ranges if r[1] > r[0]]
        state(ranges=ranges, rows=written, loaded_at=now().isoformat())
        print(f"written {written:,} rows ({written * 1e3 / 1e9:.2f} GB of values) in {took / 60:.1f} min:"
              f" {written / took:,.0f} rows a second, {written * 1e3 / took / 1e6:.1f} MB a second from this laptop")
        with data_client() as c:
            print(f"{TABLE} has {len(c.get_table(INSTANCE, TABLE).sample_row_keys())} tablets by sample_row_keys")

    elif step == "backups":
        made = {}
        for kind, (bid, btype) in BACKUPS.items():
            ts = timestamp_pb2.Timestamp()
            ts.FromDatetime(now() + datetime.timedelta(hours=24))
            s = time.perf_counter()
            try:
                b = ta.create_backup(parent=CLUSTER, backup_id=bid, backup=types.Backup(
                    source_table=tpath(TABLE), expire_time=ts, backup_type=btype)).result(timeout=3600)
                print(f"  {hms()}  {btype.name.lower()} backup {bid}: made in {time.perf_counter() - s:.0f} s; state {b.state.name}, type {b.backup_type.name},"
                      f" {b.size_bytes / 1e9:.2f} GB, taken {b.start_time:%H:%M:%S} to {b.end_time:%H:%M:%S} UTC")
                made[kind] = b.end_time.isoformat()
            except exceptions.GoogleAPICallError as e:
                print(f"  {hms()}  {btype.name.lower()} backup {bid}: REFUSED after {time.perf_counter() - s:.0f} s: {type(e).__name__}: {e.message}")
        state(backups=made)

    elif step == "baseline":
        minutes = int(os.environ.get("MINUTES", "5"))
        print(f"the source table {TABLE}, never restored, for {minutes} minutes (200 point reads at fresh random keys each minute, one after another):")
        measure("source", TABLE, minutes, now())

    elif step == "restore":
        kind = sys.argv[2]
        bid, btype = BACKUPS[kind]
        target = f"{TABLE}_from_{kind}"
        b = ta.get_backup(name=f"{CLUSTER}/backups/{bid}")
        age = (now() - b.end_time).total_seconds() / 60
        print(f"restore the {btype.name.lower()} backup {bid} ({b.size_bytes / 1e9:.2f} GB, finished {age:.0f} min ago) to a new table {target}")
        t0 = now()
        op = ta.restore_table(request={"parent": instance_path(INSTANCE), "table_id": target, "backup": b.name})
        print(f"  {hms(t0)}  restore requested; operation {op.operation.name.split('/')[-1]}")
        seen = None
        while not op.done():
            md = op.metadata
            st = (md.progress.progress_percent if md else None, table_state(ta, target))
            if st != seen:
                print(f"  {hms()}  {(now() - t0).total_seconds():6.0f} s  restore progress {st[0]}%, table state {st[1]}", flush=True)
                seen = st
            time.sleep(5)
        try:
            op.result()
        except exceptions.GoogleAPICallError as e:
            print(f"  restore FAILED: {type(e).__name__}: {e.message}")
            sys.exit(1)
        t1 = now()
        opt = op.metadata.optimize_table_operation_name
        print(f"  {hms(t1)}  {(t1 - t0).total_seconds():6.0f} s  restore operation DONE; table state {table_state(ta, target)};"
              f" optimize operation: {opt.split('/')[-1] if opt else 'none was created'}")
        # read the restored table every minute for 30 minutes, while the state and the optimize operation are polled
        minutes = int(os.environ.get("MINUTES", "30"))
        log = []
        reader = threading.Thread(target=measure, args=(f"from {kind}", target, minutes, t1, 1000, None, log))
        reader.start()
        ops = ta.transport.operations_client
        last, opt_done_at, ready_at = None, None, None
        deadline = time.time() + int(os.environ.get("MAX_OPTIMIZE_MINUTES", "45")) * 60
        while reader.is_alive() or ((ready_at is None or (opt and opt_done_at is None)) and time.time() < deadline):
            try:
                st = table_state(ta, target)
            except exceptions.GoogleAPICallError as e:
                print(f"  {hms()}  get_table: {type(e).__name__}: {e.message}")
                st = last
            if opt and opt_done_at is None:
                try:
                    o = ops.get_operation(name=opt)
                    if o.done:
                        opt_done_at = now()
                        print(f"  {hms(opt_done_at)}  {(opt_done_at - t1).total_seconds() / 60:5.1f} min after the restore: optimize operation DONE", flush=True)
                except exceptions.GoogleAPICallError as e:
                    print(f"  optimize operation: {type(e).__name__}: {e.message}")
                    opt_done_at = now()
            if st != last:
                print(f"  {hms()}  {(now() - t1).total_seconds() / 60:5.1f} min after the restore: table state {st}", flush=True)
                last = st
                if st == "READY" and ready_at is None:
                    ready_at = now()
            time.sleep(15)
        reader.join()
        print(f"  summary for {target}: restore operation {(t1 - t0).total_seconds():.0f} s;"
              f" table state READY {'%.1f min after the restore' % ((ready_at - t1).total_seconds() / 60) if ready_at else 'NOT reached'};"
              f" optimize operation {('done %.1f min after the restore' % ((opt_done_at - t1).total_seconds() / 60)) if opt_done_at else ('none' if not opt else 'still running')}")
        if log:
            p50s = [p for _, p, _ in log]
            p99s = [p for _, _, p in log]
            print(f"  client point reads over {len(log)} minutes: median of the minute p50s {statistics.median(p50s):.1f} ms,"
                  f" first 5 min p99 {max(p99s[:5]):.1f} ms worst, last 5 min p99 {max(p99s[-5:]):.1f} ms worst")
        state(**{f"restore_{kind}": {"t0": t0.isoformat(), "t1": t1.isoformat(), "end": now().isoformat()}})

    elif step == "server":
        # server-side read latency per minute for the source and both restored tables (Cloud Monitoring)
        s = state()
        for label, table, key_ in (("source", TABLE, None), ("from std", f"{TABLE}_from_std", "restore_std"), ("from hot", f"{TABLE}_from_hot", "restore_hot")):
            if key_ and key_ not in s:
                continue
            if key_:
                t1 = datetime.datetime.fromisoformat(s[key_]["t1"])
                end = datetime.datetime.fromisoformat(s[key_]["end"])
            else:
                t1, end = now() - datetime.timedelta(hours=float(os.environ.get("HOURS", "4"))), now()
            pts = server_latency(table, t1 - datetime.timedelta(minutes=1), end + datetime.timedelta(minutes=2))
            print(f"{label} ({table}): server-side ReadRows latency per minute, p50 / p99 ms (Cloud Monitoring, server/latencies)")
            for t in sorted(pts):
                rel = f"{(t - t1).total_seconds() / 60:5.0f} min" if key_ else "         "
                print(f"  {t:%H:%M} UTC {rel}  p50 {pts[t].get('p50', float('nan')):6.2f}  p99 {pts[t].get('p99', float('nan')):7.2f}")

        # did everything come back? Rows counted by SQL on the server; sizes as Bigtable reports them now
        print(f"\nrows and sizes now ({state().get('rows', 0):,} rows of 1 KB were written; compare what the backups report):")
        for kind, (bid, _) in BACKUPS.items():
            try:
                b = ta.get_backup(name=f"{CLUSTER}/backups/{bid}")
                print(f"  backup {bid}: size_bytes {b.size_bytes / 1e9:.2f} GB")
            except exceptions.GoogleAPICallError as e:
                print(f"  backup {bid}: {type(e).__name__}: {e.message}")
        mon = monitoring_v3.MetricServiceClient()
        end_s = int(time.time())
        used = {}
        for ser in mon.list_time_series(request={
                "name": f"projects/{PROJECT}",
                "filter": f'metric.type="bigtable.googleapis.com/table/bytes_used" AND resource.labels.instance="{INSTANCE}"',
                "interval": {"start_time": {"seconds": end_s - 1800}, "end_time": {"seconds": end_s}}}):
            if ser.points:
                t = ser.resource.labels["table"]
                used[t] = used.get(t, 0) + ser.points[0].value.int64_value
        with data_client() as c:
            for table in (TABLE, f"{TABLE}_from_std", f"{TABLE}_from_hot"):
                s0 = time.perf_counter()
                try:
                    n = list(c.execute_query(f"SELECT COUNT(*) AS n FROM `{table}`", INSTANCE, operation_timeout=900, attempt_timeout=900))[0]["n"]
                    took = f"{n:,} rows (COUNT(*) in {time.perf_counter() - s0:.0f} s)"
                except exceptions.GoogleAPICallError as e:
                    took = f"COUNT(*): {type(e).__name__}: {e.message[:100]}"
                print(f"  {table:<14} {took}; table/bytes_used {used.get(table, 0) / 1e9:.2f} GB")

    elif step == "drop":
        print(f"deleted {INSTANCE} (its backups first): {delete_instance(INSTANCE)}")
        if os.path.exists(STATE):
            os.remove(STATE)

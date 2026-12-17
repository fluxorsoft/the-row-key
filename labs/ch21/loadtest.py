"""Chapter 21: a load test you can repeat. Several processes, each with its own client and threads, send writes,
reads or a mix for a fixed time; the result is rows a second, request latency (median and p95), rows a second
in each interval (to see a cold start), and how busy THIS machine was (to show it was not the bottleneck).

python labs/ch21/loadtest.py prepare
python labs/ch21/loadtest.py run --mode write|read|mix|scan --seconds 120 [--procs 8 --threads 16 --batch 100]
python labs/ch21/loadtest.py cpu --minutes 60       (the cluster's CPU and node count, minute by minute)
python labs/ch21/loadtest.py scale --nodes 3
"""
import argparse
import json
import multiprocessing as mp
import os
import random
import statistics
import tempfile
import threading
import time
import zlib

TABLE = "load"
KEYS_FILE = os.path.join(tempfile.gettempdir(), "rowkey-ch21-keys.json")
FIELDS = {"amount": 8, "currency": 3, "merchant": 5, "mcc": 4, "channel": 11, "country": 2, "status": 8}


def key(n: int) -> bytes:
    """A hash prefix first, so the writes spread over the whole table (chapter 5), then the sequence number."""
    return f"{zlib.crc32(n.to_bytes(8, 'big')):08x}#{n:012d}".encode()


def worker(wid, args, start_at, out):
    try:
        work(wid, args, start_at, out)
    except Exception as e:  # always report, or the parent waits for ever
        out.put(([], {}, 0.0, [f"{type(e).__name__}: {str(e)[:160]}"]))


def work(wid, args, start_at, out):
    from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell
    from google.cloud.bigtable.data.row_filters import ValueRegexFilter

    from rowkey.clients import data_client
    from rowkey.config import INSTANCE

    written = json.load(open(KEYS_FILE)) if args.mode != "write" and os.path.exists(KEYS_FILE) else {}
    pools = [(int(w), n) for w, n in written.items() if n]
    per_range = sum(n for _, n in pools) // 16  # rows a scan of one sixteenth reads (the keys are spread evenly)
    records, counts, errors, lock = [], {}, [], threading.Lock()
    with data_client() as client:
        table = client.get_table(INSTANCE, TABLE)
        table.read_row(b"warm-up")
        if args.mode == "scan" and not per_range:  # count one sixteenth once (keys only), if no key list is at hand
            from google.cloud.bigtable.data.row_filters import CellsRowLimitFilter, RowFilterChain, StripValueTransformerFilter
            per_range = len(table.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=b"0", end_key=b"1"),
                                                          row_filter=RowFilterChain([CellsRowLimitFilter(1), StripValueTransformerFilter(True)]))))
        end = start_at + args.seconds

        def cells():
            return [SetCell("tx", f, os.urandom(size)) for f, size in FIELDS.items()]

        def random_key():
            w, n = random.choice(pools)
            return key(w * 10**6 + random.randrange(n))

        def thread(tid):
            seq, rng = 0, random.Random(wid * 1000 + tid)
            local = []
            while time.time() < start_at:
                time.sleep(0.01)
            while time.time() < end:
                s = time.perf_counter()
                op = args.mode if args.mode != "mix" else rng.choice(("write", "read"))
                try:
                    rows = one(op, tid, seq, rng)
                except Exception as e:  # an API error, or a batch with failed entries
                    local.append((time.time() - start_at, (time.perf_counter() - s) * 1000, 0, "error"))
                    errors.append(f"{type(e).__name__}: {str(getattr(e, 'message', e))[:120]}")
                    continue
                seq += rows if op == "write" else 0
                local.append((time.time() - start_at, (time.perf_counter() - s) * 1000, rows, op))
            with lock:
                records.extend(local)
                if args.mode == "write":
                    counts[wid * 1000 + tid] = seq

        def one(op, tid, seq, rng):
            if op == "write" and args.mode == "write":
                base = (wid * 1000 + tid) * 10**6 + seq
                table.bulk_mutate_rows([RowMutationEntry(key(base + i), cells()) for i in range(args.batch)])
                return args.batch
            if op == "write":
                table.mutate_row(key((wid * 1000 + tid) * 10**6 + 900_000 + seq % 99_999), cells())
                return 1
            if args.mode == "read":
                return len(table.read_rows(ReadRowsQuery(row_keys=[random_key() for _ in range(args.batch)])))
            if args.mode == "scan":
                # one sixteenth of the table (one pre-split range), every row read on the server, none sent back
                h = rng.randrange(16)
                rr = RowRange(start_key=f"{h:x}".encode(), end_key=f"{h + 1:x}".encode() if h < 15 else None)
                table.read_rows(ReadRowsQuery(row_ranges=rr, row_filter=ValueRegexFilter(b"no such value")))
                return per_range
            return 1 if table.read_row(random_key()) else 0

        threads = [threading.Thread(target=thread, args=(t,)) for t in range(args.threads)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
    t = os.times()
    out.put((records, counts, t.user + t.system, errors))


def run(args):
    start_at = time.time() + 8  # every process makes its client first, then all start together
    q = mp.Queue()
    procs = [mp.Process(target=worker, args=(w, args, start_at, q)) for w in range(args.procs)]
    for p in procs:
        p.start()
    results = [q.get() for _ in procs]
    for p in procs:
        p.join()
    records = [r for res in results for r in res[0] if r[3] != "error"]
    errors = [e for res in results for e in res[3]]
    if args.mode == "write":
        json.dump({str(k): v for res in results for k, v in res[1].items()}, open(KEYS_FILE, "w"))
    cpu = sum(res[2] for res in results)
    rows = sum(r[2] for r in records)
    print(f"{args.label}: {args.mode}, {args.procs} processes x {args.threads} threads, batch {args.batch}, {args.seconds} s")
    for op in sorted({r[3] for r in records}):
        lat = sorted(r[1] for r in records if r[3] == op)
        n = sum(r[2] for r in records if r[3] == op)
        print(f"  {op:<5}: {n / args.seconds:>9,.0f} rows a second; {len(lat) / args.seconds:>7,.0f} requests a second;"
              f" latency median {statistics.median(lat):6.1f} ms, p95 {lat[int(len(lat) * 0.95)]:6.1f} ms")
    step = args.interval
    series = []
    for i in range(0, args.seconds, step):
        series.append(sum(r[2] for r in records if i <= r[0] < i + step) / step)
    print(f"  rows a second, each {step} s: " + " ".join(f"{v / 1000:.1f}k" for v in series))
    if errors:
        print(f"  {len(errors)} failed requests, for example: {errors[0]}")
    print(f"  this machine: worker processes used {cpu / args.seconds:.1f} of {os.cpu_count()} CPU cores on average")


def cpu(args):
    from google.cloud import monitoring_v3

    from rowkey.config import INSTANCE, PROJECT
    mon = monitoring_v3.MetricServiceClient()
    now = int(time.time())
    out = {}
    for metric in ("cluster/cpu_load", "cluster/cpu_load_hottest_node", "cluster/node_count"):
        for s in mon.list_time_series(request={
                "name": f"projects/{PROJECT}", "interval": {"start_time": {"seconds": now - args.minutes * 60}, "end_time": {"seconds": now}},
                "filter": f'metric.type="bigtable.googleapis.com/{metric}" AND resource.labels.instance="{INSTANCE}"'}):
            for p in s.points:
                v = p.value.double_value if metric != "cluster/node_count" else p.value.int64_value
                out.setdefault(p.interval.end_time.strftime("%H:%M"), {})[metric.split("/")[1]] = v
    print("minute (UTC)  nodes  CPU   hottest node")
    for minute in sorted(out):
        v = out[minute]
        print(f"  {minute}       {v.get('node_count', '?'):>2}  {100 * v.get('cpu_load', 0):4.0f}%  {100 * v.get('cpu_load_hottest_node', 0):4.0f}%")


def prepare(args):
    from google.api_core import exceptions

    from rowkey.admin import instance_path, table_admin, types
    from rowkey.config import INSTANCE
    splits = [types.CreateTableRequest.Split(key=f"{i:x}".encode()) for i in range(1, 16)]
    try:
        table_admin().create_table(request={"parent": instance_path(INSTANCE), "table_id": TABLE, "initial_splits": splits,
                                            "table": types.Table(column_families={"tx": types.ColumnFamily(gc_rule=types.GcRule(max_num_versions=1))})})
        print(f"table {TABLE}: created with 16 tablets (split at the first hex digit of the key)")
    except exceptions.AlreadyExists:
        print(f"table {TABLE}: already there")
    if os.path.exists(KEYS_FILE):
        os.remove(KEYS_FILE)


def probe(args):
    """Can this machine read the table yet? (A new IAM grant takes up to two minutes to come into force.)"""
    from google.api_core import exceptions

    from rowkey.clients import data_client
    from rowkey.config import INSTANCE
    with data_client() as client:
        try:
            client.get_table(INSTANCE, TABLE).read_row(b"probe")
            print("probe ok")
        except exceptions.GoogleAPICallError as e:
            print(f"probe refused: {type(e).__name__}: {e.message[:100]}")


def scale(args):
    from google.protobuf import field_mask_pb2

    from rowkey.admin import instance_admin, instance_path, types
    from rowkey.config import INSTANCE
    ia = instance_admin()
    c = ia.list_clusters(parent=instance_path(INSTANCE)).clusters[0]
    s = time.perf_counter()
    ia.partial_update_cluster(cluster=types.Cluster(name=c.name, serve_nodes=args.nodes),
                              update_mask=field_mask_pb2.FieldMask(paths=["serve_nodes"])).result(timeout=1200)
    c = ia.get_cluster(name=c.name)
    print(f"cluster {c.name.split('/')[-1]}: {c.serve_nodes} nodes, state {c.state.name}; the change took {time.perf_counter() - s:.0f} s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step")
    ap.add_argument("--mode", default="write")
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--procs", type=int, default=8)
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--interval", type=int, default=10)
    ap.add_argument("--label", default="run")
    ap.add_argument("--minutes", type=int, default=60)
    ap.add_argument("--nodes", type=int, default=3)
    a = ap.parse_args()
    {"run": run, "cpu": cpu, "prepare": prepare, "scale": scale, "probe": probe}[a.step](a)

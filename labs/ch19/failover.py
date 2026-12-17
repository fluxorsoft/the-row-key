"""Chapter 19: fail over. A client on the multi-cluster profile writes and reads one row every 50 ms while the
London cluster (the nearer one) is deleted under it. What is simulated: a cluster that disappears for good. What
is not: a zone outage, a network partition, or a cluster that is slow but still answers.
"""
import statistics
import threading
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import ReadRowsQuery, SetCell
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter

from rowkey import keys
from rowkey.admin import instance_admin, instance_path, table_admin
from rowkey.clients import data_client
from rowkey.config import INSTANCE

LON = f"{instance_path(INSTANCE)}/clusters/{INSTANCE}-lon"
log = []          # (seconds since start, ok, milliseconds, error text)
stop = threading.Event()
t0 = time.perf_counter()


def loop(table):
    key = keys.profile_key("0000")
    i = 0
    while not stop.is_set():
        s = time.perf_counter()
        try:
            table.mutate_row(key, SetCell("profile", "status", f"loop-{i}"))
            table.read_row(key)
            log.append((s - t0, True, (time.perf_counter() - s) * 1000, ""))
        except exceptions.GoogleAPICallError as e:
            log.append((s - t0, False, (time.perf_counter() - s) * 1000, f"{type(e).__name__}: {e.message[:120]}"))
        i += 1
        time.sleep(0.05)


def stats(rows):
    ok = sorted(r[2] for r in rows if r[1])
    return f"{len(rows)} tries, {len(ok)} ok, median {statistics.median(ok):.0f} ms, p95 {ok[int(len(ok) * 0.95)]:.0f} ms" if ok else f"{len(rows)} tries, 0 ok"


with data_client() as client:
    table = client.get_table(INSTANCE, "card_profile", app_profile_id="any")
    worker = threading.Thread(target=loop, args=(table,), daemon=True)
    worker.start()
    time.sleep(20)
    ia = instance_admin()
    print("the client loop has run 20 s on profile 'any'; now delete the London cluster")
    ta = table_admin()
    remedies = [("delete the backups kept in London", lambda: [ta.delete_backup(name=b.name) for b in ta.list_backups(parent=LON)]),
                ("delete the single-cluster profile lon-only", lambda: ia.delete_app_profile(
                    request={"name": f"{instance_path(INSTANCE)}/appProfiles/lon-only", "ignore_warnings": True}))]
    while True:
        try:
            cut = time.perf_counter() - t0
            ia.delete_cluster(name=LON)
            break
        except exceptions.GoogleAPICallError as e:
            print(f"  delete_cluster refused: {type(e).__name__}: {e.message}")
            if not remedies:
                raise
            label, fix = remedies.pop(0)
            print(f"  so: {label}, then try again")
            fix()
    print(f"  London cluster deleted: the call went out at {cut:.1f} s and returned at {time.perf_counter() - t0:.1f} s")
    time.sleep(60)
    stop.set()
    worker.join()

    before = [r for r in log if r[0] < cut]
    after = [r for r in log if r[0] >= cut]
    print(f"before the cut: {stats(before)}")
    print(f"after the cut : {stats(after)}")
    errors = [r for r in after if not r[1]]
    for r in errors[:5]:
        print(f"  error at {r[0]:5.1f} s after {r[2]:,.0f} ms: {r[3]}")
    if errors:
        print(f"  {len(errors)} failed tries in all")
    slow = [r for r in after if r[2] > 1000]
    for r in slow[:5]:
        print(f"  slow try at {r[0]:5.1f} s: {r[2]:,.0f} ms ({'ok' if r[1] else 'failed'})")
    first_ok_after = next((r for r in after if r[1]), None)
    times = [r[0] for r in log if r[1]]
    gaps = [b - a for a, b in zip(times, times[1:])]
    print(f"longest time with no successful try: {max(gaps):.2f} s; the first success after the cut started at "
          f"{first_ok_after[0] - cut:.2f} s after it" if first_ok_after else "no success after the cut")
    print(f"later tries are served from Belgium: compare the medians (the laptop is in London)")
    clusters = [c.name.split("/")[-1] for c in ia.list_clusters(parent=instance_path(INSTANCE)).clusters]
    rows = sum(1 for _ in client.get_table(INSTANCE, "payments", app_profile_id="any").read_rows_stream(
        ReadRowsQuery(row_filter=CellsColumnLimitFilter(1))))
    print(f"clusters left: {', '.join(clusters)}; payments still readable through 'any': {rows:,} rows")

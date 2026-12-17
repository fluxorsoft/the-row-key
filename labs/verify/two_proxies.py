"""Verification for chapter 29, section 29.6: two proxies on the same instance and keyspace. A schema change made
through proxy A (CREATE TABLE, then ALTER TABLE ... ADD): what does proxy B do with it at once, and after the
proxy's metadata refresh (every 30 s in the source of release 0.8.0)? B is never restarted, and its session is
opened before the change, so it starts with the old schema.

Usage (in the client container): python labs/verify/two_proxies.py
"""
import datetime
import time

from cassandra.cluster import Cluster

T = "fernhollow.vfy_schema"


def connect(host):
    cluster = Cluster([host], protocol_version=4, connect_timeout=30)
    s = cluster.connect()
    s.default_timeout = 60
    return cluster, s


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S")


def run(label, s, cql):
    try:
        rows = list(s.execute(cql))
        print(f"  {now()} {label}: OK   {cql}" + (f"  -> {[tuple(r) for r in rows]}" if rows else ""), flush=True)
        return True
    except Exception as e:  # noqa: BLE001 (record whatever the proxy answers)
        print(f"  {now()} {label}: FAILED {cql}  -> {type(e).__name__}: {str(e)[:300]}", flush=True)
        return False


ca, a = connect("rowkey-proxy-a")
cb, b = connect("rowkey-proxy-b")
run("A", a, f"DROP TABLE IF EXISTS {T}")
time.sleep(35)  # let B's refresh see the table gone, so both start from the same place
print("-- CREATE TABLE through A, then B uses the table at once and later (B is not restarted)")
run("A", a, f"CREATE TABLE {T} (card_id text PRIMARY KEY, n int)")
start = time.time()
run("A", a, f"INSERT INTO {T} (card_id, n) VALUES ('1042', 1)")
for wait in (0, 10, 35, 60, 120, 300):
    time.sleep(max(0, start + wait - time.time()))
    print(f"   after {wait} s:")
    seen = run("B", b, f"SELECT card_id, n FROM {T} WHERE card_id = '1042'")
    if seen and wait >= 35:
        break

print("-- ALTER TABLE ... ADD through A, then B uses the new column at once and later")
run("A", a, f"ALTER TABLE {T} ADD note text")
start = time.time()
run("A", a, f"INSERT INTO {T} (card_id, n, note) VALUES ('1042', 2, 'written through A')")
run("A", a, f"SELECT card_id, n, note FROM {T} WHERE card_id = '1042'")
for wait in (0, 10, 35, 60, 120, 300):
    time.sleep(max(0, start + wait - time.time()))
    print(f"   after {wait} s:")
    w = run("B", b, f"INSERT INTO {T} (card_id, n, note) VALUES ('2001', 3, 'written through B')")
    r = run("B", b, f"SELECT card_id, n, note FROM {T} WHERE card_id = '1042'")
    if w and r and wait >= 35:
        break

print("-- clean up: DROP TABLE through A")
run("A", a, f"DROP TABLE IF EXISTS {T}")
ca.shutdown()
cb.shutdown()

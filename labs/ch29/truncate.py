"""Chapter 29: TRUNCATE through the proxy, then what the same connection and a new one see.

Usage (in the client container): python labs/ch29/truncate.py
"""
import time

from cassandra.cluster import Cluster

cluster = Cluster(["rowkey-proxy"], protocol_version=4, connect_timeout=30)
s = cluster.connect()
print("before: rows in cql_counts =", s.execute("SELECT count(*) FROM fernhollow.cql_counts").one()[0])
for what, cql in (("TRUNCATE fernhollow.cql_counts", "TRUNCATE fernhollow.cql_counts"),
                  ("the next query on the same connection", "SELECT count(*) FROM fernhollow.cql_counts")):
    try:
        rows = s.execute(cql)
        print(f"OK       {what}: {[tuple(r) for r in rows]}")
    except Exception as err:  # noqa: BLE001
        print(f"FAILED   {what}: {type(err).__name__}: {str(err).splitlines()[0][:160]}")
cluster.shutdown()
time.sleep(2)
cluster = Cluster(["rowkey-proxy"], protocol_version=4, connect_timeout=30)
fresh = cluster.connect()
print("a new connection: rows in cql_counts =", fresh.execute("SELECT count(*) FROM fernhollow.cql_counts").one()[0])
cluster.shutdown()

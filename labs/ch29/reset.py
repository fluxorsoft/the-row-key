"""Chapter 29: start again. Drops the lab's CQL tables on both servers (through CQL, as an application team would).

Usage (in the client container): python labs/ch29/reset.py [rowkey-cassandra] [rowkey-proxy]
On the proxy a DROP TABLE deletes the Bigtable table of the same name, so only the lab's own names are used.
"""
import sys

from cassandra.cluster import Cluster

for host in sys.argv[1:]:
    cluster = Cluster([host], protocol_version=4, connect_timeout=30)
    s = cluster.connect()
    s.default_timeout = 120
    if host == "rowkey-cassandra":
        s.execute("DROP MATERIALIZED VIEW IF EXISTS fernhollow.by_merchant")
        s.execute("DROP KEYSPACE IF EXISTS bank")
    for table in ("cql_payments", "cql_counts"):
        s.execute(f"DROP TABLE IF EXISTS fernhollow.{table}")
    print(f"{host}: the lab's CQL tables dropped (if they were there)")
    cluster.shutdown()  # without it the driver's scheduler can complain at exit

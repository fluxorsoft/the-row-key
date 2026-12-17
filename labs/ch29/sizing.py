"""Chapter 29: how many Bigtable nodes for a Cassandra cluster, with the figures Google publishes for this.

Source: "Bigtable for Cassandra users" (docs.cloud.google.com/bigtable/docs/cloud-bigtable-for-cassandra-users),
read 2026-12-17; run.sh fetches the page and checks the figures are still there before this runs.
  - storage: divide the flushed size from nodetool tablestats by the replication factor (Bigtable counts one copy),
    then divide by 3.5 TB per SSD node (5 TB x 0.70)
  - compute: divide sustained reads plus writes per second by 10,000 per SSD node (more for low latency)
  - nodes = the larger of the two; if in doubt, as many nodes as typical Cassandra machines
  - HDD: 16 TB a node, but only about 500 rows read per second a node
  - several data centres: a cluster per data centre, each able to take ALL writes and the reads of at least two
"""
import math
from dataclasses import dataclass

SSD_TB_PER_NODE, FILL = 5.0, 0.70
SSD_QPS_PER_NODE = 10_000
HDD_TB_PER_NODE, HDD_ROWS_READ_PER_NODE = 16.0, 500


@dataclass
class DataCentre:
    name: str
    machines: int
    reads_per_s: int
    writes_per_s: int


@dataclass
class CassandraCluster:
    name: str
    flushed_tb: float          # total on-disk size from nodetool tablestats, all replicas
    replication_factor: int    # per data centre
    dcs: list[DataCentre]


def size(c: CassandraCluster) -> None:
    copies = c.replication_factor * len(c.dcs)
    one_copy = c.flushed_tb / copies
    storage_nodes = math.ceil(one_copy / (SSD_TB_PER_NODE * FILL))
    writes = sum(dc.writes_per_s for dc in c.dcs)
    print(f"{c.name}: {sum(d.machines for d in c.dcs)} Cassandra machines in {len(c.dcs)} data centre(s), RF {c.replication_factor}")
    print(f"    storage: {c.flushed_tb} TB on disk / {copies} copies = {one_copy:.2f} TB of data"
          f" / 3.5 TB a node = {storage_nodes} SSD node(s)")
    for dc in c.dcs:
        # each Bigtable cluster takes every write in the instance, and reads for itself and one more data centre
        other_reads = max((d.reads_per_s for d in c.dcs if d is not dc), default=0)
        qps = writes + dc.reads_per_s + (other_reads if len(c.dcs) > 1 else 0)
        compute_nodes = math.ceil(qps / SSD_QPS_PER_NODE)
        nodes = max(storage_nodes, compute_nodes)
        print(f"    cluster for {dc.name}: {qps:,} operations/s / 10,000 = {compute_nodes} node(s) for compute"
              f" -> {nodes} SSD node(s) (if in doubt: {dc.machines}, one per Cassandra machine)")
    hdd = math.ceil(one_copy / HDD_TB_PER_NODE)
    reads = max(dc.reads_per_s for dc in c.dcs)
    print(f"    HDD instead: {hdd} node(s) would hold the data, but {reads:,} reads/s need"
          f" {math.ceil(reads / HDD_ROWS_READ_PER_NODE)} HDD nodes at about 500 rows a second each\n")


# Fernhollow's old card cluster: one data centre, six machines, three copies of everything
size(CassandraCluster("Fernhollow cards (today)", flushed_tb=7.2, replication_factor=3,
                      dcs=[DataCentre("london", 6, reads_per_s=18_000, writes_per_s=9_000)]))
# The same data with a second data centre for the disaster plan
size(CassandraCluster("Fernhollow cards (two data centres)", flushed_tb=14.4, replication_factor=3,
                      dcs=[DataCentre("london", 6, reads_per_s=18_000, writes_per_s=9_000),
                           DataCentre("manchester", 6, reads_per_s=6_000, writes_per_s=0)]))
# A storage-heavy archive: the storage sets the node count, not the traffic
size(CassandraCluster("Statement archive", flushed_tb=36.0, replication_factor=3,
                      dcs=[DataCentre("london", 12, reads_per_s=800, writes_per_s=1_500)]))

"""One place that makes the Bigtable clients, so every lab connects the same way."""
import logging

from google.cloud.bigtable.data import BigtableDataClient

from rowkey.config import PROJECT

# The data client sends its own latency and retry metrics to Cloud Monitoring in the background. In a script
# that lives for a second or two the last export can fail and print a long error. It does not affect reads
# or writes; the labs keep that logger quiet so the output stays readable. Chapter 20 turns the metrics to use.
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)


def data_client(**kwargs) -> BigtableDataClient:
    """A data client for reads and writes (it cannot create or change tables)."""
    return BigtableDataClient(project=PROJECT, **kwargs)


def admin_client():
    """An admin client for tables, column families and views (it is a different API from the data API).

    It gives you the two admin services: .table_admin_client (tables, families, authorized views) and
    .instance_admin_client (instances, clusters, app profiles, logical and materialized views).
    """
    from google.cloud import bigtable

    return bigtable.Client(project=PROJECT, admin=True)

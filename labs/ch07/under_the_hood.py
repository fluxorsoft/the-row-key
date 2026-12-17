"""Chapter 7: what you can see of Bigtable's insides from the outside. Nothing here is guessed: each step asks
the service a question and prints the answer."""
import sys
import time

from google.cloud import bigtable_admin_v2 as adm
from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, SetCell

from rowkey import keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE, PROJECT

SPLITS = "ch07_splits"
step = sys.argv[1]
admin = admin_client()
tables, instances = admin.table_admin_client, admin.instance_admin_client


def show_samples(table) -> None:
    samples = table.sample_row_keys()
    print(f"{table.table_id}: {len(samples)} sample(s)")
    for key, offset in samples:
        print(f"    rows up to {key.decode() or '(the end of the table)':<24} offset_bytes = {offset:>13,}")


if step == "cluster":
    for cluster in instances.list_clusters(parent=schema.PARENT).clusters:
        print(f"cluster   {cluster.name.split('/')[-1]}")
        print(f"    zone      {cluster.location.split('/')[-1]}")
        print(f"    nodes     {cluster.serve_nodes}   (compute: what serves reads and writes)")
        print(f"    storage   {cluster.default_storage_type.name}   (kept apart from the nodes)")
        print(f"    state     {cluster.state.name}")
    for profile in instances.list_app_profiles(parent=schema.PARENT):
        routing = profile.single_cluster_routing
        print(f"app profile '{profile.name.split('/')[-1]}': routes to {routing.cluster_id}, single-row transactions {routing.allow_transactional_writes}")

elif step == "tablets":
    with data_client() as client:
        show_samples(client.get_table(INSTANCE, "payments"))
        show_samples(client.get_table(INSTANCE, "card_profile"))
        show_samples(client.get_table(INSTANCE, "weather-data"))

elif step == "splits":
    # a table can be created already cut into pieces: the only time you choose where a tablet ends
    schema.drop_table(admin, SPLITS)
    tables.create_table(request=adm.CreateTableRequest(
        parent=schema.PARENT, table_id=SPLITS, table=adm.Table(column_families={"tx": schema.family(schema.keep_versions(1))}),
        initial_splits=[adm.CreateTableRequest.Split(key=k) for k in (b"card#3", b"card#5", b"card#7")]))
    print(f"created {SPLITS} with split points card#3, card#5, card#7")
    with data_client() as client:
        show_samples(client.get_table(INSTANCE, SPLITS))
    print(f"deleted {SPLITS}: {schema.drop_table(admin, SPLITS)}")

elif step == "states":
    table = tables.get_table(request=adm.GetTableRequest(name=schema.table_name("payments"), view=adm.Table.View.FULL))
    for cluster_id, state in table.cluster_states.items():
        print(f"payments on {cluster_id}: replication {state.replication_state.name}, "
              f"encryption {state.encryption_info[0].encryption_type.name}")
    print(f"timestamp granularity: {table.granularity.name}; deletion protection: {table.deletion_protection}; "
          f"change stream: {'on' if table.change_stream_config.retention_period else 'off'}")

elif step == "consistency":
    name = schema.table_name("payments")
    with data_client() as client:
        table = client.get_table(INSTANCE, "payments")
        key = keys.payment_key("0000", 1)
        # read your own write: 200 writes, each read back at once
        seen = 0
        for i in range(200):
            value = str(i).encode()
            table.mutate_row(key, [SetCell("tx", b"status", value, timestamp_micros=1000)])
            seen += table.read_row(key).cells[0].value == value
        print(f"200 writes, each read back straight away: {seen} of 200 reads saw the value just written")
        token = tables.generate_consistency_token(name=name).consistency_token
        print(f"a consistency token for 'everything written so far': {token[:24]}... ({len(token)} characters)")
        start = time.perf_counter()
        answer = tables.check_consistency(name=name, consistency_token=token).consistent
        print(f"has every cluster caught up to that point? {answer} (asked {1000 * (time.perf_counter() - start):.0f} ms later; one cluster, so nothing to wait for)")
        table.mutate_row(key, [DeleteAllFromRow()])

elif step == "load":
    # the node's own view of the last hour, from Cloud Monitoring (the labs before this one are in it)
    from google.cloud import monitoring_v3

    monitoring = monitoring_v3.MetricServiceClient()
    now = int(time.time())

    def series(metric, extra=""):
        flt = f'metric.type="bigtable.googleapis.com/{metric}" AND resource.labels.instance="{INSTANCE}"{extra}'
        return monitoring.list_time_series(request={"name": f"projects/{PROJECT}", "filter": flt, "interval": {
            "start_time": {"seconds": now - 3600}, "end_time": {"seconds": now}}})

    for ts in series("cluster/cpu_load"):
        values = [p.value.double_value for p in ts.points]
        print(f"node CPU, last hour, one point a minute: lowest {100 * min(values):.1f}%, highest {100 * max(values):.1f}%, now {100 * values[0]:.1f}%")
    for ts in series("cluster/storage_utilization"):
        print(f"storage used ({ts.metric.labels['storage_type']}): {100 * ts.points[0].value.double_value:.4f}% of what one node may hold")
    for ts in series("table/bytes_used"):
        if ts.resource.labels["table"] in ("payments", "card_profile", "weather-data"):
            print(f"table {ts.resource.labels['table']:<13} {ts.points[0].value.int64_value / 1e6:8.1f} MB on disk ({ts.metric.labels['storage_type']})")
    with data_client() as client:
        rows = client.get_table(INSTANCE, "payments").read_rows(ReadRowsQuery())
        raw = sum(len(r.row_key) + sum(len(c.qualifier) + len(c.value) + 8 for c in r.cells) for r in rows)
        print(f"payments as the client sees it: {len(rows):,} rows, about {raw / 1e6:.1f} MB of keys, column names, timestamps and values")

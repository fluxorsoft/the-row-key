"""Chapter 23: what an instance and its tables say about encryption, and what happens when the key is disabled.

Steps: show, watch. BT_INSTANCE names the instance (cmek.sh sets it to the chapter 21 instance).
"""
import sys
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import ReadRowsQuery

from rowkey.admin import instance_admin, instance_path, table_admin, types
from rowkey.clients import data_client
from rowkey.config import INSTANCE

step = sys.argv[1]
ta = table_admin()


def table_encryption(table: str) -> str:
    t = ta.get_table(request={"name": f"{instance_path(INSTANCE)}/tables/{table}", "view": types.Table.View.ENCRYPTION_VIEW})
    out = []
    for cluster, state in t.cluster_states.items():
        for info in state.encryption_info:
            version = info.kms_key_version.split("/")[-1] if info.kms_key_version else "-"
            status = info.encryption_status.message or f"code {info.encryption_status.code}"
            out.append(f"{cluster}: {info.encryption_type.name}, key version {version}, status {status}")
    return "; ".join(out) or "(no encryption info yet)"


if step == "show":
    for c in instance_admin().list_clusters(parent=instance_path(INSTANCE)).clusters:
        print(f"cluster {c.name.split('/')[-1]}: kms_key_name = {c.encryption_config.kms_key_name.split('/locations/')[-1] or '(Google-managed)'}")
    for t in ta.list_tables(parent=instance_path(INSTANCE)):
        name = t.name.split("/")[-1]
        print(f"table {name}: {table_encryption(name)}")
    lab = ta.get_table(request={"name": f"{instance_path('rowkey-lab')}/tables/card_profile", "view": types.Table.View.ENCRYPTION_VIEW})
    for cluster, state in lab.cluster_states.items():
        print(f"for comparison, rowkey-lab card_profile on {cluster}: {state.encryption_info[0].encryption_type.name}")

elif step == "watch":
    with data_client() as client:
        table = client.get_table(INSTANCE, "load")
        start = time.time()
        while time.time() - start < 300:
            s = time.perf_counter()
            try:
                n = len(table.read_rows(ReadRowsQuery(limit=10), operation_timeout=10))
                result = f"read {n} rows in {1000 * (time.perf_counter() - s):.0f} ms"
            except exceptions.GoogleAPICallError as e:
                result = f"{type(e).__name__}: {e.message[:140]}"
            print(f"  +{time.time() - start:3.0f} s  {result}  | table says: {table_encryption('load')}")
            time.sleep(15)

"""Chapter 18: size the card store from what the labs measured, with the documented per-node figures.

Measured here, from the instance: rows and bytes per payment (as the client counts them) and the bytes on disk
(Cloud Monitoring). Assumed: the bank's volumes, written out below so you can change them.
"""
import math
import time

from google.cloud import monitoring_v3
from google.cloud.bigtable.data import ReadRowsQuery

from rowkey.clients import data_client
from rowkey.config import INSTANCE, PROJECT

# Documented figures for one SSD node (typical workload, 1 KB rows). Re-check them on the performance and quotas
# pages before you rely on them; they change as the service improves.
NODE_READS_PER_S = 14_000       # rows read a second, point reads
NODE_WRITES_PER_S = 14_000      # rows written a second
NODE_SSD_TB = 5.0               # storage one SSD node may hold
CPU_TARGET = 0.70               # plan to run a single cluster at no more than 70% CPU
STORAGE_TARGET = 0.70           # and its storage at no more than 70% of what the nodes may hold

# The bank (assumptions, not measurements)
CARDS = 5_000_000
YEARS_KEPT = 7
PEAK_TO_AVERAGE = 20            # the busiest minute of the year against the yearly average

# 1. Measured: what one payment costs in bytes
with data_client() as client:
    rows = client.get_table(INSTANCE, "payments").read_rows(ReadRowsQuery())
raw = sum(len(r.row_key) + sum(len(c.qualifier) + len(c.value) + 8 for c in r.cells) for r in rows)
cards = len({r.row_key.split(b"#")[1] for r in rows})
days = 90
per_card_day = len(rows) / cards / days
print("measured on the lab's card store (payments table):")
print(f"  {len(rows):,} payments, {cards} cards, {days} days -> {per_card_day:.2f} payments a card a day")
print(f"  {raw / len(rows):.0f} bytes a payment as the client counts them (key, 7 column names, timestamps, values)")

monitoring = monitoring_v3.MetricServiceClient()
now = int(time.time())
flt = f'metric.type="bigtable.googleapis.com/table/bytes_used" AND resource.labels.instance="{INSTANCE}" AND resource.labels.table="payments"'
disk = 0
for ts in monitoring.list_time_series(request={"name": f"projects/{PROJECT}", "filter": flt,
                                               "interval": {"start_time": {"seconds": now - 3600}, "end_time": {"seconds": now}}}):
    disk = max(disk, ts.points[0].value.int64_value)
if disk:
    print(f"  {disk / 1e6:.1f} MB on disk (Cloud Monitoring, table/bytes_used) -> {disk / len(rows):.0f} bytes a payment after compression")
bytes_per_payment = disk / len(rows) if disk else raw / len(rows)

# 2. The bank's load, from the per-card rate the lab data has
per_day = CARDS * per_card_day
avg = per_day / 86_400
peak = avg * PEAK_TO_AVERAGE
# every payment: write the payment (Q1), add to the counter (Q4 write), read the profile (Q5) and the counter (Q4)
writes_peak, reads_peak = 2 * peak, 2 * peak
# the app: each card opened twice a day, each time the latest 10 payments (Q2): one scan of 10 rows
app_reads_peak = CARDS * 2 * 10 / 86_400 * PEAK_TO_AVERAGE
print(f"\nthe bank: {CARDS:,} cards, {per_day / 1e6:.1f} million payments a day, {avg:,.0f} a second on average,"
      f" {peak:,.0f} at the peak (x{PEAK_TO_AVERAGE})")
print(f"  at the peak: {writes_peak:,.0f} rows written a second (payment + counter),"
      f" {reads_peak + app_reads_peak:,.0f} rows read a second (profile, counter, app's latest 10)")
print("  (a scan of 10 rows is counted as 10 point reads: generous, scans cost less a row)")

# 3. Nodes for throughput and for storage; the cluster needs the larger of the two
write_nodes = writes_peak / (NODE_WRITES_PER_S * CPU_TARGET)
read_nodes = (reads_peak + app_reads_peak) / (NODE_READS_PER_S * CPU_TARGET)
tput_nodes = write_nodes + read_nodes
stored_tb = per_day * 365 * YEARS_KEPT * bytes_per_payment / 1e12
storage_nodes = stored_tb / (NODE_SSD_TB * STORAGE_TARGET)
print(f"\nnodes for the work:    writes {write_nodes:.2f} + reads {read_nodes:.2f} = {tput_nodes:.2f}"
      f"  (per node {NODE_WRITES_PER_S:,} writes or {NODE_READS_PER_S:,} reads a second, at {CPU_TARGET:.0%} CPU)")
print(f"nodes for the storage: {stored_tb:.2f} TB after {YEARS_KEPT} years / ({NODE_SSD_TB} TB x {STORAGE_TARGET:.0%}) = {storage_nodes:.2f}")
need = max(1, math.ceil(max(tput_nodes, storage_nodes)))
print(f"-> one cluster of {need} SSD node(s); the larger need is {'storage' if storage_nodes > tput_nodes else 'the work'}")
print(f"-> autoscaling: min {max(1, math.ceil(tput_nodes / PEAK_TO_AVERAGE))} (the average hour needs {tput_nodes / PEAK_TO_AVERAGE:.2f}),"
      f" max {need * 2} (twice the peak, for a bad day), CPU target {CPU_TARGET:.0%}")
for years in (1, 3, YEARS_KEPT):
    tb = per_day * 365 * years * bytes_per_payment / 1e12
    print(f"   after {years} year(s): {tb:5.2f} TB stored, {math.ceil(tb / (NODE_SSD_TB * STORAGE_TARGET))} node(s) for storage")

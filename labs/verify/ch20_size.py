"""Verification for chapter 20: how big ch20_bulk is by table/bytes_used, hour by hour, so the hot tablets tool's
1 GB floor can be checked before the hotspot is made again. Reads Cloud Monitoring only."""
import os
import time

from google.cloud import monitoring_v3

from rowkey.config import INSTANCE, PROJECT

TABLE = os.environ.get("TABLE", "ch20_bulk")
HOURS = int(os.environ.get("HOURS", "24"))
STEP = int(os.environ.get("STEP_MIN", "60"))  # minutes in each step
A = monitoring_v3.Aggregation
mon = monitoring_v3.MetricServiceClient()
now = int(time.time())
series = list(mon.list_time_series(request={
    "name": f"projects/{PROJECT}",
    "filter": f'metric.type="bigtable.googleapis.com/table/bytes_used" AND resource.labels.instance="{INSTANCE}"'
              f' AND resource.labels.table="{TABLE}"',
    "interval": {"start_time": {"seconds": now - HOURS * 3600}, "end_time": {"seconds": now}},
    "aggregation": {"alignment_period": {"seconds": STEP * 60}, "per_series_aligner": A.Aligner.ALIGN_MAX}}))
print(f"table/bytes_used for {TABLE}, the largest value in each {STEP} minutes of the last {HOURS} hours (UTC):")
for s in series:
    for p in reversed(s.points):
        print(f"  {p.interval.end_time:%Y-%m-%d %H:%M}  {p.value.int64_value / 1e9:6.2f} GB  ({p.value.int64_value:,} bytes)")
if not series:
    print("  no points")

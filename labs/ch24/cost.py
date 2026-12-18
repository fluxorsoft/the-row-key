"""Chapter 24: what it costs. What this book's labs really cost (the billing export, read with the BigQuery REST
API), then the card store's monthly bill from list prices, line by line, and the levers that change it.

Steps: billing, model.
The billing export table is found by listing the dataset (its name carries the billing account id, which is never
printed). Set BILLING_DATASET if yours is not called billing_export.
"""
import os
import sys

import google.auth
from google.auth.transport.requests import AuthorizedSession

from rowkey.config import PROJECT

step = sys.argv[1]

if step == "billing":
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/bigquery.readonly"])
    http = AuthorizedSession(creds)
    api = f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}"
    dataset = os.environ.get("BILLING_DATASET", "billing_export")
    tables = http.get(f"{api}/datasets/{dataset}/tables").json().get("tables", [])
    table = next(t["tableReference"]["tableId"] for t in tables if t["tableReference"]["tableId"].startswith("gcp_billing_export_v1_"))
    since = os.environ.get("SINCE", "2026-12-17")
    sql = f"""
      SELECT service.description AS service, sku.description AS sku,
             ROUND(SUM(cost), 4) AS gross,
             ROUND(SUM((SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) AS c)), 4) AS credits,
             ROUND(SUM(usage.amount_in_pricing_units), 3) AS used, ANY_VALUE(usage.pricing_unit) AS unit,
             FORMAT_TIMESTAMP('%Y-%m-%d %H:%M', MAX(export_time)) AS latest_export,
             ANY_VALUE(currency) AS currency, ANY_VALUE(currency_conversion_rate) AS rate
      FROM `{PROJECT}.{dataset}.{table}`
      WHERE usage_start_time >= TIMESTAMP(@since) AND project.id = @project
        AND service.description IN ('Cloud Bigtable', 'Dataflow', 'Compute Engine', 'Cloud Key Management Service (KMS)',
                                    'Cloud Monitoring', 'Cloud Storage', 'Networking', 'Cloud Logging')
      GROUP BY service, sku HAVING gross > 0 OR used > 0
      ORDER BY service, gross DESC"""
    body = {"query": sql, "useLegacySql": False, "timeoutMs": 60000, "parameterMode": "NAMED",
            "queryParameters": [{"name": "since", "parameterType": {"type": "STRING"}, "parameterValue": {"value": since}},
                                {"name": "project", "parameterType": {"type": "STRING"}, "parameterValue": {"value": PROJECT}}]}
    r = http.post(f"{api}/queries", json=body).json()
    if "error" in r:
        sys.exit(f"query refused: {r['error']['message']}")
    fields = [f["name"] for f in r["schema"]["fields"]]
    rows = [dict(zip(fields, (c["v"] for c in row["f"]))) for row in r.get("rows", [])]
    # cost is in the billing account's currency; currency_conversion_rate converts from US dollars
    cur = rows[0]["currency"] if rows else "?"
    rate = float(rows[0]["rate"]) if rows else 1.0
    print(f"the book's services in this project since {since} ({cur}, the billing account's currency; credits are negative; billing data arrives hours late)")
    total_g = total_c = 0.0
    latest = ""
    for row in rows:
        g, c = float(row["gross"]), float(row["credits"])
        total_g += g; total_c += c
        latest = max(latest, row["latest_export"] or "")
        print(f"  {row['service'][:22]:<22} {row['sku'][:52]:<52} {float(row['used']):>11,.3f} {row['unit'][:16]:<16} {g:>8.4f} {c:>9.4f}")
    print(f"  {'total':<75} {'':<29}{total_g:>8.4f} {total_c:>9.4f}  -> net {total_g + total_c:.4f}")
    if cur != "USD":
        print(f"  gross in US dollars: {total_g / rate:.4f} (conversion rate {rate:.5f} {cur} to the dollar)")
    print(f"  ({r.get('totalBytesProcessed', '?')} bytes scanned; newest export row {latest or 'none'} UTC)")

elif step == "model":
    H = 730  # hours in an average month
    # London (europe-west2) list prices, Enterprise edition, from the pricing page read on 2026-12-17.
    # Node: per node-hour. Storage, backups and replication: per GiB (2**30 bytes), a month.
    P = {"node_london": 0.78, "ssd_gb": 0.20, "hdd_gb": 0.031, "backup_gb": 0.031, "hot_backup_gb": 0.1416,
         "replication_gb": 0.12, "spu_hour": 1.014 / 1000}
    GiB = 2 ** 30
    # The card store of chapter 18: 5 million cards, 15 million payments a day, 141 bytes a payment on disk
    payments_day, bytes_each, years = 15_000_000, 141, 1
    stored_gb = payments_day * 365 * years * bytes_each / GiB    # in GiB, the unit the prices use
    written_gb_month = payments_day * 30 * 400 / GiB    # what replication carries: the writes, about 400 bytes each on the wire
    lines = [
        ("nodes: one cluster, 4 nodes, all month", 4 * H * P["node_london"]),
        (f"storage: {stored_gb:,.0f} GiB on SSD (after {years} year)", stored_gb * P["ssd_gb"]),
        (f"backups: a daily standard backup kept 7 days, about {stored_gb * 1.1:,.0f} GiB stored", stored_gb * 1.1 * P["backup_gb"]),
        ("Data Boost: a nightly 2-hour export at 4,000 SPUs", 30 * 2 * 4000 * P["spu_hour"]),
    ]
    base = sum(v for _, v in lines)
    print(f"the card store, one region (London), list prices, a {H}-hour month:")
    for label, v in lines:
        print(f"  {label:<70} USD {v:>9,.2f}")
    print(f"  {'total':<70} USD {base:>9,.2f}")
    repl = 4 * H * P["node_london"] + stored_gb * P["ssd_gb"] + written_gb_month * P["replication_gb"]
    print(f"\nadd a second region (a replica cluster of 4 nodes, its storage, {written_gb_month:,.0f} GiB of replication): + USD {repl:,.2f}")
    print("\nthe levers (each against the one-region total above):")
    auto = (4 * 8 + 2 * 16) / 24   # autoscaling: 4 nodes for the 8 busy hours, 2 for the rest of the day
    levers = [
        (f"autoscaling: {auto:.1f} nodes on average in place of 4", (auto - 4) * H * P["node_london"]),
        ("committed use, 1 year (about 20% off nodes)", -0.20 * 4 * H * P["node_london"]),
        ("committed use, 3 years (about 40% off nodes)", -0.40 * 4 * H * P["node_london"]),
        ("payments older than 90 days on infrequent-access storage (Preview)", -(stored_gb * (275 / 365)) * (P["ssd_gb"] - P["hdd_gb"])),
        ("keep backups 3 days, not 7", -stored_gb * 1.1 * P["backup_gb"] * 4 / 7),
        ("Data Boost replaced by a bigger cluster for the export (2 more nodes, 2 hours a night)", 30 * 2 * 2 * P["node_london"] - 30 * 2 * 4000 * P["spu_hour"]),
    ]
    for label, v in levers:
        print(f"  {label:<78} {'+' if v > 0 else '-'} USD {abs(v):>8,.2f}")
    print("\nwhat this model leaves out: network egress to the internet, the client machines, Cloud Monitoring beyond the"
          " free metrics, and the free trial credit. Hours: a node is billed for at least one hour.")

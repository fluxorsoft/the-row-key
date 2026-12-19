# Part 5 spend ledger (chapters 18 to 24)

Every paid resource the Part 5 labs created, with its size, when it was created and deleted (UTC) and an estimate
from list prices. The cap for the whole of Part 5 is USD 15 of list price, paid from the project's free trial
credit. The billing export (chapter 24) is the real figure; this ledger is the estimate made before and during.

Prices used (pricing page, read 2026-12-17): node USD 0.78 an hour in London (europe-west2), Enterprise; Belgium
(europe-west1) not printed on the page, taken as the same 0.78 to be safe; Enterprise Plus 0.85/0.65 of Enterprise,
about 1.02 in London. **Bigtable bills a minimum of one hour for each node, for the largest number of nodes in
each hour.** SSD storage about 0.20 a GB-month in London; standard backup about 0.026, hot backup about 0.12 a
GB-month; replication between regions in Europe about 0.12 a GB; Data Boost 0.845 for 1,000 SPU-hours, at least
60 SPU-seconds a request. Cloud KMS software key version about 0.06 a month (prorated). Free: the trial instance
`rowkey-lab`, its backups while the trial lasts, Cloud Monitoring alert policies on these metrics.

| Resource | Size | Created (UTC) | Deleted (UTC) | Estimate (USD) |
|---|---|---|---|---|
| ch18 instance `rowkey-tf` (Terraform), cluster rowkey-tf-c1 europe-west2-b | 1 node SSD, Enterprise, autoscaling 1 to 2 (stayed at 1) | 2026-12-17 17:28 | 2026-12-17 17:29 | 0.78 (1 node-hour minimum) |
| ch19 instance `rowkey-repl`, first run (stopped by two client errors, then teardown failed; deleted by hand) | 2 clusters x 1 node SSD (europe-west2-b, europe-west1-b) | 2026-12-17 17:35 | 2026-12-17 18:16 | 1.56 (2 node-hours) |
| ch21 trial of the load generator: VM `rowkey-loadgen`, network, bucket, service account (against the free instance) | e2-standard-4 Spot, no public IP | 2026-12-17 18:19 | 2026-12-17 18:39 | 0.02 |
| ch19 instance `rowkey-repl`, recorded run (with the ch22 backup copies and restores) | 2 clusters x 1 node SSD; backups under 1 MB | 2026-12-17 18:17 | 2026-12-17 18:54 | 1.56 (2 node-hours) |
| ch21 instance `rowkey-perf`, first run (stopped: the VM's new grant was not yet in force) with VM, network, bucket | 1 node SSD, CMEK; e2-standard-4 Spot | 2026-12-17 18:55 | 2026-12-17 19:00 | 0.79 (1 node-hour) |
| Cloud KMS key ring `rowkey-ring`, key `rowkey-cmek` (europe-west2), version 1 | software key | 2026-12-17 18:55 | version 1 scheduled for destruction 2026-12-17 19:41 (destroyed 2026-12-18 19:41; the ring and key names stay, free) | under 0.01 |
| ch21 instance `rowkey-perf`, recorded run, with VM `rowkey-loadgen`, network, bucket, service account | 1 node SSD, CMEK, scaled to 3 nodes at 19:18; e2-standard-4 Spot | 2026-12-17 19:03 | 2026-12-17 19:40 | 2.37 (3 node-hours: the largest count in the hour; VM about 0.03) |

**Running total (estimate): USD 7.10 of list price**, under the USD 15 cap. Nothing paid is left running: the
listing at the end of the ch21 session and again afterwards showed only `rowkey-lab`, no VM, network, router,
bucket or service account of the labs, no active Dataflow job, and the key version in DESTROY_SCHEDULED.

## Chapters 22 and 26: a restore of real size, and SQL through Data Boost (2026-12-18)

Approved by the author on 2026-12-18 ("Run both"), cap USD 6 of list price for the two together, from the trial
credit. One instance serves both tests: SQL through Data Boost needs the Enterprise Plus edition (Data Boost
overview, read 2026-12-18), and the chapter 26 test fits in the hour that the chapter 22 backups must age, so one
Enterprise Plus instance for about 3.5 hours costs less than an Enterprise instance for 3.5 hours plus a second,
Enterprise Plus, instance. Nodes are charged "each hour for the maximum number of nodes that exist during that
hour" (pricing page, read 2026-12-18), so the session starts at the top of a clock hour.
Runner: `labs/ch22/real_size.sh` (outputs `labs/ch22/real_size.out.txt`, `labs/ch26/boost_sql.out.txt`).

| Resource | Size | Created (UTC) | Deleted (UTC) | Estimate (USD) |
|---|---|---|---|---|
| instance `rowkey-dr`, cluster rowkey-dr-c1 europe-west2-b, Enterprise Plus; table `big`, restored tables `big_from_std` and `big_from_hot`, app profiles `boost` and `nodes` | 1 node SSD; 4,000,000 rows of 1 KB (table/bytes_used 4.29 GB), three copies at most | 2026-12-18 23:00 | 2026-12-19 01:36 | 3.06 (3 clock hours x 1.02: 23, 00 and 01) |
| storage of the three tables | about 18 GB-hours in all | 2026-12-18 23:00 | 2026-12-19 01:36 | under 0.01 |
| backups `big-std` (standard) and `big-hot` (hot) on rowkey-dr-c1 | 1.30 GB each as reported, kept about 2 hours | 2026-12-18 23:28 | 2026-12-19 01:36 (with the instance) | under 0.01 |
| Data Boost SPUs (profile `boost`), host project pays | four queries; at most 249 SPUs for about two minutes, under 5 SPU-hours | 2026-12-19 00:20 | 2026-12-19 00:28 | under 0.01 |

**Total for these two tests (estimate): USD 3.08 of list price**, under the USD 6 cap (the plan was 4.14: the
session ended at 01:36, inside a third clock hour). Nothing paid is left: at 01:37 UTC the instance list showed only
`rowkey-lab` (with its `default` app profile and no backups), and listing backups or app profiles on `rowkey-dr`
returned NOT_FOUND. No VM, bucket, network or key was created for these tests.

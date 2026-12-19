# The Row Key: lab repository

The labs for the book *The Row Key: Design, build and run Google Cloud Bigtable*. One folder per chapter under
`labs/`, each with a `run.sh` you can run and the output it produced when it was recorded (`run.out.txt`).

Work in progress: the labs are added chapter by chapter.

Chapters 18, 19, 21 and 22 (`labs/ch22/real_size.sh`, which also runs the chapter 26 test) create paid resources for one session and delete them at the end, also if a step fails;
`docs/spend-part5.md` lists what each cost from list prices.

## Before you start

1. A Google Cloud project with a Bigtable instance (a free trial instance is enough for most labs).
2. The Google Cloud CLI (`gcloud` and `cbt`), signed in, and Python 3.12.
3. Your settings: `cp .env.example .env` and fill it in. `.env` is never committed.
4. A Python environment: `python -m venv .venv` and `.venv/bin/pip install -r requirements.txt`
   (on Windows: `.venv\Scripts\pip`).

## Run a lab

From the repository root, for example: `bash labs/ch03/run.sh 2>&1 | tee my-ch03.txt`

## Layout

| Path | What it holds |
|---|---|
| `labs/chNN/` | The lab for chapter NN: `run.sh`, its Python files, and the recorded `run.out.txt` |
| `rowkey/` | Shared Python: settings, client helpers, row keys (`keys.py`), the generated bank data (`data.py`) |
| `tests/` | Unit tests for the shared Python: `pip install -r requirements-dev.txt`, then `python -m pytest tests` |
| `docs/design.md` | The card activity store: the questions, the tables, the row keys |
| `docs/lab-notes.md` | What the live runs showed: surprises, exact errors, measured numbers |
| `scripts/` | Shared shell helpers, and `check_outputs.sh` (run before every commit) |

## The labs

| Chapter | Lab | What it shows |
|---|---|---|
| 3 | `labs/ch03` | A first table with cbt and Python |
| 4 | `labs/ch04` | Families, columns, cells and versions; sparse rows; everything is bytes; limits tried for real |
| 5 | `labs/ch05` | Sorted order; where writes land with a time-first key and a card-first key; the key patterns; latest N |
| 6 | `labs/ch06` | The card store built and loaded (53,924 payments); the bank's questions measured on a tall and a wide design |
| 7 | `labs/ch07` | What Bigtable shows of itself: nodes and storage, tablet boundaries, consistency, load and size |
| 8 | `labs/ch08` | The data client and the admin client; timeouts, retries and failures; an app profile; batching; tests against the emulator |
| 9 | `labs/ch09` | Single writes, batches, conditional writes, read-modify-write, counters (Q4), timestamps, deletes |
| 10 | `labs/ch10` | Point reads, prefix and range scans, reverse scans, filters and what they cost, paging |
| 11 | `labs/ch11` | GoogleSQL through `execute_query`: maps, casts, key filters, versions, aggregates, what is refused, parameters |
| 12 | `labs/ch12` | An authorized view used as the fraud team, a logical view, a continuous materialized view and how fast it catches up |
| 13 | `labs/ch13` | Garbage-collection rules, what a read returns before they are applied, a rule changed afterwards, erasing one card |
| 18 | `labs/ch18` | Sizing the card store from measured numbers; the instance in Terraform (paid, one node, run in Docker): plan, apply, what the API reports, an autoscaling change, a guarded destroy |
| 19 | `labs/ch19` | Two clusters in two regions (paid): replication lag, consistency tokens, a conflict, transactions refused on multi-cluster routing, batch isolation, Data Boost from Python, fail over by deleting a cluster |
| 20 | `labs/ch20` | The metrics that matter read with Python; request stats; replication metrics; client-side metrics; a 1.5 GB table and the hot tablets tool; an alert policy |
| 21 | `labs/ch21` | A repeatable load test from a small VM next to the instance (paid): 1 node, then 3, and the cold start after scaling |
| 22 | `labs/ch22` | Standard and hot backups, restores timed, undelete, the automated backup policy, recovery drills; copies to another region and what replication does not protect against (`across.out.txt`); a standard and a hot restore of a 4 GB table on a paid instance, timed until ready, with read latency for 30 minutes (`real_size.out.txt`) |
| 23 | `labs/ch23` | Where permissions are set; the app team and the fraud team side by side; TLS; the audit trail; a customer-managed key (`cmek.out.txt`, run in the chapter 21 session) |
| 24 | `labs/ch24` | The labs' real cost from the billing export; the card store's monthly bill from list prices and the levers |
| 26 | `labs/ch26` | GoogleSQL through a Data Boost app profile from Python, on a paid Enterprise Plus instance (run inside `labs/ch22/real_size.sh`): what is refused, what runs, and the cluster's CPU against the SPUs used |
| 29 | `labs/ch29` | The Cassandra proxy adapter in Docker; one CQL application run unchanged on Cassandra and on the proxy; what works, what is refused, what is accepted but behaves differently; how the proxy stores a CQL table; sizing from a Cassandra cluster |
| 30 | `labs/ch30` | Cassandra to Bigtable: the model translated, dual write, a bulk copy, validation per card and field by field, a failed write found and repaired, cut over, roll back, the end of dual writes |
| 31 | `labs/ch31` | One payment followed through everything; the risk alert from a change stream with the Dataflow template (paid, torn down); how a counter increment stalls it; three bad-day drills: deletion protection, undelete, restore from a backup |

After the chapter 13 lab the instance holds the tables `payments` and `card_profile`, the views `fraud_view`,
`card_risk` and `merchant_daily`, and the small table `ch13_gc` (see `labs/ch13/later.sh`).

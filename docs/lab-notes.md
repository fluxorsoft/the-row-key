# Lab notes: what the live runs showed

For whoever writes the chapters. Everything here was seen on a free trial instance (one node, SSD, London) with
google-cloud-bigtable 2.52.0, gcloud 560.0.0 and cbt 1.25.1, from a laptop about 20 ms away from the instance.
The recorded outputs (`labs/chNN/run.out.txt`) are the source for exact lines; this file lists the surprises, the
exact errors and the measured numbers. Latencies include the network from the laptop: they compare designs with
each other; they are not what an application next to the instance would see.

## All labs

- Every `run.sh` calls `hide_project` (scripts/lib.sh): the output goes through `sed`, which swaps the project id
  for `your-project-id`. Error messages from Bigtable carry the full table name, project included.
- The data client in 2.52.0 is synchronous by default (`BigtableDataClient`); the asynchronous twin is
  `BigtableDataClientAsync`. The labs use the synchronous one.
- `SetCell` with a Python `int` value writes an 8-byte big-endian integer by itself. The labs call
  `keys.pence_to_bytes` so the encoding is visible.

## Chapter 4: rows, column families, columns and cells

- **Garbage collection is lazy, seen in the first minute.** Five versions written to `tx:status` (rule: keep 1)
  and to `risk:score` (rule: keep 3): the read straight after returned all five of each. The rule says what MAY be
  removed, at the next compaction. A read that wants one version must ask for one (`CellsColumnLimitFilter(1)`).
- Writing a cell again with the same timestamp replaces that version (still 5 versions, new value).
- A column nobody declared is accepted. A family nobody declared is refused:
  `NotFound: Error while mutating the row 'card#3141' (projects/.../tables/ch04_cells) : Requested column family not found.`
- Limits tried live: row key of 4,096 bytes accepted, 4,097 refused (`InvalidArgument: Row keys must be no greater
  than 4096 bytes in length`); column name of 16,384 bytes accepted, 16,385 refused (`Column qualifiers must be no
  greater than 16384 bytes in length`); an empty row key refused (`Row keys must be non-empty`); an empty value
  accepted; a 10 MB value accepted in one write.
- `cbt ls <table>` prints a family with no rule as `<never>`.
- Limits NOT tried (they need gigabytes): 100 MB per cell, 256 MB per row, about 100 families per table.

## Chapter 5: row key design

- Sorted order is byte order: `Card#1042` (capital C) first, `card#10` before `card#9`, `card-1042` after every
  `card#...` (`-` is 0x2d, `#` is 0x23).
- **Where the writes land** (worked out from the keys: 53,291 stored payments cut into 10 equal ranges, then the
  last day's 633 payments): time first 100% in the last range; card first with reversed time 9 to 11% in each;
  salted time (8 buckets) lands in 7 of the 10 ranges, busiest 23%; hashed 8 to 12%.
- **The hotspot could not be made visible on the free instance.** Both tables took the same burst (53,924 rows in
  time order, batches of 2,000): about 3,900 to 6,900 rows a second for either key, no difference between them.
  Reasons, all observed: the table is a few megabytes, so it is ONE tablet on ONE node (`sample_row_keys` returns a
  single entry, the end of the table); with one tablet every key lands in the same place whatever its design.
  `gcloud bigtable hot-tablets list` printed `Listed 0 items.` straight after the burst, two minutes later, and in
  a separate trial after five bursts in a row polled for five minutes. Cloud Monitoring showed the node's CPU at
  about 4% at the peak of that trial (1% idle): far too little for the tool to call a tablet hot.
  The chapter should show the computed landing table as the evidence and say plainly that a real hotspot needs a
  table big enough to have split (gigabytes) and several nodes.
- `sample_row_keys` on a new small table returns one sample: key empty (the end), `offset_bytes` 805,306,368. The
  offset is an estimate, not the size of the data (the table held a few megabytes).
- Latest 5 payments of card 1042: 5 rows read of the card's 278 with the reversed-time key. With the time-first
  key there is no prefix for a card: the lab read all 53,924 rows to find them.
- The Python client's `ReadRowsQuery` has no option for a reverse scan (see chapter 10).

## Chapter 6: modelling the card activity store

- Loaded: 200 cards, 40 merchants, 53,924 payments (2026-09-18 to 2026-12-16), 377,468 cells in `payments`; 200
  rows in `card_profile`. Load speed with `bulk_mutate_rows`, 2,000 rows a request, one thread: about 3,600 to
  4,100 rows a second (about 14 seconds). Loading again changes nothing: each cell carries the payment's own time
  as its timestamp, so a second load overwrites the same versions.
- `card_profile` cells are written with today's midnight (UTC) as the timestamp: the `risk` family removes cells
  older than 90 days, so a fixed date in the generator would make the rows disappear for a later reader.
- The `vel` family is created here (SUM aggregate, keep 1 day) and left empty; chapter 9 fills it.
- `cbt ls card_profile` shows the union rule as `(versions() > 5 || age() > 90d)` and the aggregate family's type.
- **Tall against wide, the honest result: at this size the latency does not separate them.** An empty round trip
  from the laptop is about 20 ms and every question lands within a few milliseconds of it (see run.out.txt for
  the run's exact figures). The wide design reads fewer cells for the same answer (270 against 1,890 for one
  card's 90 days) and was the faster of the two on the long scan, by roughly 10 ms.
  Latencies moved by 10 to 15 ms between runs minutes apart (network), which is why the lab measures the calls in
  turn. The reasons the tall design wins are not speed: one field of one payment can be changed with one small
  write (wide: read the packed value, change it, write it all back); column filters and SQL can see the fields
  (wide: they are inside one value); the materialized view of chapter 12 needs `merchant` and `amount` as
  columns; a busy card cannot grow a row without limit.
- Wide design used for the comparison: row `card#<card>#<99999999 - yyyymmdd>`, one column per payment named by
  the reversed millisecond of the day, the value `amount|currency|merchant|mcc|channel|country|status`. 16,333
  rows for the same 53,924 payments.
- Q3 with a reversed-time key: the range runs backwards, from just after the END of the period to its START.

## Chapter 7: under the hood

Only what the service answers is shown; the write path (log, memtable, SSTables, compaction) cannot be observed
from outside and the chapter must describe it from the documentation, not from this lab.

- Cluster: 1 node, SSD, zone europe-west2-c, `NODE_SCALING_FACTOR_1X`. The default app profile routes to the one
  cluster with single-row transactions allowed. The free instance reports `edition: ENTERPRISE`, `type: PRODUCTION`.
- **Tablets.** `sample_row_keys` is the only window the data API gives. Every table here, including the 55 MB
  sample table, is one tablet: one sample, the end of the table. No split could be watched: the data is far too
  small and the free instance has one node, so there is nothing to rebalance to.
- **Pre-splits do show.** A table created with `initial_splits` card#3, card#5, card#7 returns four samples with
  those keys straight away. The offsets are round estimates (805,306,368 bytes each step, on an empty table),
  not measured sizes: do not print them as sizes.
- Table states: replication `READY`, encryption `GOOGLE_DEFAULT_ENCRYPTION`, timestamp granularity `MILLIS`.
- **The Python admin client 2.52.0 has no stats view** (`Table.View` has NAME_ONLY, SCHEMA_VIEW, REPLICATION_VIEW,
  ENCRYPTION_VIEW, FULL), and `gcloud bigtable instances tables describe --view` offers the same. Row counts and
  sizes came from Cloud Monitoring and from counting.
- Read your own write: 200 writes each read back at once, 200 of 200 saw the new value. A consistency token is a
  264-character string; `check_consistency` answered `True` about 100 ms later (one cluster: nothing to wait for).
  The real use is in chapter 19 with two clusters.
- Cloud Monitoring (`bigtable.googleapis.com/...`, read with google-cloud-monitoring): node CPU over the hour
  that held the chapter 5 and 6 loads peaked at about 4%; `table/bytes_used` showed 0.0 MB for `payments` minutes
  after 53,924 rows (about 8.7 MB as the client counts keys, names and values) were loaded, and 55.0 MB for the
  sample table. The size metric lags the writes (the data is in memory and the log first). Check it again later
  before quoting a size.
- `storage_utilization` has two series: `ssd` and `ssd+infrequent_access` (the second belongs to tiered storage,
  which the labs do not turn on).

## Chapter 8: client libraries

- Two endpoints: the data client talks to `bigtable.googleapis.com`, both admin services to
  `bigtableadmin.googleapis.com`. In 2.52.0 the table admin class is named `BaseBigtableTableAdminClient`.
- A new client: about 1.9 s to create the client and the table object (channels opened and warmed), 250 to 420 ms
  for the first read, about 20 ms for each later read. One client per process, kept.
- Defaults of a table object (seconds): single-row calls 60 for the operation and 20 an attempt; `read_rows` 600
  and 20; `mutate_rows` 600 and 60. Retried by default: DeadlineExceeded and ServiceUnavailable (reads also
  Aborted and Cancelled). They can be set per table object (`get_table(..., default_operation_timeout=...)`) or
  per call (`operation_timeout=`, `attempt_timeout=`).
- Exact errors recorded:
  - 50 ms for a full read: `DeadlineExceeded: operation_timeoutof 0.1s  exceeded` (the missing space and the
    rounding to 0.1 are the library's own text).
  - attempts of 0.2 s inside a 2 s operation: retried until `DeadlineExceeded` after 2.02 s.
  - missing table: `NotFound: Not found: projects/.../tables/no_such_table`, at once, not retried.
  - missing family: `NotFound: Error while mutating the row '...' (...) : Requested column family not found.`
  - missing app profile: `NotFound: Profile no-such-profile not found.`
  - conditional write through a profile without single-row transactions:
    `FailedPrecondition: Single-row transactions are not allowed by this app profile`.
- An app profile can be created and deleted on the free instance (no cost). Deleting needs `ignore_warnings`.
- Batching, one thread, from the laptop: one request per row 42 rows a second (each write is a 20 ms round
  trip); one `bulk_mutate_rows` request about 9,000 to 10,000 rows a second; a `mutations_batcher` fed row by row
  about 18,000 to 19,000 rows a second (it sends several requests at once).
- **Emulator.** The lab starts the emulator binary itself (`<sdk root>/platform/bigtable-emulator/cbtemulator`,
  the program `gcloud beta emulators bigtable start --host-port=localhost:8086` runs), so that it knows the process
  id and stops exactly that process. If port 8086 is already in use it starts nothing and skips the tests.
  `tests/test_emulator.py` has 5 tests (latest five, prefix isolation, conditional write, a SUM counter, a missing
  family refused): all pass against the emulator in gcloud 560.0.0, and all are skipped when
  `BIGTABLE_EMULATOR_HOST` is not set (`9 passed, 5 skipped`). No SQL and no views are called against it.

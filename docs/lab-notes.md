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
  ENCRYPTION_VIEW, FULL). `gcloud bigtable instances tables describe --view stats` DOES exist in gcloud 560.0.0
  (corrected after `labs/verify/run_ch20_checks.out.txt`; an earlier note here said it did not). Row counts and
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

## Chapter 9: writing data

All writes go to card 0000 (not one of the 200) and a scratch table; both are removed at the end.

- Single write (`mutate_row`, 7 cells): about 20 ms median from the laptop, the same as an empty round trip.
- **A batch with one bad row did NOT fail row by row: the whole request was refused.** The outline expects
  "per-entry failures shown". What the instance does: with one entry naming a missing family, all 5 entries came
  back failed (`MutationsExceptionGroup: 5 failed entries from 5 attempted.`), each with its own row key in
  `Requested column family not found.`, and none of the good rows was written. The same for a 5,000-byte row key
  (`Error in field 'Entry list' : Error in element #2 : Row keys must be no greater than 4096 bytes in length`),
  for a SetCell on an aggregate family (`Column family type mismatch`) and for a timestamp that is not a whole
  millisecond. No way was found to make ONE entry fail on a healthy one-node instance: per-entry failures come
  from the serving side (a tablet that is moving, a deadline), not from a mistake in the request. Chapter 12 does
  show one: a batch through an authorized view with one row outside the view fails for that row only. The chapter
  should say: the error type lists entries because rows are applied one by one, but validate before you send,
  because a schema mistake costs the whole request.
- Conditional write (`check_and_mutate_row`): first caller `True`, second `False`; about 22 ms. The row then showed
  `profile:status` twice (blocked, active) although the family keeps 1 version: lazy garbage collection again.
  A condition on a value must take the newest version first (`CellsColumnLimitFilter(1)`, then the value filter),
  or the old version still matches.
- `row_filters.ExactValueFilter` does not exist in 2.52.0; the filter is `LiteralValueFilter`.
- Read-modify-write: `IncrementRule` on an ordinary family creates the cell (8 big-endian bytes) and
  `AppendValueRule` appends; the call returns the new cells.
- **Counters (Q4).** `AddToCell("vel", b"pay#<bucket>", 1, timestamp_micros=<bucket start>)`. The cell timestamp is
  the bucket's own start so that the family's 1-day age rule removes old buckets (a timestamp of 0 would make
  every counter eligible for removal at once). Q4 is one point read of two columns (this bucket and the one
  before it), so "the last 10 minutes" is in truth "the last 10 to 20 minutes": say so, or use 1-minute buckets.
  AddToCell and the Q4 read: about 21 ms median each.
- 400 increments from 8 threads: AddToCell gave exactly 400; read, add in the application, write back gave 68
  in the recorded run (the figure changes every run, it is never 400).
- SetCell on the aggregate family is refused: `InvalidArgument: ... : Column family type mismatch`.
- The counter and the payment are in two tables: they cannot be written in one atomic step.
- Timestamps: the newest version is the one with the newest TIMESTAMP, not the last one written. `SetCell` with a
  timestamp or with none (the client library stamps its own clock) is idempotent and so retried; with `-1` (the
  server stamps it) `is_idempotent()` is False and the client will not retry it. A timestamp that is not a whole
  millisecond is refused: `Timestamp granularity mismatch. Expected a multiple of 1000 (millisecond granularity)`.
- Deletes: `DeleteRangeFromColumn` (with or without a time range; the end is exclusive), `DeleteAllFromFamily`,
  `DeleteAllFromRow`. A row with no cells is gone. `drop_row_range` (admin API) removed a card's 278 rows in
  about 0.6 s; reading 245 keys and deleting them through the data API took under 0.1 s at this size. The admin
  call is the one for millions of rows; the spike showed it needs only a data role.
- What a delete costs inside (a marker written, space returned at compaction) cannot be seen from outside.

## Chapter 10: reading data

- Point read of one payment and `row_exists`: about 20 ms (the round trip). A missing key returns `None`.
- 20 profiles in one request (`ReadRowsQuery(row_keys=[...])`): about 22 ms. The same 20 as 20 requests: about
  410 to 490 ms. Rows come back in key order, not in the order asked.
- Prefix scan of one card (278 rows, 1,946 cells): about 31 ms. One week of that card (19 rows): about 20 ms.
  Latest 10: about 20 ms.
- With the reversed-time key a date range runs backwards: start key = just after the END of the period.
- **Reverse scans are not in the Python client 2.52.0.** `ReadRowsQuery` has no `reversed` option. The request
  field exists in the generated client (`ReadRowsRequest(reversed=True)`), but the service refuses it:
  `MethodNotImplemented: Client doesn't support reverse scans yet`. Three routes that worked:
  - `cbt read payments prefix=card#1042# reversed=true count=2` (cbt 1.25.1);
  - SQL: `ORDER BY _key DESC LIMIT 5` (about 50 to 54 ms: slower than a scan, a query is prepared and run);
  - sending the feature flag by hand (`bigtable-features` metadata, `FeatureFlags(reverse_scans=True)`) with the
    generated client: about 21 to 24 ms against 34 ms for reading the whole card and keeping the last 5. This is
    a workaround, not a supported call: show it in a box at most, and re-test on a newer client before printing.
- **cbt prints cell timestamps in the machine's local time**, daylight saving included: the same cell is 03:38 UTC
  from Python and `04:38` from cbt on a September date on this laptop. Say so where cbt output is shown.
- Filters on one card (278 rows, 1,946 cells, 10,583 value bytes): two columns by regex 556 cells; keys only 278
  cells and 0 bytes; `status = declined` 16 rows but ONLY the matching cell of each (16 cells); the whole row
  needs `ConditionalRowFilter(status, true_filter=PassAllFilter(True))` (16 rows, 112 cells); amounts of 100.00 or
  more by `ValueRangeFilter` on the big-endian bytes: 6 rows.
- Price of a filter, one card: no filter about 32 ms; filter in the application the same; filter on the server
  about 22 ms (less to send).
- Whole table (53,924 rows): no filter about 1.5 to 1.6 s; `status = declined` (2,121 rows back) about 0.24 s;
  keys only about 0.43 s. The filter saves the sending and the client's work, not the reading: every row is still
  read on the server. At 54 thousand rows that hides well; at 54 million it is minutes. This is the chapter's
  point about filters and it needs saying in words, because the small table flatters the filter.
- Paging rows: `limit=100`, next page from the last key with `start_is_inclusive=False` (3 pages: 100, 100, 78).
  Paging cells in one wide row (278 columns): `ColumnRangeFilter(start_qualifier=last, inclusive_start=False)`
  chained with `CellsRowLimitFilter(100)`.

## Chapter 11: SQL on Bigtable

- Shape of every table in SQL: `_key Bytes`, then one `Map<Bytes,Bytes>` per family. `SELECT amount` is refused
  (`Unrecognized name: amount [at 1:8]`): columns live inside the family map, `tx['amount']`.
- Casts: `CAST(tx['merchant'] AS STRING)`, `TO_INT64(tx['amount'])` for the big-endian pence. A text number needs
  two casts: `CAST(CAST(risk['score'] AS STRING) AS FLOAT64)`; one is refused: `Invalid cast from BYTES to FLOAT64`.
- The key in WHERE: `=`, `STARTS_WITH(_key, b'...')`, `LIKE 'card#1042#%'`, `>=` and `<`. `ORDER BY _key DESC
  LIMIT n` works (this is the reverse scan from Python today). The reversed time comes back with
  `TIMESTAMP_MILLIS(9999999999999 - CAST(SPLIT(CAST(_key AS STRING), '#')[OFFSET(2)] AS INT64))`.
- Versions: the default is the latest cell. `card_profile(with_history => TRUE)` returns each column as an array
  of (timestamp, value); `latest_n => 2` limits it; `as_of => TIMESTAMP(...)` reads the value as it was;
  `UNPACK((...))` gives one row per version with a `_timestamp` column.
- Aggregates work, also `COUNT(DISTINCT ...)`, `ROUND(AVG(...))`, and a window function (`RANK() OVER`).
  Totals: 53,924 payments, 40 merchants, 132,158,142 pence; 51,803 approved and 2,121 declined.
- **Refused, exact text:** INSERT `Statement not supported: InsertStatement [at 1:1]` (UPDATE, DELETE and CREATE
  TABLE the same with their own statement name); JOIN `Unsupported syntax JOIN`; a comma join `Unsupported syntax
  ,`; a subquery in WHERE `Subqueries are not supported`; UNION ALL `Unsupported syntax SELECT ... UNION ALL
  SELECT ...`; `WITH clause is not supported`.
- **Accepted, against the research notes:** a query in the FROM clause
  (`SELECT * FROM (SELECT _key, ... FROM payments) WHERE pence > 100000`). "No subqueries" is too strong: say
  "no subqueries in WHERE or SELECT".
- Parameters: `parameters={"prefix": b"card#1042#", "pence": 5000, "status": "approved"}`; types are inferred from
  the Python values. `None` needs a type: `ParameterTypeInferenceFailed: Cannot infer type of None, please provide
  the type manually.`; with `parameter_types={"key": SqlType.Bytes()}` it runs.
- A result row is a `QueryResultRow`: `row["name"]`, `row[0]` and `row.fields` (a list of pairs). It has no
  `.items()`. Column types are in `result.metadata.columns` after the rows are read.
- Measured (the calls take turns): one payment by key 25 ms through the data API, 54 ms through SQL; latest 10
  of a card 24 ms against 63 ms. The client prepares the query and then runs it on each `execute_query` call,
  two requests. Count of one card 65 ms; totals by merchant over all 53,924 rows about 0.85 s. SQL is for the
  questions the key does not answer directly, not for the serving path.
- The step on versions writes three scores for card 0000 into `card_profile` and deletes the row afterwards.

## Chapter 12: views

The recorded run used `bash labs/ch12/run.sh --fresh` (delete the three views, build them again). Without the
flag the lab keeps what is there and says `already there`.

- Creation times (owner): authorized view 0.7 s, logical view about 1 s, materialized view `merchant_daily` about
  78 s for 53,924 source rows; it answered queries with complete totals as soon as the create call returned
  (seen 6 s after it in a trial). It has 3,600 rows (40 merchants x 90 days).
- The materialized view's day comes from the row key: `FORMAT_TIMESTAMP('%Y-%m-%d', TIMESTAMP_MILLIS(9999999999999
  - CAST(SPLIT(CAST(_key AS STRING), '#')[OFFSET(2)] AS INT64)))`. No extra column was needed: no deviation from
  docs/design.md.
- **Grants for the fraud identity** (`rowkey-fraud`), none on the table or the project:
  - `gcloud bigtable authorized-views add-iam-policy-binding fraud_view --instance rowkey-lab --table card_profile
    --member serviceAccount:rowkey-fraud@<project>.iam.gserviceaccount.com --role roles/bigtable.user`
  - `roles/bigtable.reader` on the logical view `card_risk`, with `set_iam_policy` from Python: gcloud 560.0.0 has
    no IAM command for logical or materialized views (`gcloud bigtable logical-views` offers create, delete,
    describe, list, update only).
  - `gcloud bigtable instances add-iam-policy-binding rowkey-lab --member ... --role
    projects/<project>/roles/rowKeySqlCaller` (one permission, `bigtable.instances.executeQuery`): without it no
    SQL at all, even on a view the identity may read (spike finding).
  - **The grants took 121 s to come into force** (both recorded runs: the lab polls every 5 s). The documentation
    says up to two minutes; it was exactly that.
  - These three bindings stay on the instance with the views. Deleting a view deletes its bindings.
- The fraud identity signs in with a short-lived impersonated token held in an environment variable for one
  command; it is never printed or stored.
- As the fraud team, exact results:
  - read the table: `PermissionDenied: Access denied. Missing IAM permission: bigtable.tables.readRows.`
  - read through the view: only `risk` (and `vel`) cells of the row.
  - write `risk` cells and AddToCell on `vel` through the view: allowed, also for a row that did not exist.
  - write `profile:status` through the view, and DeleteAllFromRow through the view: `PermissionDenied: Cannot
    mutate from projects/.../authorizedViews/fraud_view because the mutation contains cells outside the
    Authorized View.` Deleting its own two families from the row (`DeleteAllFromFamily`) is allowed.
  - **Here a batch DID fail row by row** (the thing chapter 9 could not show): two rows through the view, one
    with a `profile` column: `1 failed entry from 2 attempted`, and the good row was written.
  - SQL on the table: refused (`bigtable.tables.readRows`). SQL on `card_risk`: allowed. SQL on
    `merchant_daily`, which it was not granted: `Missing IAM permission: bigtable.materializedViews.readRows.`
- Logical view: read only, SQL only. A column it does not select is `Unrecognized name: profile`; the data API
  does not know it at all (`NotFound: Not found: projects/.../tables/card_risk`). 19 cards have a score of 0.30
  or more. A Python float parameter needs its type: `parameter_types={"floor": SqlType.Float64()}` (the error
  otherwise: `Cannot infer type of float, must specify either FLOAT32 or FLOAT64 type manually.`).
- Materialized view: totals equal the table's (53,924 payments, 132,158,142 pence). Q6 for one merchant from the
  view about 55 to 64 ms; the same total worked out from `payments` about 0.9 to 1.2 s.
  Through the data API (`client.get_materialized_view`) its row key is the GROUP BY columns joined by the bytes
  `\x00\x01` (`b'm-001\x00\x012026-09-18'`), the family is `default`, the aggregates are 8-byte integers, and
  there is one extra cell with an empty column name and an empty value. A write to it fails in the client:
  `NotImplementedError: Mutations are not supported for materialized views`.
- **Catch-up delay, measured by polling every 0.5 s:** a new payment showed in the view after 2.9 s; five more,
  one at a time: 6.9, 6.4, 7.1, 5.1, 4.0 s (an earlier trial: 4.6 s, then 1.8 to 6.8 s). Deleting the six test
  payments: the view dropped the row again after 7.4 s (2.3 s in the trial). Say "a few seconds, under ten here",
  not a fixed figure.
- **A second materialized view on the same table was accepted** on the free trial instance: the research note
  "1 continuous materialized view per table" did not hold on 2026-12-17. The lab uses it to show the second use
  of a materialized view, the same payments keyed by merchant (`ORDER BY merchant, payment`, no GROUP BY):
  created in 72 s (32 s in a trial), row key `b'm-001\x00\x01card#1042#8202677852243'`; the 1,304 payments at
  m-007 in about 90 to 120 ms through it against 0.9 to 1.2 s scanning `payments`. The lab deletes it again.
  Re-check the limit in the documentation before the chapter states one.
- `cbt ls` lists tables only: the materialized view does not appear in it (use `gcloud bigtable
  materialized-views list` or the admin client), although it counts towards the instance's table limit.
- Listing authorized views returns names only; ask for the FULL view of one to see its prefixes and families.

## Chapter 13: garbage collection and the data lifecycle

- The four kinds of rule, set from Python and read with `cbt ls`: `versions() > 2`, `age() > 1h`,
  `(versions() > 2 || age() > 1h)` (union), `(versions() > 2 && age() > 1h)` (intersection), `<never>`.
  `cbt setgcpolicy ch13_gc v "maxversions=1 or maxage=30m"` changes one. gcloud has no command for families.
- **Expired data is served until a compaction.** Six cells written to each family (column score: now, 10 and 20
  minutes old, 2 hours old; column reason: 2 and 3 hours old). Read straight away, every family returned all
  six. What each rule would keep: versions 4, age 3, union 2, intersection 5, no rule 6. Three cells were older
  than the one-hour limit when they were written and were still served: age is judged by the cell's timestamp,
  so a backfill of old data into a family with an age rule is eligible for removal on arrival.
- **A read filter that matches the rule hides them**: versions -> `CellsColumnLimitFilter(n)`; age ->
  `TimestampRangeFilter(start=now - age)`; union -> a chain of the two; intersection -> `RowFilterUnion` (an
  interleave) of the two. The filtered reads returned exactly the counts above. With the interleave a cell that
  passes both filters comes back TWICE: the lab counts distinct cells and prints `(some twice)`.
- Versions are counted per column, not per family (the lab's own first version of the arithmetic got this wrong).
- **Retroactive.** Family `k` changed from no rule to keep 1 version: one call, no warning, no confirmation; the
  rule covers the cells written before it (4 of 6 now removable) and the read straight after still returned 6.
  NOT shown: the moment the cells really go, and that a rule put back in time saves them. Both are documented
  behaviour only; the lab could not make a compaction happen.
- `labs/ch13/later.sh` re-reads `ch13_gc` with no filter. `later.out.txt` is its output a minute after the lab:
  nothing removed yet. **To do for the chapter:** run it again after a day and after a week and record when the
  counts drop. Running `run.sh` again recreates the table and restarts that clock.
- Cell-level expiry and tiered storage were not run: tiered storage is Preview and was left off on purpose.
  Cloud Monitoring does show an `ssd+infrequent_access` storage series on the instance (chapter 7).
- **Erasing one card.** Card 0000 was given 278 payments, a profile row, a risk score and a counter; the
  materialized view counted 54,202 payments. `drop_row_range(prefix card#0000#)` on `payments` took about 0.8 to
  1.0 s and was accepted on a table that has a continuous materialized view; the profile row went with
  `DeleteAllFromRow`. Afterwards: 0 payment rows, 0 profile cells, nothing through `fraud_view` or `card_risk`,
  and `merchant_daily` was back to 53,924 by itself 4 to 5 s later. Two tables means two deletes: nothing ties
  them together, so the erasure job must know every table that holds the card.
- What remains and could not be shown here: the bytes stay on disk until a compaction; backups, exports and
  change stream consumers keep their own copies (none exist on this instance).

## Left on the instance, and why

Tables `payments` (53,924 rows) and `card_profile` (200 rows), materialized view `merchant_daily`, authorized
view `fraud_view`, logical view `card_risk`: the design, used by later chapters. With them:

- table `ch13_gc` (2 rows, a few bytes): kept so that `labs/ch13/later.sh` can show when garbage collection
  really removes the cells. Delete it with `cbt deletetable ch13_gc` once that is recorded.
- three IAM bindings for `rowkey-fraud`: user on `fraud_view`, reader on `card_risk`, the custom role
  `rowKeySqlCaller` on the instance. Chapter 23 uses them.
- the sample table `weather-data`, untouched.

## Part 5: paid instances

Chapters 18 to 24 need what the free instance cannot do (Terraform-made instances, replication, scaling, CMEK).
Each paid instance lives for one session and is deleted in the same script, also on failure (a `trap` on EXIT).
Every paid resource, with its times and an estimate from list prices, is in `docs/spend-part5.md`. Bigtable bills
each node for at least one hour, so a session is planned to fit in one hour.

## Chapter 18: planning and deploying an instance

- **Terraform ran in a container** (`scripts/terraform.sh`: hashicorp/terraform 1.16.5, google provider 8.12.0),
  because the provider plugin cannot start on this laptop (antivirus). A short-lived access token goes in through
  the environment; the project id through `TF_VAR_project`, so `main.tf` has none.
- Instance `rowkey-tf`: one cluster in europe-west2-b, SSD, autoscaling 1 to 2 nodes, CPU target 60%, edition
  `ENTERPRISE` set explicitly (the provider has an `edition` argument), labels, app profile `payments-api`
  (single cluster, single-row transactions). **Apply took 18 s; the instance itself 6 s.** Destroy 12 s.
- The API added a label of its own: `goog-terraform-provisioned=true`. The storage target came back as **2560 GiB a
  node** (the default; we did not set one). Both app profiles (default and ours) report priority `PRIORITY_HIGH`:
  the default priority of a standard profile is high, also on the free instance.
- Changing the CPU target 60 -> 70: plan `~ update in-place`, `cpu_target = 60 -> 70`, applied in 2 s, and the API
  reported 70% straight after. Nothing is replaced.
- `terraform destroy` with `deletion_protection = true` (the provider's own guard, default true) is refused before
  any call: `Error: cannot destroy instance without setting deletion_protection=false and running
  terraform apply`. The apply that turned it off also printed `1 added` (the app profile was created again);
  the cause was not looked into.
- gcloud 560.0.0 has no edition flag on `bigtable instances create` (also not in beta or alpha); the Python admin
  client and Terraform have it. `gcloud bigtable instances describe` does print `edition:`. `gcloud bigtable
  clusters create` defaults to **3 nodes** when no count is given.
- **Sizing (sizing.py):** measured 162 bytes a payment as the client counts them, and 7.6 MB on disk for 53,924
  payments (141 bytes each) from `table/bytes_used`, read 2026-12-17 (the chapter 7 lab saw 0.0 MB minutes after
  the load: the metric caught up within hours). Bank assumed: 5 million cards, 3.00 payments a card a day (from the
  lab data), peak 20 times the average: 6,935 writes and 30,083 reads a second at the peak -> 3.78 nodes for the
  work at 70% CPU; 5.38 TB after 7 years -> 1.54 nodes for storage; one cluster of 4 SSD nodes. The per-node
  figures used (14,000 rows a second read or write, 5 TB SSD a node) are written in the script as documented
  figures to re-check: the documentation pages could not be read from this machine on the day.
- Enterprise Plus and the in-memory tier: not shown. No Enterprise Plus instance was created in any Part 5
  session (the chapter 21 instance was Enterprise, to keep within the spend cap), so there is nothing measured to
  describe; the chapter takes them from the documentation.

## Chapter 29: Bigtable for Cassandra users

The recorded run (`labs/ch29/run.out.txt`) used three containers on a Docker network `rowkey-net`: a Cassandra 4.1
node (heap 512 MB, memory limit 1.5 GB), the proxy (limit 256 MB) and a Python 3.11 client (limit 512 MB). All are
removed at the end, with the proxy's three tables on the instance (`cql_payments`, `cql_counts`, `schema_mapping`),
also when a step fails (a trap). The whole lab takes about 2.5 minutes.

- **The proxy image.** `labs/ch29/docker/build_proxy.sh` clones Google's repository at commit d552c21 (proxy
  v0.2.3, the spike's version) and builds it in 1 min 44 s with golang 1.25 (the project's own Dockerfile pins
  1.24.0 and fails: go.mod asks for 1.25). Unlike the spike's build, no CA bundle is baked into the image: it is a
  build secret for `go mod download` and is mounted at run time (`SSL_CERT_FILE`).
- The proxy answered CQL 2 to 14 s after `docker run`; Cassandra 4.1 took 49 to 71 s. On start the proxy creates
  `schema_mapping` (family `cf`, no GC rule, deletion protection off): it needs table-create rights.
- **Cassandra 4.1 ships with materialized views switched off** (`materialized_views_enabled: false`, they are
  experimental): `Materialized views are disabled. Enable in cassandra.yaml to use.` The lab switches them on so
  the comparison is fair. A Cassandra materialized view also blocks `ALTER TABLE ... DROP` on its base table
  (`Cannot drop column x_int on base table cql_payments with materialized views`): the lab drops it straight away.
- cqlsh 4.1.12 against the proxy warns `cqlsh was built against 4.1.12, but this server is 4.0.0.6816`, then works
  (`DESCRIBE KEYSPACES`: fernhollow and the system keyspaces; a SELECT).
- The Python driver sends `CALL InsightsRpc.reportInsight(...)` when it connects; the proxy logs it as an error
  (`unsupported query type`). Harmless, but it is in the proxy's log on every connection.
- **The same application, two servers** (only the host name differs): 22 payments of card 1042 written in
  batches of 10 on both. Range on the clustering column, count and sum: identical (22 payments, 38,363 pence).
  `LIMIT 3` on the table declared `CLUSTERING ORDER BY (paid_at DESC)`: Cassandra returned 16 Dec 21:10, 16 Dec
  05:55, 15 Dec 08:09; the proxy returned the three OLDEST (10 Dec 14:17, 14:18, 16:59). `ORDER BY paid_at DESC
  LIMIT 1` written in the query gives the newest on both: that is the fix to tell readers.
- **Works the same (22 checks):** ALTER TABLE ADD and DROP, UPDATE, add to a set, a batch of two prepared
  INSERTs, INSERT IF NOT EXISTS on an existing row (`[applied]` False on both), count and sum GROUP BY the
  partition key, a filter with ALLOW FILTERING, DELETE of a row, a counter table and increments, columns of type
  int, double, boolean, uuid, blob, list<text>, map<text, bigint>, INSERT USING TIMESTAMP (WRITETIME returns the
  given value on both), ORDER BY DESC with LIMIT 1, writes at ONE, LOCAL_QUORUM, ALL and EACH_QUORUM.
- **Refused by the proxy (14), exact messages:**
  - CREATE KEYSPACE / CREATE INDEX / CREATE MATERIALIZED VIEW / CREATE TYPE: `parsing error: mismatched input
    'KEYSPACE' expecting 'TABLE'` (and 'INDEX', 'MATERIALIZED', 'TYPE'): the parser knows only CREATE TABLE.
  - `DELETE ... USING TIMESTAMP`: `delete USING TIMESTAMP not supported yet`.
  - Column types decimal, date, smallint, tinyint, varint, frozen<list<text>>: `column type 'decimal' is not
    supported` (and so on); time, inet, duration: `unknown data type name: 'time'`. Cassandra accepted all nine.
- **Accepted by the proxy, different result (5):**
  - `INSERT ... USING TTL 5`, read 8 s later: Cassandra 0 rows, proxy 1 row (still there in the Bigtable read
    afterwards, with an ordinary cell timestamp). No error, no expiry.
  - LIMIT on a DESC table: the oldest rows (above).
  - `UPDATE ... IF amount_pence = 320`: both applied the change, but Cassandra returns the `[applied]` row (True)
    and the proxy returns NO row at all, so code that checks the result of a conditional update has nothing to
    check. (The spike printed the same empty result but did not call it out.)
  - A filter on a non-key column without ALLOW FILTERING: Cassandra refuses (`Cannot execute this query as it
    might involve data filtering ...`); the proxy runs it, as a scan.
  - A write at consistency THREE: Cassandra (one node) refuses (`Cannot achieve consistency level THREE`,
    required_replicas 3); the proxy accepts. Every consistency level is accepted and means nothing to the proxy.
- **TRUNCATE**, as in the spike: `ValueError: Invalid shape in axis 0: 0.` in the driver, the connection is then
  defunct (`NoHostAvailable ... Connection ... is defunct`); a new connection shows 0 rows: the truncate itself
  worked.
- **How the proxy stores a CQL table** (new since the spike, which did not look at it): the Bigtable table has a
  **row key schema**, a struct `card_id (string) + paid_at (timestamp)` with ordered-code bytes. The key bytes
  are `1042`, the separator `00 01`, then the timestamp in microseconds (`b'1042\x00\x01\xff\x06bH;J\xb8\xc0'`), so
  rows sort oldest first whatever the CQL table says. Because of the schema, GoogleSQL sees `card_id` and `paid_at`
  as columns: `SELECT card_id, paid_at, TO_INT64(cf1['amount_pence']) ... ORDER BY paid_at DESC LIMIT 3` returned
  the newest three. Regular columns are cells in family `cf1` (bigint as 8-byte big-endian), every row also has an
  empty-qualifier cell in `cf1` (a row marker), each collection column is its own family (`tags`), and a counter
  column becomes its own **aggregate SUM family** (`payments`, empty qualifier, value 2 after two increments).
  `schema_mapping` holds one row per CQL column, key `<table>#<column>`, with ColumnType, KeyType
  (partition_key, clustering, regular), PK_Precedence and IsCollection.
- **A dropped collection column leaves its family behind.** After `ALTER TABLE ... ADD x list<text>` then `DROP x`
  (and the same for a map), the families `x_listtext` and `x_maptextbigin` were still on the Bigtable table, with no
  row in schema_mapping. Scalar columns leave nothing (they are qualifiers in cf1).
- A CQL table is a Bigtable table of the same name in the instance, and DROP TABLE through the proxy deletes it.
  The lab names its tables `cql_...` so that nothing can touch `payments`. Not tested on purpose: what the proxy
  does with a CQL statement naming a Bigtable table it did not create.
- **Sizing figures, read on the raw page** (`cloud-bigtable-for-cassandra-users.md.txt`, fetched with curl in the
  run, 2026-12-17): SSD 5 TB a node, plan on 3.5 TB (5 TB x 0.70); compute: sustained reads plus writes / 10,000 a
  node, more for low latency; nodes = the larger of the two; if in doubt, one node per Cassandra machine; HDD 16 TB
  a node but about 500 rows read a second; several data centres: one cluster each, each taking all writes and the
  reads of at least two data centres. All six phrases were found on the page in the recorded run. Worked
  examples: 6 machines, RF 3, 7.2 TB, 18,000 reads + 9,000 writes a second -> 3 SSD nodes (compute-bound); the
  same with a second data centre -> 4 nodes per cluster; a 36 TB archive with little traffic -> 4 nodes
  (storage-bound).
- Not shown: the proxy's behaviour under load and the Java client (Linux and macOS only). Several proxies sharing
  one instance: see the verification runs below (schema changes reach the other proxy within about 30 s).

## Chapter 30: migrating to Bigtable

Run with a Cassandra 4.1 container (the "old cluster") and the client container; the target is the temporary table
`mig_payments` on the lab instance, deleted at the end (also on failure). `payments` is never touched. The
recorded run took 125 s in all, 63 s of it waiting for Cassandra to start.

- **Data:** 12 cards (1042, 2718, 3141 and nine more), from `rowkey/data.py`. History in Cassandra before the
  migration: 2,903 payments (18 Sep to 9 Dec), loaded in 0.4 s in single-partition batches of 50. The application
  then writes 10 Dec (Cassandra only, 38 payments), 11 to 13 Dec (dual, 125), 14 Dec (dual, 28), 15 Dec (dual,
  reads cut over, 32) and 16 Dec (Bigtable only, 35). End state: Cassandra 3,126 rows, Bigtable 3,161.
- **The translation** (printed in step 3): Cassandra `PRIMARY KEY ((card_id), paid_at) WITH CLUSTERING ORDER BY
  (paid_at DESC)`, columns amount_pence bigint and six text columns -> Bigtable row key
  `card#1042#8203078037803` (the design's reversed milliseconds), family `tx`: `amount` as 8 bytes, the six text
  columns as cells. No deviation from docs/design.md.
- **Every cell gets the payment's own time as its timestamp** (paid_at in microseconds), so the dual write and the
  bulk copy write identical cells for the same payment: the copy can overlap the dual writes, and a card can be
  copied again, with no harm and no duplicates. This is the one design decision that made the rest simple.
- **Dual write:** Cassandra first (still the system of record), then Bigtable; a failed Bigtable write does not
  fail the payment, it is logged for repair. From the laptop: 26 to 42 ms a payment for both writes together
  (Cassandra alone: 2 ms; the Bigtable round trip from the laptop is most of it).
- **Bulk copy:** a full-table read of Cassandra in token order (fetch size 500), written in batches of 500 with
  `bulk_mutate_rows`: 3,066 rows in 7 batches in 1.2 to 1.3 s (about 2,400 rows a second from a laptop container).
- **Validation:** per card: row count, total pence and a SHA-256 over the sorted rows (all 9 fields), on both
  sides; then 25 payments sampled from Cassandra and read back from Bigtable by key, field by field. First run:
  12 of 12 cards identical, 25 of 25 equal, 0.9 s.
- **A failed write, found and repaired:** one Bigtable write of card 2718 on 14 Dec was made to fail
  (`ServiceUnavailable`, simulated). Validation: card 2718 239 rows against 238, 817,711 against 816,076 pence,
  checksum DIFFERENT; the sample of 25 still said 25 of 25 equal (a sample alone would have missed it: the
  per-card counts and checksums caught it). Repair = copy that card again (239 rows, 0.5 s); validation then 12 of
  12 identical.
- **Cut over and roll back:** the switch is a file (`labs/ch30/switch.json`, `writes` and `reads`) the application
  reads on every call. Reads moved to Bigtable while writes stayed dual; the latest 5 of card 1042 were the same
  from both sides; a rollback (reads back to Cassandra) showed the two 15 Dec payments written while cut over:
  nothing lost, because writes were still dual. After `writes: bigtable` (16 Dec) Cassandra fell behind on every
  card (12 of 12 DIFFERENT): from that point a rollback needs a copy back. That is the point of no return the
  chapter should name.
- Reading the latest 5 from Bigtable took 368 to 402 ms in the container, but that includes creating the client
  and its channel; Cassandra in the next container answered in 3 to 5 ms. Not a fair latency comparison; the
  chapter should not quote it as one.
- **Described, not run (phrases checked on the raw pages in the run):** the Dataflow template "Cassandra to
  Bigtable" (`gs://dataflow-templates/VERSION/Cassandra_To_Cloud_Bigtable`, a classic template run with `gcloud
  dataflow jobs run`): for when "short downtime is acceptable" or for periodic copies; "The target Bigtable table
  must exist before running the pipeline"; it needs network access from the workers to the Cassandra nodes; it
  builds the row key from the primary key with `rowKeySeparator` (default `#`), writes to one family
  (`defaultColumnFamily`, default `default`), expands lists, sets and maps into one column per element
  (`mylist[0]`, `mymap[0].key`), converts varint to BigDecimal and UUID to text, does not support tuples, and can
  copy Cassandra write times with `writetimeCassandraColumnSchema` (otherwise the cell timestamp is the copy time,
  or 0 with `setZeroTimestamp`). It does NOT give the reversed-time key of this design: a template copy keeps
  Cassandra's key shape, so a redesign still needs your own copy job. The zero-downtime path on Google's page:
  the ZDM proxy (dual writes, asynchronous reads), the Cassandra data migrator (bulk copy and validation), the
  Bigtable proxy adapter as the target, then cut over.
- Not shown: a real ZDM proxy run, the Dataflow template run (it needs workers that can reach Cassandra), HBase
  and DynamoDB migrations (text only in the chapter).

## Chapter 19: replication and app profiles

Paid instance `rowkey-repl`: clusters `rowkey-repl-lon` (europe-west2-b) and `rowkey-repl-bel` (europe-west1-b),
one node each, created from Python in 11 s. 20 cards (5,413 payments) and their profiles. The recorded run is the
second session of the day; the first stopped on two client mistakes (below) and its numbers agree.

- **The default app profile of a two-cluster instance made through the API is multi-cluster** ("any of all
  clusters"). Every standard profile reports priority `PRIORITY_HIGH` unless told otherwise.
- `create_app_profile` and `delete_app_profile` in the generated client take `ignore_warnings` only inside a
  request dict (`TypeError: ... got an unexpected keyword argument 'ignore_warnings'`); `list_tables` with the FULL
  view is refused: `MethodNotImplemented: 501 Operation is not implemented, or supported, or enabled.` (ask for
  each table with `get_table`). The restore call is on `BigtableTableAdminClient`, not on the Base client.
- **Replication lag, measured by polling:** written in London, read in Belgium at once: the OLD value on the first
  read 19 of 20 times; the new value seen after a median of 1.9 s (p95 2.4 s), and the same the other way (1.8 s,
  p95 2.3 s). Cloud Monitoring's `replication/latency` agreed: p50 1.7 s and 2.1 s, p99 2.9 s.
- **Consistency tokens are slow and conservative:** the whole 5,413-row load: 106.5 s in the recorded run (385 s
  in the first run, on a brand-new table, while the rows were already readable in Belgium after a few seconds).
  One write, then a token: median 118 s, max 139 s (5 tries). In the first run a token took 96 s with nothing else
  happening. A token answers "has every cluster caught up to this point", not "how far behind is it"; use it for a
  read-after-write that must hold, not as a lag meter.
- **Conflicts:** London wrote `blocked` with timestamp T+1 ms first, Belgium wrote `active` with timestamp T after
  it: both clusters ended with `blocked`. The newest TIMESTAMP wins, not the last arrival. With the SAME timestamp
  written in both regions, both clusters ended with Belgium's value (one run; which side wins is not documented as
  a rule: do not print it as one).
- Single-row transactions on the multi-cluster profile `any`: `check_and_mutate_row` and `read_modify_write_row`
  both `FailedPrecondition: Single-row transactions are not allowed by this app profile`. **AddToCell (an aggregate
  family) is allowed on the multi-cluster profile**: aggregates merge, so they need no transaction.
- **Batch isolation, honest result: at this size, almost nothing to see.** The first version ran the scans as
  threads in the same Python process and measured the laptop (serving reads 19 ms -> 279 ms whichever cluster the
  scans used): a lesson in itself, the load generator must not share the process. Fixed with 8 scanner processes and
  a filter that matches nothing (the cluster reads every row, nothing comes back): serving reads in London median
  20.2 ms alone, 22.2 ms with the scans on the same cluster, 20.7 ms with the scans on Belgium through the `batch`
  profile (priority LOW). Cluster CPU stayed at 1 to 2%: 5,413 rows is no load. The chapter should present the
  profiles as the mechanism and say the measurement needs a real data size.
- **Data Boost from Python 2.52.0 is refused:** creating the profile needs a routing policy as well (`InvalidArgument:
  App profiles must specify a routing policy`; single-cluster routing plus `data_boost_isolation_read_only`
  works). Reads: `MethodNotImplemented: Client does not support Data Boost yet. Please update your client.`; a
  write: `Databoost can only be used for reads.` The generated client with feature flags sent by hand
  (`bigtable-features` metadata) was accepted but returned 0 cells for a table loaded about 25 minutes earlier, and
  `check_consistency` in Data Boost mode (`data_boost_read_local_writes`) was still false after 10 minutes in both
  runs: consistent with "data newer than about 35 minutes is not guaranteed". Not shown: a Data Boost read that
  returns rows. Needs an older table and ideally the Java or Go client.
- **Fail over, what was simulated:** a client on `any` wrote and read one row every 50 ms from London; the London
  cluster was then DELETED. Deleting it was refused twice first, with exact errors: `Cannot safely delete cluster
  ... until all user backups have been deleted.`, then `This cluster cannot be deleted, as the following
  application profiles still route their traffic to it: lon-only`. Once deleted: **no failed request at all**
  (228 before, 484 after, all ok), the longest gap between successes 1.13 s (0.49 s in the first run), median
  48 ms before and 73 ms after (now served from Belgium). Not simulated: a zone outage, a network partition, or a
  cluster that is slow but answers; a deleted cluster is a clean, announced loss, so this is the best case.
- `server/multi_cluster_failovers_count` showed 0 for every profile (the delete is not counted as a failover).

## Chapter 22: backup, restore and recovery

On rowkey-lab (`run.out.txt`), and in the chapter 19 session for what needs a second region (`across.out.txt`).

- card_profile (200 rows, 27,319 bytes): a standard backup in 1.3 s, a hot backup in 0.9 s (the free trial
  instance accepts both). Restores to a new table: standard 1.9 s (2.7 s and 17.6 s in earlier runs), **hot 41 to
  43 s, three times out of three**: at this size the hot backup restored SLOWER. Rows and every cell version the
  same as the source each time. `restore_info` (FULL view only) names the backup and the source table.
- **Undelete:** a table with 5 rows, two families and an authorized view, deleted, then `undelete_table` (32 to 37 s):
  rows, cells and families came back; **the authorized view did not**; and **the table came back with deletion
  protection ON** although it had been off. The next delete was refused: `Unable to delete table ... because the
  deletion protection field is set to true.` The lab turns it off before deleting.
- Automated backup policy: switched on (3 days, daily) and off again in about 1 s each, on the trial instance.
  Whether a backup was then taken was not watched.
- **Recovery drill** (on a stand-in for production restored from the backup, so the real card_profile was not
  touched): 20 profiles deleted; restore the backup to a new table 1.6 s, copy the 20 rows back 0.1 s, all 200 rows
  and 1,400 cells back, 2 s from the incident. The time to notice is not in that figure, and at 200 rows the
  restore is trivial: say so.
- Across regions (paid instance): the first attempt to copy a backup was refused: `Unable to copy ... too close to
  source backup expiration.` (source and copy both expired in one day). With the source kept 3 days and the copy
  2 days: London to Belgium 74 s. A backup made on the free trial instance COULD be copied to the paid instance
  (4 s) and restored there (201 rows). The backup of `payments` reported 0 bytes in the recorded run (788,400 in
  the first run, taken minutes later after the load): the size is filled in later.
- **Replication is not a backup, shown:** `drop_row_range` of card 1042 (278 payments) in 0.5 s; after replication
  caught up, 0 rows in London AND in Belgium. Restored from the Belgium copy of the backup (145 s for 5,413 rows),
  the card's 278 rows copied back in 0.2 s; read straight after: 278 in London, 11 in Belgium (replication of the
  repair was still under way). The drill took 146 s.
- **A restore of real size** (`real_size.out.txt`, paid Enterprise Plus instance `rowkey-dr`, one node in London,
  2026-12-18 23:00 to 2026-12-19 01:36 UTC): table `big`, 4,000,000 rows of 1 KB random values (table/bytes_used
  4.29 GB), loaded from the laptop in 28 min (2.4 MB a second). Standard and hot backups each made in **5 s**, both
  reporting **1.30 GB** (size_bytes still 1.30 GB two hours later), yet every restored table held all 4,000,000 rows
  (SQL COUNT(*)) and 4.29 GB. Restores 61 and 92 minutes after the backups: **both restore operations took 5 s**.
  Standard: state READY_OPTIMIZING, an optimize operation, READY **46 s** later; in that first minute client p50
  45.2 ms, p99 125.3 ms, and the server's own ReadRows latency p50 20.2 ms, p99 90 ms; from the second minute
  the same as the source (client p50 about 25 ms, server p50 about 2.4 ms). Hot: READY at once, **no optimize
  operation**, first minute client p50 24.9 ms, server p50 2.0 ms. Over 30 minutes the hot table's server p50 was
  1.8 ms against 2.2 to 2.5 ms for the standard one and the source (one run: do not read much into it). The
  laptop's network (about 20 ms) dominates the client numbers; the server-side metric shows the difference.

## Chapter 31: Fernhollow, end to end

Two full runs on 2026-12-17 (17:57 to 18:20 and 18:22 to 18:54 UTC); `labs/ch31/run.out.txt` is the second, which
added a second Dataflow job (vel ignored) and the late pulls. The paid part (network, bucket, topic, service
account, Dataflow) existed 18 and 26 minutes; see `docs/spend-part7.md`. The teardown runs on every exit and the
run ends with the listing that proves it (`labs/ch31/teardown.sh` does the same by hand).

- **The test card** is 0031 (not one of the 200 cards) and its merchant `m-900` (not one of the 40), so its row in
  `merchant_daily` is its own and the bank's totals are untouched. Added during the run: a profile row
  `card#0031` in card_profile (profile, risk, vel cells) and one payment row `card#0031#...` in payments. Both are
  deleted at the end; `merchant_daily` drops `m-900` again after 4.1 to 5.2 s and counts 53,924 payments as before.
- **One payment followed** (laptop to London, client already open): payment write 49 to 51 ms (123 ms in a trial
  with a cold client); AddToCell on `vel` 21 to 24 ms; the fraud check's three reads: latest payments (Q2) 63 to
  64 ms, profile and score (Q5) 32 to 35 ms, the 10-minute counter (Q4) 19 to 25 ms; from the payment's write to the
  end of the fraud check 134 to 147 ms (all sequential; an application would run the three reads at once).
  `merchant_daily` showed the payment 3.2 s, 8.2 s and 4.4 s after the write (three runs): "a few seconds, under ten"
  holds, as in chapter 12.
- The fraud team (`rowkey-fraud`, impersonated) through `fraud_view` saw risk and vel only; on the table: REFUSED
  `Missing IAM permission: bigtable.tables.readRows.`; SQL on `card_risk` returned `{'card_id': '0031', 'score':
  0.12, 'reason': 'none'}`. The chapter 12 grants were still in force.
- **Change streams work on the free trial instance** (the spike had only tried a paid one). The trial page lists no
  change-stream limit, and `--change-stream-retention-period=1d` was accepted on `card_profile`, a table with an
  aggregate family and an authorized view.
- **Set-up that worked first time** (the spike's lessons applied): subnet 10.91.0.0/24 with private Google access;
  worker identity with dataflow.worker (project), bigtable.admin (the instance only: the job creates
  `__change_stream_md_table`), pubsub.publisher AND pubsub.viewer (the topic), storage.objectAdmin (the bucket); app
  profile with single-cluster routing and transactional writes. The flex template's parameters had to be passed
  with gcloud's `^;^` delimiter form for the second job, because `bigtableChangeStreamIgnoreColumnFamilies=profile,vel`
  contains a comma.
- **Times:** launch to Running 199 s, 154 s and 120 s (three jobs); Running to the first alert another 126 to
  171 s (the lab writes a score every 20 s until one arrives: 4 or 5 writes). So allow about 5 to 6 minutes from
  launch before the alert works. The job's metadata table appears on the instance as `__change_stream_md_table`
  and counts as a table.
- **The alert:** one mutation with risk:score 0.12 -> 0.91, risk:reason and profile:status gave exactly two
  messages (score and reason, one per cell, `modType` SET_CELL), nothing for `profile`. From the cell's timestamp
  (set by Bigtable when the write was applied) to Pub/Sub's publish time: 0.51 and 0.54 s; received on the laptop
  2.25 s after the write call returned (1.57 to 2.03 s in run 1; the subscriber pulls, it does not stream).
- **Do not use `commitTimestamp` for latency:** in run 1 it was 0.35 to 0.40 s LATER than Pub/Sub's publish time,
  and in both runs about 0.8 s later than the cell timestamp of the same write. The lab measures from the cell
  timestamp instead (server-assigned, because the write sets none).
- **OPEN-CHECKS item 9, settled: how an AddToCell increment appears.** It does not appear at all in the template's
  output, and it stops the pipeline:
  - (a) a mutation with only `AddToCell vel +1`: no Pub/Sub message in 45 s. (b) one mutation with a SetCell on
    risk:reason AND an AddToCell: no message, not even for the SetCell. (c) a plain SetCell afterwards: no message
    in 45 s, none in a further pull after two minutes, none in a last 30 s pull. Before the AddToCell the same
    SetCell arrived in about 2 s.
  - The dead-letter folder `gs://<bucket>/dlq/` was EMPTY (0 objects) three minutes later, although the error text
    says the entry was put there.
  - The job's log, 44 error lines in about 6 minutes, all the same: `UnsupportedEntryException: Cloud Bigtable
    change stream entry of type com.google.cloud.bigtable.data.v2.models.AutoValue_AddToCell is not supported. The
    entry was put into a DLQ directory. Please update your Dataflow template with the latest template version`, each
    followed by `Work item ... encountered error during processing, will be retried (possibly on another worker)`.
    The job stayed in JOB_STATE_RUNNING: nothing tells you it has stopped delivering except the silence and the log.
  - **Ignoring the family does not help.** A second job with `bigtableChangeStreamIgnoreColumnFamilies=profile,vel`:
    an AddToCell, then 5 s later a plain SetCell on risk:score: 0 messages in 60 s and 0 in a further 30 s; 16 of the
    same error lines. The template's code (read on its documentation page) checks the entry type before it checks
    the ignore list, which matches what was seen.
  - So: the stream itself carries the increment (the template received an AddToCell entry, so it is the amount
    added, not a SetCell of the new total), but this template cannot pass it on, and one increment blocks every
    change after it on that table. Template used: `gs://dataflow-templates-europe-west2/latest/flex/` on 2026-12-17.
  - Book consequences: chapter 25 should say the Google template does not support aggregate (counter) cells; a
    table with counters needs either the counters in a separate table with no change stream (Fernhollow's `vel`
    in its own table), or a consumer of your own (Beam or the Java client) that handles AddToCell. Chapter 31's
    design keeps `vel` on card_profile, so the chapter must say the alert job and the counter cannot share the table
    with this template, and show the stall as the "what can go wrong".
  - Not shown: what the raw change stream record for an AddToCell contains (the value added, its timestamp):
    the Python client cannot read change streams, and the template gives up before it formats it.
- **Drill 1, deletion protection:** on a fresh table `ch31_drill` (profile, risk, vel; 3 rows; protection ON):
  dropping family `risk`: `FailedPrecondition: Unable to delete the column families: {risk} from the table
  projects/.../tables/ch31_drill because its deletion protection field is set to true.`; deleting the table:
  `FailedPrecondition: Unable to delete table ... because the deletion protection field is set to true.`
- **Drill 2, undelete:** protection turned off, `gcloud bigtable instances tables delete`, gone from the list;
  `gcloud bigtable instances tables undelete` took 28 s and 40 s (two runs); 3 rows, 6 cells, same checksum
  (0adad1e48e8a42a8). **Surprise: the table came back with deletion protection ON** (`True`), although it was off
  when it was deleted. The lab turns it off again to delete the table for good; it can be undeleted for about
  seven days. (Deleted tables did not seem to count towards the 10-table limit on this instance: earlier labs
  deleted many.)
- **Drill 3, restore:** a standard backup of card_profile (27 to 32 KB) created in 5 to 6 s, restored to a new
  table `ch31_restored` in 7 to 8 s; 201 rows, 1,424 cells, identical checksum. **The restored table has NO
  garbage-collection rules** on any family (cbt `<never>`, straight away and two minutes later), and deletion
  protection off; the aggregate type of `vel` is kept. Confirmed with the admin API in
  `labs/ch31/restore_gc.out.txt`; Google's backups page says so: "A new table restored from a backup doesn't
  inherit the garbage collection policies of the source table." The runbook step after a restore: set the GC rules
  (and protection) again, from the schema workflow of Part 4, before the table takes writes.
- Not run on the free instance (one cluster, no replication): a lost cluster and failover (chapter 19's paid
  session), and a hotspot (chapters 5 and 20: the single node reached 100% CPU but the hot tablets list stayed empty). The chapter's bad day has three drills here, not five.

## Chapter 26: Bigtable data for analytics

- **SQL through Data Boost** (`labs/ch26/boost_sql.out.txt`, in the chapter 22 session on Enterprise Plus
  `rowkey-dr`, 2026-12-19 00:19 to 00:30 UTC). The first, in-runner attempt failed on a bug in the script
  (`create_app_profile` takes `ignore_warnings` only in the request); fixed and run by hand before the restores.
  Data Boost consistency token for `big`: true 2,103 s after it was made (35 min from the token, not from the last
  write). Python 2.52.0 `execute_query(app_profile_id='boost')`: `MethodNotImplemented: Client does not support
  Data Boost yet` (eligibility reason `CLIENT_VERSION_OUTDATED`). Generated client with the feature header sent by
  hand: accepted; a whole-table `COUNT(*), SUM(LENGTH(...))` and a plain `COUNT(*)` both stopped after 56 s with
  `ResourceExhausted: Exceeded per-query memory limit.`; a key-range query (1/256 of the table) returned its rows
  in 3.0 s. SPUs on `boost` 45 and 249 (00:21, 00:22) with cluster CPU flat at 0.7%; the same query on profile
  `nodes` 77.1 s cold, then 39.4 s and 38.9 s, CPU up to 29.9%. Metric type: `server/data_boost/spu_usage`
  (labels app_profile, method); for SQL the table label is `<unspecified>`, so a filter on the table finds nothing.

## Chapter 21: performance and load testing

- **The laptop is not a load generator.** A calibration from the laptop against the free instance reached about
  9,900 writes and 25,700 reads a second while the node sat at 10 to 16% CPU: the laptop's upload link was the
  limit, not Bigtable. So the load runs on a small VM next to the instance.
- **The VM design** (`labs/ch21/loadgen.sh`): e2-standard-4 Spot in europe-west2-b, no public address, no SSH, no
  NAT, no firewall rule; a temporary network `rowkey-net` and subnet 10.91.0.0/24 with private Google access; its
  own service account with objectAdmin on a temporary bucket and bigtable.user on the paid instance only (nothing
  on the project). The startup script installs the client from wheels in the bucket (unzipped with Python's
  zipfile: no pip, no internet) and runs `vm_agent.py`, which takes commands from the bucket and writes results
  back. Everything is removed by the teardown.
- **The first paid run was stopped** (18:55 to 19:00): the VM's first reads failed with `PermissionDenied ...
  bigtable.tables.readRows` because the new instance-level grant was not yet in force (chapter 12 measured about
  two minutes). The run now waits until a probe read succeeds: it took 54 s after the VM was ready.
- **Instance `rowkey-perf`** (one node, SSD, europe-west2-b, CMEK), table `load` pre-split in 16, about 2.7
  million rows. Recorded run 19:03 to 19:40 UTC; scaled to 3 nodes at 19:18.
- **One node** (VM: 4 processes x 16 threads, batches of 100): writes 14,642 rows a second (median 407 ms, p95 756
  ms a batch), reads 27,327 rows a second (median 223 ms, p95 339 ms); a mix of single-row reads and writes
  (4 x 32 threads): 689 reads and 692 writes a second, reads median 158 ms, writes median 15 ms. **These three
  were limited by the VM** (3.4 to 3.7 of its 4 cores busy) while the node peaked at 36% CPU. Server-side
  filtered scans, which load the node and not the client (0.1 core on the VM): 1.68 million rows a second, node
  CPU 61%.
- **Scaling 1 -> 3 nodes took 4 s** by the API. The cold start: scans straight after ran at 2.5 to 2.75 million
  rows a second for about 4 minutes, then rose to about 4.0 million after 6 to 7 minutes, as tablets were moved
  to the new nodes. In that time the hottest node sat at 98 to 100% while the cluster average was 66 to 77%.
- **Three nodes, warm:** scans 4.11 million rows a second (2.4 times one node). Reads 21,592 rows a second and
  writes 13,745: **lower than on one node**, because the VM, not the cluster, was the limit (3.2 to 3.7 cores);
  latency per batch rose (read median 286 ms). A bigger or second load generator would be needed to show the
  three nodes' real point reads and writes; the spend cap and the 90-minute session ruled it out.
- Step 7 prints the cluster CPU and node count minute by minute from Cloud Monitoring (written after the run, so
  every minute is in).
- Billing: the session's hour had 3 nodes at its largest, so it bills 3 node-hours (about USD 2.34) although the
  three nodes lived 22 minutes.

## Chapter 23: security

- **Where permissions sit** on rowkey-lab: the instance (rowKeySqlCaller for rowkey-fraud), the authorized view
  fraud_view (bigtable.user), the logical view card_risk (bigtable.reader); the tables and the materialized view
  have none of their own.
- **The two teams side by side** (short-lived tokens of the book's two service accounts, never printed): the app
  team, given bigtable.user on the instance for the lab (waited 130 s), could do everything but create a table
  (`bigtable.tables.create` refused). The fraud team: table reads, table writes and SQL on the table refused
  (`bigtable.tables.readRows`, `bigtable.tables.mutateRows`); reads and writes through fraud_view and SQL on
  card_risk worked. The grant was removed and the instance policy compared before and after.
- **Another agent worked on the same instance** at the same time: one of its bindings was there in one read and
  gone in the next, so the before/after check compares only the book's identities.
- **TLS:** the check runs in a container (python:3.11-slim) because the antivirus on this laptop re-signs TLS
  connections: from the host the certificate would have been the antivirus's. In the container:
  `bigtable.googleapis.com:443`, TLS 1.3, TLS_AES_256_GCM_SHA384, certificate for edgecert.googleapis.com (15
  names, bigtable.googleapis.com among them), issued by Google Trust Services WR2.
- The Admin Activity audit log (always on, free) lists every Part 5 create, delete and cluster update; the lab
  prints the principal as "(a person)".
- **CMEK** (`cmek.out.txt`, run inside the chapter 21 session): key ring `rowkey-ring`, key `rowkey-cmek` in
  europe-west2 (software key, destroy-scheduled duration 1 day, the shortest allowed); the Bigtable service agent
  given cryptoKeyEncrypterDecrypter on the key; the instance created with the key. Bigtable reported the
  cluster's key and the table `load` as `CUSTOMER_MANAGED_ENCRYPTION, key version 1`; rowkey-lab's card_profile
  as `GOOGLE_DEFAULT_ENCRYPTION`.
- **Disabling the key version: reads went on working for about four minutes.** Reads every 15 s succeeded up to
  +243 s; from +258 s they failed with `FailedPrecondition: Failed to read from the table '...tables/load'.
  Request failed due to a problematic CMEK state.` The table's encryption info still said status code 0
  throughout. The version was enabled again before the instance was deleted.
- At the end the key version was scheduled for destruction: `DESTROY_SCHEDULED`, destroy time 2026-12-18 19:41
  UTC. The key ring and key names stay for ever (Cloud KMS never deletes them; they cost nothing).
- A teardown of an earlier, stopped run had already scheduled version 1 for destruction; the key step now
  restores and enables a scheduled version before using it.
- Not shown: VPC Service Controls and Access Transparency need an organisation (this project has none). Data
  Access audit logs: `labs/verify` switched them on and off.

## Chapter 24: what it costs

- **The billing export lags:** at 20:00 UTC the newest export row was from 16:24 UTC, so the recorded bill shows
  only the morning's spike (Server Node in europe-west2, 0.665 hour, USD 0.3958, all of it paid by credit) and the
  KMS key (USD 0.0008). The paid sessions of 17:28 to 19:40 had not arrived. The query reads through the BigQuery
  REST API (the bq CLI does not work on this machine); 0 bytes were billed for the query.
- **Node-hours are prorated in the export** (0.665 hour, not 1), at USD 0.595 an hour, below the 0.78 list price
  used in the ledger: the ledger's one-hour minimum is the cautious reading of the pricing page.
- The model (list prices, London, 730 hours): 4 nodes USD 2,277.60, 772 GB SSD 154.40, a week of daily standard
  backups 22.08, a nightly Data Boost export 202.80: **USD 2,656.87 a month**; a second region adds 2,453.59.
  The levers: autoscaling to 2.7 nodes on average saves 759.20; committed use 455.52 (1 year) or 911.04 (3
  years); infrequent-access storage for payments over 90 days (Preview) 98.18; backups kept 3 days 12.62.

## Chapter 20: monitoring

- **The metrics through the API** (rowkey-lab, last 6 hours): cluster CPU and hottest node (102.8% during the
  lab's own hotspot), storage utilisation 0.04%, bytes used per table, server latencies per method with request
  counts, error counts by code, materialized view delay (66 s), and the `query_type` metrics: rows scanned
  against rows returned per kind of request. The lab's filtered scans show as `QUERY_TYPE_SPARSE_READ`, 1,994,822,433
  rows scanned for 38,435 returned (recorded run): the waste a filter hides.
- **Request stats** (`REQUEST_STATS_FULL`): one card's prefix scan saw 278 rows and returned 278; a whole-table
  scan for status = declined saw 54,218 rows to return 2,121 (98.6 ms on the server); the same filter on one
  card saw 278 for 16 (1.6 ms). The whole table "saw" 54,218 rows although it holds 53,924 payments: deleted
  rows not yet compacted away.
- **Metrics outlive the instance:** the chapter 19 instance, deleted, still answers in Cloud Monitoring:
  replication latency p50 1.5 s and 1.6 s, p99 9.6 s and 6.4 s, max delay up to 172 s (during the bulk load),
  failovers 0 on every profile, 5 SPU-seconds of Data Boost, cluster CPU by app profile (the batch profile's
  scans 13.5% of the Belgian cluster).
- **Client-side metrics** are exported by the Python client 2.52.0 without any set-up (`client/*` metrics):
  operation and attempt latencies per method, retries (13 ReadRows DEADLINE_EXCEEDED), connectivity errors (8).
  Other clients on the same instance appear too (java-bigtable 2.82.0, go-bigtable 1.36.0, which is `cbt`).
- **The 1 GB floor and compression.** The first bulk load wrote 1.5 GB (1,464,843 rows of 1 KB, 625 s at 2.4
  MB a second from the laptop) but used one random 1,000-byte value for every row: **Bigtable stored it in 0.16
  GB** (`table/bytes_used` 163.4 MB), well under the 1 GB the hot tablets tool and Key Visualizer need. The load
  was run again with fresh random bytes per row (627 s, same keys); `table/bytes_used` still showed 0.16 GB 25
  minutes later (the metric lags; chapter 7 saw it catch up within hours). The table split from 3 to 11 to 19
  tablets as it was loaded and used.
- **Hot tablets: none listed, even at 100% CPU.** The lab hammers a thirty-second of the table (4 processes x 8
  threads of server-filtered scans, 300 s): the node reached 100% CPU (Cloud Monitoring, hottest node), but
  `list_hot_tablets` and `gcloud bigtable hot-tablets list` (window 19:30 to 20:26 UTC) returned 0 items, twice
  (the second time after the reload). Possible reasons, not settled: the table under the size floor when
  measured, or the tool not reporting on the free trial instance. To re-check later with the same commands.
- **Key Visualizer** has no API; it is a console page, and it was not opened from this session. `ch20_bulk` is
  left on rowkey-lab (free) so the console can be checked in a day or two; delete it afterwards with
  `python labs/ch20/monitoring.py drop-bulk`.
- **Alert policy:** cluster CPU over 70% for 5 minutes, created, read back (threshold 0.7, 300 s, enabled, no
  notification channel), deleted; none of the lab's left.
- An earlier hot step driven from the laptop (point reads) reached only 3% CPU; scans of a whole quarter of the
  table hung for over 400 s. The range was narrowed and every scan given a 60 s operation timeout.

## Verification runs, 2026-12-17 evening (labs/verify)

Each check has a `run_*.sh` and its recorded `*.out.txt` under `labs/verify/`. Scratch tables were deleted at the end.

- **Row key schema (ch05).** `mutate_row` ACCEPTED all three keys that do not conform (`nokey`, three segments, empty
  first segment). SQL selecting the segments then fails for the whole query: `OutOfRange: Size mismatch: expected 2
  encoded fields for STRUCT{...}.DelimitedBytes{delimiter: #}, got 1` (`nokey`; `got 3` for the three-segment key).
  `SELECT _key` still works; a filter on `card_id` worked with only `nokey` present, failed with the 3-segment key.
- **A card with 10,000 payments (ch10).** Medians of 5 runs: whole card then last 5 335.5 ms (347.6 later), SQL
  `ORDER BY _key DESC LIMIT 5` 157.1 ms (158.1); on card 1042 (278 rows) 37.8 and 58.8 ms. SQL wins on a busy card
  but grows with it (about 59 to 157 ms); it is not flat.
- **Table stats (ch20).** `--view stats` on payments, 7 hours after creation: averageCellsPerColumn and
  logicalDataBytes only (table 49,346,514; family tx 24,864,714); no row count, no columns a row yet. Re-run after
  2026-12-24.
- **Hot tablets (ch20).** ch20_bulk `table/bytes_used` caught up: 1.06 GB at 20:27 UTC, 1.74 GB from 20:37. At
  21:27 (over 1 GB for over an hour), the hotspot again: 28 tablets, 12,526 scans in 300 s, hottest node 106%,
  0 hot tablets listed (Python, and gcloud for the default window and the last 3 hours). The size floor is ruled
  out; the free trial instance (or an undocumented rule) is left. ch20_bulk is still kept for Key Visualizer.
- **Undelete and the authorized view (ch22).** Scratch table with view `risk_only` and a grant on it: undelete
  38.1 s, protection back ON; the view was not listed and `get_authorized_view` said NotFound at once and every
  minute for 15 minutes, so its grant is gone too.
- **Automated backup policy (ch22).** `--enable-automated-backup` set retention 604800s and frequency 86400s on
  `vfy_backup_policy` at 21:18 UTC; see `run_ch22_policy.out.txt` for when (if) a backup appeared.
- **Change stream blocks a table delete (ch31).** `FAILED_PRECONDITION: Unable to delete table ... because the change
  stream is enabled. Update the table to disable the change stream and try again.` (gcloud and cbt); after
  `--clear-change-stream-retention-period` the delete went through.
- **Two proxies (ch29).** Release 0.8.0 source reloads the schema every 30 s (default on). Proxy B refused a table
  and a column made through A at once and after 10 s, accepted both after 35 s (log: synced 21 s and 15 s after
  the change). Two proxies started at the same moment: the second exited with `schema_mapping is still being
  created`.
- **Warm-up writes of the change-streams job (ch31).** See `run_ch31_warmup.out.txt`.

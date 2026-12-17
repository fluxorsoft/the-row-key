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

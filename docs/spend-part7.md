# Spend ledger: Part 7 (chapters 29 to 31)

Account and project as in `.env`; region europe-west2. Approved budget for these labs: under USD 5 of trial credit.
Every paid resource was created and deleted in the same session by `labs/ch31/run.sh` (its teardown runs on every
exit) and the deletion was verified by listing (the end of `labs/ch31/run.out.txt`).

Chapters 29 and 30 cost nothing: the free trial Bigtable instance `rowkey-lab` and local Docker containers only.

## 2026-12-17: chapter 31, the change-streams alert (two runs of the lab)

| Resource | Run 1 (17:58 to 18:16 UTC) | Run 2 (18:22 to 18:48 UTC) | Notes |
|---|---|---|---|
| Dataflow job, flex template `Bigtable_Change_Streams_to_PubSub`, 1 x e2-standard-2, no public IP | 18:00:21 to about 18:14 (14 min) | job 1 18:25:17 to about 18:38 (13 min); job 2 18:38:17 to about 18:47 (9 min) | plus a launcher VM for about 2 to 3 min per job |
| Cloud Storage bucket `<project>-rowkey-ch31` (staging, temp, dead-letter folder) | 18 min | 26 min | a few hundred MB of staging files at most |
| Pub/Sub topic `rowkey-ch31-risk` and subscription | 18 min | 26 min | a few dozen messages of under 1 KB |
| VPC `rowkey-ch31-net`, subnet 10.91.0.0/24 with private Google access | 18 min | 26 min | no charge for the network itself; no NAT, no external IP |
| Service account `rowkey-ch31-df` and its five bindings | 18 min | 26 min | no charge |
| Bigtable: change stream on `card_profile` (1 day), app profile `rowkey-ch31-cs`, table `__change_stream_md_table` | 18 min | 26 min | on the free trial instance; no charge seen for the instance |
| Bigtable backup `ch31-card-profile` (27 KB) | a minute | a minute | free trial instance (3 standard backups per table allowed) |

**Estimate:** about 36 worker-minutes of Dataflow streaming in all, plus three launcher VMs of a few minutes. At
list prices for a 2 vCPU, 8 GB streaming worker with Streaming Engine this is well under USD 0.50; storage, Pub/Sub
and logging add less than USD 0.05. **Estimated total for Part 7: under USD 0.55.** To confirm in the billing export
(Dataflow SKUs for 2026-12-17, labels: job names `rowkey-ch31-alert` and `rowkey-ch31-alert2`).

Verified gone after each run (listing printed by the lab): no active Dataflow job; no network, subnet, bucket, topic
or subscription named `rowkey-ch31...`; service account `rowkey-ch31-df` absent, with no binding left on the project
or the instance; app profiles `default` only; change stream on `card_profile` off; no backups; tables `card_profile`,
`ch13_gc`, `payments`, `weather-data` (plus whatever the chapter 18 to 24 labs had at that moment).

## 2026-12-17: verification of chapter 31 section 31.5, warm-up writes (`labs/verify/run_ch31_warmup.sh`)

Cap approved: USD 1. Same set-up and teardown as the chapter 31 lab (`labs/ch31/alert_infra.sh`).

| Resource | From | To | Notes |
|---|---|---|---|
| Network `rowkey-ch31-net`, subnet, bucket, topic, subscription, service account `rowkey-ch31-df`, app profile, change stream on `card_profile` | 21:55:19 UTC (set-up started) | about 22:21 UTC (network deleted) | no charge for the network; bucket, topic and messages negligible |
| Dataflow job `rowkey-ch31-warmup` (flex template `Bigtable_Change_Streams_to_PubSub`, 1 x e2-standard-2, no public IP) | 21:58:41 (created) | 22:21:38 (cancelled; cancel sent by hand at 22:20:14) | Running from 22:01:37; about 20 worker-minutes plus a launcher VM for about 2 minutes |

**Estimate:** about 20 worker-minutes of one streaming e2-standard-2 worker plus the launcher: well under USD 0.20 at
list prices. To confirm in the billing export (Dataflow SKUs for 2026-12-17, job `rowkey-ch31-warmup`).

Verified gone (end of `labs/verify/run_ch31_warmup.out.txt`): no active Dataflow job (the job is Cancelled); no
network, subnet, bucket, topic or subscription named `rowkey-ch31...`; service account absent with no binding on the
project or the instance; app profiles `default` only; `card_profile` change stream off; `__change_stream_md_table`
deleted.

## Billing export (read 2026-12-18)

The export is in GBP (rate 0.76265 to the dollar). Dataflow charges, all SKUs (vCPU, RAM, Streaming Engine, disk):

- chapter 25 recorded run, 13:00 UTC hour: GBP 0.0098 (about USD 0.013)
- chapter 31, both runs, 18:00 UTC hour: GBP 0.0631 (about USD 0.083)
- chapter 31 warm-up job, 22:00 UTC hour: GBP 0.0527 (about USD 0.069)

All well under the estimates; launcher VMs are billed as Compute Engine. All paid by the trial credit.

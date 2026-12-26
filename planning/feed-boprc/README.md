# Feed row `boprc` (tethys-extraction-envlib), 2026-12-25

BOPRC joins the envlib→tethys feed as one row of one group: flow 1H, flow `last_value` and rain 1H, all at tethys version 2022-05-01 of the bucket
`bop-env`. The row is in `tethys-extraction-envlib/transfers.yml`, the service in its `docker-swarm.yml` (at :48, image 0.9).

| file | what it is |
|---|---|
| `profile.py`, `profile.log`, `.json` | the bucket's datasets and stations against envlib's (read-only, 2026-12-25 09:13 UTC) |
| `make_secrets.py` | writes the Docker secret file from the old extraction, printing no value |
| `rehearsal-2026-12-25.log` | the full rehearsal |

- **`match_ref: true`:** tethys's `ref` here is BOPRC's site number (`FN049141`), not the station's name, and the feed writes the name unless a row says so.
  Ids and coordinates are the same on both sides. Found while preparing this row: ORC's cutover had replaced its numbers with names (repaired
  2026-12-26, `planning/feed-orc/repair_refs.py`). The guard now refuses that on any row.
- **Stations:** 24 of 25 flow and 50 of 52 rain stations continue under their ids, numbers and names. New: Te Teko's flow and Te Kaha's rain. Stopping:
  Paraiti at Upper Rangiuru Rd (rain; derived totals only, Mike's ruling). Already stopped: Tarawera at Awakaponga (flow) and Paraiti (rain).
- **Values change inside the feed's 7-day window only.** Tethys's older flow keeps BOPRC's ratings from before its revisions, and its older rain 0.5 mm a
  tip (envlib-ingest-boprc `assessment/README.md`, "The gate against tethys").
- **Rehearsal: PASS** (09:51 to 10:10 UTC, 115 objects, 3.8 MB). The clean run wrote 25, 25 and 51 stations with no value missing or different and every
  earlier row kept. 11 of 11 planted defects fail. 7 of 9 failure modes damage the bucket with the guard off, none with it on.
- **Timing:** BOPRC's envlib run took 9 min 15 s (:35:14 to :44:29) and the feed about 20 s in the rehearsal, so tethys is current well before the hour.

**Cutover (Mike, 2026-12-26, before 01:33 UTC):** image 0.9, `boprc-env-raw` removed, the secret `tethys_feed_boprc` created, ORC's refs repaired (01:30 UTC),
the stack redeployed. The first runs, BOPRC 01:48:02 to 01:49:00 and ORC 01:50 to 01:51:16 UTC, are in `first-runs-boprc-orc-2026-12-26.log`.
`compare.py` passes for both (`compare-first-run-2026-12-26.log`; ORC's is in `planning/feed-orc/`), and every station and data chunk carries its number.

# ECan on the shared runner, and feeding tethys (2026-12-24)

ECan was envlib's first council. It ran an older engine of its own, had no subhourly datasets and no site assessment, and tethys's ECan
products still came from tethys's own extraction (swarm stack `ecan-env-raw`). This work brings it into line with the other councils
and retires that extraction. Plan approved by Mike, 2026-12-24 (draft 3), after review round `ecan-feed-plan-1` on draft 2. The code was
reviewed in round `ecan-feed-code-1` (Fable), and its findings fixed on 2026-12-25. Both syntheses are in the review harness's `results/`.

## State

| step | state |
|---|---|
| 0. assessment and site map | done; Mike left out 11 flow series (one of them, 70601, is not served now) and 17 stage series, 2026-12-24 (`envlib-ingest-ecan-env/raw/assessment/`, ruling 3) |
| 1. ECan's ingest on the runner, two 15-min datasets | **live** 2026-12-24 19:35 UTC (Mike); first swarm run 20:39 UTC, 4 min, all five datasets |
| 2. the feed's matching by site number, row and service `ecan` | **live** (feed image 0.8, every row) |
| 3. the full rehearsal for `ecan` | PASS 2026-12-24 20:20 UTC: 136, 126, 159, 142 and 90 stations written, as predicted; 10 of 11 failure modes damage the bucket without the guard, none with it (`~/data/tethys-feed-rehearsal/logs/ecan-2026-12-25.log`) |
| 4. cutover | **done** 2026-12-24 at about 21:15 UTC (Mike). First feed run 21:46 to 21:50:58 UTC; `compare.py` PASS (110,295 values), `seam.py` PASS |

What is left is the tracker's verification debt "ECan's first daily runs after the cutover", and asking ECan about 68806.

## What made ECan different

| tethys product (`ecan-env-monitoring`, version 2022-03-31) | active stations | same id in envlib | same site, other id | envlib source |
|---|---|---|---|---|
| flow 1H | 136 | 106 | 30 | `ecan-streamflow` |
| flow `last_value` | 136 | 106 | 30 | `ecan-streamflow-15min` (new) |
| stage 1H | 158 | 127 | 31 | `ecan-gage-height` |
| stage `last_value` | 158 | 127 | 31 | `ecan-gage-height-15min` (new) |
| rain 1H | 79 | 49 | 30 | `ecan-precipitation` |

- **Station ids.** Tethys placed those stations from a fixed table (`ecan_hydro_stns.csv`), envlib from ECan's service, and the id is a hash of the
  coordinates. Every one matches by ECan's site number, and the furthest is about 450 m away. The feed keeps tethys's ids: the Rangitata forecast reads its rain
  at one of them (304610, Mistake Flats).
- **One date per station.** ECan's old extraction wrote one `modified_date` per station (`mod_date=False`); the Hilltop ones wrote one per value. tethysts cannot
  read stations of both layouts in one call, so ECan's row sets `value_dates: false` (review `ecan-feed-code-1`, finding 1: without it, four of the five
  products failed to read after the first write).
- **Another writer.** `ecan-air-raw` writes the same bucket at :20 every fifth hour, for about 2 min.
- **ECan's data arrives in batches:** about two thirds of the sites send once an hour, just after the hour, and the others also at about half past, in by :34. The
  service that uses `last_value` reads tethys on the hour. So: ingest :39 (Mike), feed :46.

## Results

- **The runner against the old engine, over the same readings** (`side_by_side.py`, 30 simulated hourly runs with a weekly one): flow and stage equal at all 52,413
  hours of the weekly window. Each hourly mean equals the mean of its four 15-min values (48,119 hours). Rain: 64 hours are stored only by the runner, all at 315910, and are right.
  Over four more stretches of December, 7 of 13,930 rain hours are stored only by the old engine, at gauges that leave hours out
  (`plan-evidence/rain_old_new_hours.py`). The check passes on this code and fails with a planted one-hour shift.
- **The switch of an existing dataset** (Fable, on a stand-in for S3): the only stored values that change are the old engine's unfinished newest hour. The sites left out keep theirs.
- **A local build against live envlib** (`local_vs_live.py`, 2026-12-24, with every site): rain equal at all 14,520 shared hours; 23 more are live only, at 315910. Flow and stage
  differ at 320 of 22,839 and 83 of 26,452 hours, each by exactly one unit in the last stored digit: ties that the live datasets' lower-precision storage rounds the other way.
- **What the feed would write, against the old extraction's values under the same tethys id** (`seam.py compare --before`, hourly products and rain, 2026-12-25): every station keeps its number and
  place, and only 68806 stands out. It fails with two stations swapped.
- **Tests:** ECan's adapter 26 tests, 26 mutants killed; the feed's matching 14 tests, 21 mutants killed. GDC's and GWRC's feeds rehearse clean on the new code (`~/data/tethys-feed-rehearsal/logs/*-match-ref-2026-12-24.log`).
- **Predictions for the rehearsal,** after the sites left out: once the feed's 7-day window has passed the switch, 126 flow, 142 stage and 90 rain stations written (126 and 142
  for `last_value` from the first run), and eleven new rain stations. The sites left out stop updating in tethys and keep their history.
- **Durations, local:** `create` for all five datasets 68 s, an update 47 s, reading ECan included.

## Files

`side_by_side.py`, `local_vs_live.py`, `seam.py`, `go_live.sh`, `make_secrets.py`; `native_interval.py` and `overlap.py`, the first look at the problem; `plan-evidence/`, the scripts behind the plan's numbers. Outputs
are in `~/data/ecan-feed-2026-12-24/`, and ECan's raw cache in `~/data/ecan-cache/`.

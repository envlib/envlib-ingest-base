# Feed row `wcrc` (tethys-extraction-envlib), 2026-12-17

WCRC joins the envlib→tethys feed as one row of one group, and the feed's code does not change. The row is in
`tethys-extraction-envlib/transfers.yml` and the service in its `docker-swarm.yml` (at :41; every service on image
0.5, since the image bakes `transfers.yml` in). The scripts are ES's (`planning/feed-es/`) with WCRC's row. Mike ruled
on 2026-12-17 that WCRC's tethys data gets no special handling.

| file | what it is |
|---|---|
| `profile.py` | The bucket's datasets, versions, and encodings against envlib's datasets, and the stations of each planned product on each side (read-only). Its filter skips the `last_value` dataset; `last_value_overlap.py` compares it. |
| `profile.log`, `profile.json` | Its output, 2026-12-17 23:36 UTC. |
| `last_value_overlap.py`, `.log` | The `last_value` stations on each side. |
| `make_secrets.py` | Writes the Docker secret file from the old extraction's `env-raw/parameters.yml` and `env_data.py`, printing no secret value. |

Findings (2026-12-17):

- `west-coast-env` holds five datasets, each with one version, 2024-01-30: flow 1H, 24H and `last_value`, and rain 1H
  and 24H. There is no stage. The row feeds flow 1H, `last_value` (from envlib's 15-min flow, `step: PT1H`), and rain
  1H. The two 24H products go stale, as at the other councils.
- Flow and `last_value`: tethys 15 stations, envlib 18, all 15 shared with equal names. Three envlib stations are new
  to tethys: Arnold Rv @ Moana (703), Maruia Rv @ Lower Maruia Br (1994), and Hokitika Rv @ Kaniere Br (549). The
  old extraction never stored them; envlib reads the last two from `Flow (radar)`.
- Rain: tethys 35, envlib 31, all 31 shared with equal names. Three active tethys gauges stop updating, all left out
  by WCRC's site rule (`envlib-ingest-wcrc/assessment/sites-proposed.md`): Butchers Ck @ Butchers Gully (146) and
  Pigeon Creek CWS (1891), whose authority is NIWA, and Young North Branch at the Dam (1908), whose authority is ORC.
- Rain is int16 at 0.1 mm and flow int32 at 0.0001 m³/s, and there is no stage, so no station needs `known_unequal`.
- The bucket's only deployed writer is the old extraction `wcrc-env-raw` (cron :42). The old repo's `env-qa` also
  writes to `west-coast-env` but is not deployed, and must stay off. WCRC's envlib run (`wcrc-env-envlib`, :32) ended
  by :35:56 in each of the five runs from 19:32 to 23:32 UTC.
- None of the five clock sites (`planning/wcrc-clocks/README.md`) is in these tethys products: their stage is not in
  tethys, Arnold's flow is new to it, and tethys's rain gauge "Arnold Rv @ Moana WWTP" is another site. The three
  stations files' refs were checked against `SITE_CLOCKS` on 2026-12-17.
- Accepted by Mike (2026-12-17), with no repair of history: the old extraction read flow at the pinned sites from
  bubbler 1, so tethys's values there older than each run's window keep it; the stations above stop or start; the
  24H products go stale.
- Baseline: `checks/compare.py --transfer wcrc --snapshot` (2026-12-17 23:37 UTC; `checks/baseline-wcrc.json`: 15,
  15, and 35 stations).
- Rehearsal (`rehearse.py --transfer wcrc --compare`, 2026-12-17 23:38 to 23:56 UTC): PASS. The clean run wrote 18, 18,
  and 31 stations, held every envlib value in the window (none missing or different), and kept every seed row. The
  self-test caught 11 of 11 plants. Of the 9 failure modes, 6 damage the bucket with the guard off, and the guard
  stopped each one; the other 3 do no damage either way. Both kills stopped the run before any write, and the 4 wait
  modes behaved. Log: `~/data/tethys-feed-rehearsal/logs/wcrc-2026-12-17.log`.

Cutover (Mike, 2026-12-18 about 00:02 UTC): image 0.5 built and pushed, `wcrc-env-raw` removed, the secret
`tethys_feed_wcrc` created (from `make_secrets.py`), and the stack redeployed with all six services on 0.5. The
first run (00:41 UTC) exited 0 with the guard passing: 18, 18, and 31 stations written (`first-run-2026-12-18.log`,
tethys-utils' diagnostics key removed). `checks/compare.py --transfer wcrc` on live tethys at 01:00 UTC crashed in
tethysts on a chunk download ("Object could not be downloaded", then `TypeError`); the retries 45 s and 90 s later
read every station and PASS, with no envlib value in the window missing or different and no station or row lost
against the baseline (`compare-first-run-2026-12-18.log`). No writer touches `west-coast-env` between :42 and :41, so
the crash was a failed read, not a missing object. The redeploy dropped the feed services' 22:xx and 23:xx tasks
from the swarm's task list; tethys's newest times (22:00, `last_value` 23:00, at 00:04 UTC) show those runs wrote.

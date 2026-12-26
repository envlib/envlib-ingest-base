# Feed row `orc` (tethys-extraction-envlib), 2026-12-22

ORC joins the envlib→tethys feed as one row of one group, and the feed's code does not change. The row is in
`tethys-extraction-envlib/transfers.yml` and the service in its `docker-swarm.yml` (at :50; every service on image
0.6, since the image bakes `transfers.yml` in). The scripts are WCRC's (`planning/feed-wcrc/`) with ORC's row.

| file | what it is |
|---|---|
| `profile.py` | The bucket's datasets, versions, and encodings against envlib's datasets, and the stations of each planned product on each side (read-only). Its filter skips the `last_value` dataset; `last_value_overlap.py` compares it. |
| `profile.log`, `profile.json` | Its output, 2026-12-22 about 01:10 UTC. |
| `last_value_overlap.py`, `.log` | The `last_value` stations on each side. |
| `make_secrets.py` | Writes the Docker secret file from the old extraction's `env-raw/parameters.yml` and `env_data.py`, printing no secret value. |

Findings (2026-12-22):

- `orc-env` holds three datasets, each with one version, 2022-05-01: flow 1H, flow `last_value`, and rain 1H. There
  is no stage and no 24H product. The row feeds all three: `last_value` from envlib's 10-min flow (`step: PT1H`).
- Flow 1H and `last_value`: 35 stations on each side. Rain: 38 on each side. Every station is shared and has the same
  name on both sides. No station stops and none is new to tethys.
- Rain is int16 at 0.1 mm and flow int32 at 0.0001 m³/s, as envlib stores them, and there is no stage, so no station
  needs `known_unequal`.
- Writers to `orc-env`: the old extraction `orc-env-raw` (cron :35) is the only deployed one. The old repo's `env-qc`
  also writes to `orc-env` (weekly) but is not deployed, and must stay off.
- ORC's envlib run (`orc-env-envlib`, cron :35) logged from about :37 and ended by :43:45 in each of its first four
  runs (2026-12-21 21:37 to 12-22 00:37 UTC), so the feed runs at :50.
- Known differences, from ORC's gate (envlib-ingest-orc `assessment/README.md`, "The gate against tethys"): the old
  extraction's unweighted hourly mean at EX666 and EM759, and tethys's pre-revision values at EM145. Inside the window
  they become envlib's; older values stay. The feed README's "Unit corrections in envlib" note names the first.
- Baseline: `checks/compare.py --transfer orc --snapshot` (2026-12-22; `checks/baseline-orc.json`: 35, 35, and 38
  stations).
- Rehearsal (`rehearse.py --transfer orc --compare`, 2026-12-22 01:15 to 01:34 UTC; seed 121 objects, 0.6 MB): PASS.
  The clean run wrote 35, 35, and 38 stations, held every envlib value in the window (none missing or different), and
  kept every seed row. The self-test caught 11 of 11 plants. Of the 9 failure modes, 4 damage the bucket with the
  guard off, and the guard stopped each one; the other 5 do no damage either way. Both kills stopped the run before
  any write, and the 4 wait modes behaved. Log: `~/data/tethys-feed-rehearsal/logs/orc-2026-12-22.log`.

Cutover (Mike, 2026-12-22 before 02:50 UTC): image 0.6 built and pushed, `orc-env-raw` removed, the secret
`tethys_feed_orc` created, and the stack redeployed with all seven services on 0.6. The first run (02:50 UTC, on
uswest9) exited with the guard passing: 35, 35, and 38 stations written (`first-run-2026-12-22.log`, tethys-utils'
diagnostics key removed). `checks/compare.py --transfer orc` on live tethys at 03:08 UTC: PASS. No envlib value in
the window is missing or different, and no station or row is lost against the baseline
(`compare-first-run-2026-12-22.log`).

**The refs (found 2026-12-25, repaired 2026-12-26).** This row first ran without `match_ref`, and the feed then writes the station's name as `ref`. ORC's old
extraction had written the site number (`EM287`), so the cutover replaced it at all 108 entries. The finding above, "every station is shared and has the same
name on both sides", did not compare `ref`. `repair_refs.py` put the numbers back into the three stations files (Mike, 2026-12-26 01:30 UTC), and the row has
`match_ref: true` from image 0.9. After the next run all 108 entries and data chunks carry the number (`compare-after-ref-repair-2026-12-26.log`).

# Feed row `es` (tethys-extraction-envlib), 2026-12-15

ES joins the envlib→tethys feed as one row of one group, and the feed's code does not change. The row is in
`tethys-extraction-envlib/transfers.yml` and the service in its `docker-swarm.yml` (at :43; every service on image
0.4, since the image bakes `transfers.yml` in). The scripts are TDC's and TRC's (`planning/feed-tdc-trc/`) with ES's
row.

| file | what it is |
|---|---|
| `profile.py` | The bucket's datasets, versions, and encodings against envlib's datasets, and the stations of each planned product on each side (read-only). Its filter skips the `last_value` dataset; `last_value_overlap.py` compares it. |
| `profile.log`, `profile.json` | Its output, 2026-12-14 about 23:50 UTC. |
| `last_value_overlap.py`, `.log` | The `last_value` stations on each side. |
| `make_secrets.py` | Writes the Docker secret file from the old extraction's `env-monitoring-raw/parameters.yml` and `env_data.py`, printing no secret value. |

Findings (2026-12-14/15):

- `es-hilltop` holds five datasets, each with one version, 2022-04-01: flow 1H, 24H and `last_value`, and rain 1H and
  24H. There is no stage. The row feeds flow 1H, `last_value` (from envlib's 10-min flow, `step: PT1H`), and rain 1H.
  The two 24H products go stale, as at the other councils.
- Flow and `last_value`: 48 stations on each side, all shared, every name equal. Rain: 41 shared. Two tethys
  stations stop updating: ES's site rule leaves out NIWA's Waipounamu at Waipounamu Road and AgResearch's Wallacetown
  at Price Road. No envlib station is new to tethys.
- Rain is int16 at 0.1 mm and flow int32 at 0.0001 m³/s, and there is no stage, so no station needs `known_unequal`.
- The bucket's only deployed writer is the old extraction `es-env-raw` (cron :31). The other deployed ES stack,
  `es-permits`, writes to `nz-rma-permits`. No deployed service reads `es-hilltop`.
- Baseline: `checks/compare.py --transfer es --snapshot` (2026-12-15 00:01 UTC; `checks/baseline-es.json`: 48, 48,
  and 43 stations).
- Rehearsal (`rehearse.py --transfer es --compare`): PASS. The clean run wrote every station, held every envlib value
  in the window (none missing or different), and kept every seed row. The self-test caught 11 of 11 plants, the
  guard stopped each of the 6 damaging failure modes, both kills stopped the run before any write, and the 4 wait
  modes behaved. Log: `~/data/tethys-feed-rehearsal/logs/es-2026-12-15.log`.

Recheck before the cutover (2026-12-17 18:36 UTC):

- `profile.py` and `last_value_overlap.py` were run again (`profile-2026-12-17.log`/`.json` and
  `last_value_overlap-2026-12-17.log`). Every station line is unchanged: flow 48 on each side, rain 41 shared with the
  same two tethys stations stopping, and `last_value` identical. The one difference is ES's new 10-min rain
  dataset in envlib, which the row does not feed. Each fed tethys dataset still has one version (2022-04-01).
- Image `tethys-extraction-envlib:0.4` (pushed 2026-12-15 00:32 UTC) has the same digest locally and on Docker Hub.
  Its `feed.py` and `transfers.yml` equal the repo's HEAD (`5c98119`), and its `pip freeze` equals 0.3's.
- The swarm: secret `tethys_feed_es` exists, `es-env-raw` still runs (:31, about 5 min), and the feed's four
  services are on 0.3. ES's envlib runs (:34) now end at :40 to :42, and the feed's `es` service (:43) waits for
  them itself.

Cutover (Mike, 2026-12-17 about 19:09 UTC): `es-env-raw` removed, and the stack redeployed on image 0.4 with the `es`
service. The first run (19:43 UTC) exited 0 with the guard passing: 48, 48, and 41 stations written
(`first-run-2026-12-17.log`, tethys-utils' diagnostics key removed). `checks/compare.py --transfer es` on live
tethys at 20:00 UTC: PASS, no envlib value in the window missing or different, and no station or row lost against the
baseline (`compare-first-run-2026-12-17.log`). The other four services ran on 0.4 at 19:39 to 19:47 with exit 0.

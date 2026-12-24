# Feed row `hrc` (tethys-extraction-envlib), 2026-12-24

HRC joins the envlib→tethys feed as one row of one group (version 2022-06-21), and the feed's code does not change. The row is
in `tethys-extraction-envlib/transfers.yml` and the service in its `docker-swarm.yml` (at :52; every service on image 0.7, since
the image bakes `transfers.yml` in). The scripts are ORC's (`planning/feed-orc/`) with HRC's row.

| file | what it is |
|---|---|
| `profile.py`, `.log`, `.json` | The bucket's datasets, versions, and encodings against envlib's, and the stations on each side (read-only). |
| `last_value_overlap.py`, `.log` | The `last_value` stations on each side. |
| `make_secrets.py` | Writes the Docker secret file from the old extraction's files, printing no secret value. |
| `fill_gap.sh` | The one wide run that fills tethys's hole since 2026-12-10; the hourly window is 7 days. |

Findings:

- **Fed:** flow 1H, flow `last_value` (from the 10-min flow), stage 1H, rain 1H. The three 24H products are not fed, as at GDC.
- **Stations:** flow 83 of tethys's 92, `last_value` 81 of 92, stage 123 of 147. Rain: none of tethys's 24, which are other
  agencies' gauges, and 70 new ones. One station is renamed: Manganui o te Ao at Ashworth becomes Manganuioteao at Ashworth.
- **Two flow sites lose `last_value` only:** Whangamomona at Bridge to Somewhere and Ongarue at Jet Boat Ramp Taumarunui log every
  15 min, so they are not in the 10-min dataset. Their flow 1H is fed.
- **`known_unequal`:** Makino at Floodgates' stage, about 96 m, wraps in tethys's int16 and reads 65.536 m lower.
- **Writers to `hrc-env`:** `hrc-env-raw` (:47), which has written nothing since 2026-12-10. The old repo's `env-qa` (weekly) also
  writes it, is not deployed, and must stay off.
- **Wide rehearsal** (480 h; `~/data/tethys-feed-rehearsal/logs/hrc-wide-2026-12-24.log`): PASS. Every envlib value landed, and no
  row or station tethys held was lost or changed.
- **Rehearsal** (`rehearse.py --transfer hrc --compare`, 2026-12-23 23:04 UTC; seed 372 objects, 1.3 MB): PASS. The clean run wrote 83,
  81, 123 and 70 stations, held every envlib value in the window, and kept every seed row; the self-test passed. Of the 10 failure
  modes, 8 damage the bucket with the guard off, and the guard stopped each one. Both kills stopped the run before any write, and
  the 4 wait modes behaved. Log: `~/data/tethys-feed-rehearsal/logs/hrc-2026-12-24.log`.

Cutover, in order: build and push image 0.7; remove `hrc-env-raw`; `fill_gap.sh`; create the secret `tethys_feed_hrc`; redeploy the
stack; `checks/compare.py --transfer hrc` after the first run.

**Done (Mike, 2026-12-23 UTC).** `fill_gap.sh` ran at about 23:45 UTC, then the stack was redeployed with all eight services on
0.7, and `hrc-env-raw` is gone. The first hourly run (23:52 UTC) wrote 83, 81, 123 and 70 stations with the guard passing. `compare.py`
passes over the 7-day window and over the whole stretch from 2026-12-08T23:00 (127,022 envlib values, none missing or different;
`compare-wide-2026-12-23.log`), and no hour since 2026-12-08 is missing at any product. The redeploy cost GDC's feed its 23:45 run.

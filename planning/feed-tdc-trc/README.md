# Feed rows `tdc` and `trc` (tethys-extraction-envlib), 2026-12-14

TDC and TRC each joined the envlib→tethys feed as one row with one group, with no code change. The rows are in
`tethys-extraction-envlib/transfers.yml` and the services in its `docker-swarm.yml`.

| file | what it is |
|---|---|
| `profile.py` | Each bucket's datasets, versions and encodings against envlib's datasets, and the stations of each planned product on each side (read-only). Its filter skips the `last_value` datasets; those were compared by a one-off check whose result is below. |
| `profile.log`, `profile.json` | Its output, 2026-12-13 about 22:00 UTC. |
| `make_secrets.py` | Writes the two Docker secret files from the old extractions' `parameters.yml` and `env_data.py`, printing no secret value. |

Findings (2026-12-13/14):

- Every dataset in `tasman-env` and `trc-env` has one version, 2022-07-01. Each bucket's only deployed writer is its
  old raw extraction (`tasman-env-raw` at :47, `trc-env-raw` at :45).
- No envlib station is new to tethys, and every shared station's name equals envlib's label. The tethys stations that
  stop updating were left out by earlier site rulings; `profile.log` names them. For `last_value`, 3 TDC and
  7 TRC active stations stop, the same sites as hourly flow.
- The highest stage in the gate builds (`~/data/{tdc,trc}-gate-2026-12-11/local`) is 17.1 m at TDC and 7.5 m at TRC,
  so no station needs `known_unequal`.
- No repo in `tethys-repos` or `forecasts-repos` reads either bucket.
- Rehearsals (`rehearse.py --transfer tdc|trc --compare`): both PASS. Logs:
  `~/data/tethys-feed-rehearsal/logs/{tdc,trc}-2026-12-14.log`.

# GWRC: the evidence scripts (2026-12-09)

The scripts behind GWRC's plan, its review rounds (`gwrc-plan-1`, `gwrc-gate-code-1`) and its go-live, and the
outputs the record cites. The record is `planning/hilltop-migration.md`, "GWRC"; the site decisions are in
`envlib-ingest-gwrc/assessment/README.md`. The raw inputs (MeasurementLists, SiteLists, the 60-day cache) stay
outside the repo, in `~/data/hilltop-surveys/gwrc-2026-12-09/`, `~/data/gwrc-gate-2026-12-09/` and
`~/data/hilltop-cache/`. Every script is read-only towards GWRC's server.

| file | what it measured | result |
|---|---|---|
| `gwrc_ml.py`, `gwrc_join.py`, `gwrc_sites.py` | active measurement names per site; active sites by authority and licence; the SiteLists | per-site names at 8 sites; every active GW site has a SiteID and coordinates |
| `gwrc_second_route.py` | the site table again, from the raw SiteList | the same GW counts |
| `gwrc_profile.py`, `gwrc_silences.py` | the clock across the 2026 DST changes; 14 days of every GW rain gauge | fixed NZST; all 80 gauges log tips as events; zero readings stopped on 2026-11-25/26 while tips went on |
| `verify_f1.py` | the event sum at two gauges, `max_gap` 2-4 h (review `gwrc-plan-1`, finding 1) | Kopuaranga 1.8 of 2.6 mm at any gap |
| `site_table.py` | every active site with config's decision, as a table and a geojson for QGIS | flow 49, stage 76, rain 77 kept |
| `fetch_scan.py` | one update-window fetch of every usable site | two dead flow sites fail every fetch (459, 1503: `config.NO_FLOW`); a burst of server failures |
| `max_gap_table.py`, `max_gap_table.json` | the event sum over 60 days at `max_gap` 2-12 h | 2 h leaves 55 of 12,043 wet hours absent, 3 h 53; 3 h stores 250 more dry hours (Mike chose 3 h) |
| `tethys_mean_check.py` | tethys's hourly mean rule recomputed at the four stations the gate flagged | int16 overflow at 6954; tethys's unweighted mean at 15-min loggers (the four `--known` stations) |
| `freshness.py`, `freshness-late.json` | how far behind each active station's newest reading is | below |
| `mutants_0121.py`, `mutants_0122.py` | toolkit 0.12.1 and 0.12.2 mutants (run with `planning/mdc/mut.py`) | all killed |

## Freshness (measured 2026-12-09 04:14 UTC, 16:14 NZST)

`freshness.py` compares each usable station's MeasurementList `To` (its newest stamp) with the wall clock, for every
station active in the last 30 days.

| series | active stations | median behind | within 30 min | over 60 min |
|---|---|---|---|---|
| flow | 49 | 13 min | 35 | 12 |
| stage | 76 | 14 min | 41 | 33 |
| rain | 77 | 14 min | 76 | 1 |

- Most stations hold their readings to the top of the hour within about 14 minutes, so the cron at :30 publishes the
  hour just ended.
- 40 of the 45 stations more than an hour behind are GWRC's Wairarapa sites (`GW-Eastern`). Their newest stamps
  cluster at a few batch times (18 at 12:00 NZST, 8 at 14:20), so they seem to report in batches every few hours.
  Several are the 15-min loggers. One snapshot cannot show the cadence. `freshness-late.json` lists them.
- **Decision (Mike, 2026-12-09):** `UPDATE_HOURS` stays at 6. A batch station's oldest hour can fall outside the next
  update's window; the daily 7-day sweep then publishes it, up to a day late. These stations are unlikely to be used
  in a real-time application, and the window can be widened later if one is.

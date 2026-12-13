# TDC and TRC: the survey's evidence scripts (2026-12-11)

Tasman District Council (TDC) and Taranaki Regional Council (TRC) are onboarded together, without a plan: both are
config-only councils on toolkit 0.12.2 (Mike, 2026-12-11). Each council's survey and site decisions are in its
repo's `assessment/README.md` (`envlib-ingest-tdc`, `envlib-ingest-trc`). The survey's raw inputs are in
`~/data/hilltop-surveys/tasman-2026-12-11/` and `~/data/hilltop-surveys/trc-2026-12-11/`.

| script | what it does | result |
|---|---|---|
| `council_profile.py` | each series' sites by authority, licence, and activity (read from the live SiteLists and the survey's MeasurementLists; writes `profile.json` beside the survey) | TDC active: flow 45, stage 56, rain 72; TRC: 57, 65, 40. No `DataLicense` or `SiteType` at any active site |
| `siteinfo.py` | SiteInfo of the active sites with no recording authority (writes `unattributed-siteinfo.json` beside the survey, never into a repo: the comments can name private people) | TDC: Nelson City Council's sites, FENZ's stations, TDC's own; TRC: TRC's own river and met sites, FENZ's gauges, a consent holder's bore |
| `site_table.py` | every active site with config's decision and its reason, as a table and a geojson for QGIS (GWRC's `planning/gwrc/site_table.py`, made to read any council's config) | `assessment/sites-proposed.{md,geojson}` in each council's repo |
| `rain_overlap.py` | for each of a council's active rain gauges: config's decision and the nearest envlib FENZ, ESNZ, or MetService station (writes `rain-overlap.json` beside the survey). A step for every new council (OPEN_WORK, "Survey each remaining Hilltop council before its plan") | every left-out gauge without an authority is a FENZ station already in envlib (same name; 0-0.06 km apart, except Dovedale 1.8 km, Eltham 2.7 km and Waimarino Forest 20 km, where the two sources' coordinates differ). NIWA's, WCRC's and NEWRS's gauges are not in envlib |
| `max_gap_table.py` | TDC's rain at `max_gap` 2-12 h over the 60-day cache (GWRC's `planning/gwrc/max_gap_table.py`, the output path an argument; writes `~/data/tdc-gate-2026-12-11/max_gap_table.json`) | 2 h leaves 36 wet hours (66.5 mm) absent, 3 h 22 (41.5 mm), 4 h 10; Lee Dam Weather Station holds 15 of the 36. Mike chose 3 h |
| `gate_build.sh` | the local build behind a gate: `check`, `create`, each dataset's history backfill and one `update`, all `--local` (logs in `~/data/<council>-gate-2026-12-11/logs/`) | both builds clean; `kept_existing_differs` 0 in every backfill; `update` 28 s (TDC) and 43 s (TRC) |
| `arrival.py` | snapshots of every usable station's newest stamp, taken every 5 min after the top of an hour, and the share of active series holding readings past it at each minute (`arrival.jsonl` in each gate folder; 2026-12-11 19:02-19:32 UTC) | TDC flat by :27 (flow 98 %, stage 90 %, rain 96 %); TRC flat by :22 after a second batch (92 %, 93 %, 97 %). Cron :30 for TDC and :29 for TRC (Mike) |
| `stage_review_scope.py` | the scope of code review `tdc-trc-gate-code-1`; the extractions' keys and private addresses are redacted, and the scope is swept by `planning/feed-gwrc-mdc/sweep.py --plant` and `value_sweep.py` | 563 files; no real key-shaped value found |
| `delete_orphan.py` | the one-off deletion of the `tdc-streamflow` remote that TDC's first `create` pushed under a mismatched `db_key` and could not register (run by Claude at Mike's request, 2026-12-14; refuses unless the catalogue lists no TDC dataset and the address is exactly that one) | deleted; the public URL gives 404 |
| `tethys_cat.py` | the datasets in tethys's buckets and their newest dates | `tasman-env` and `trc-env` each hold GDC's seven products, current to 2026-12-11 01:00 UTC |

The first run of `council_profile.py` compared the MeasurementLists' stamps (the server's NZST) with the survey's
UTC time, and so read every active site as reporting from the future. It now compares in the server's time.
`siteinfo.py` quotes each site name by hand: Hilltop does not read a `+` in a query string as a space.

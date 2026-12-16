# ES and WCRC: the survey's evidence scripts (2026-12-15)

Environment Southland (ES) and West Coast Regional Council (WCRC) are the next two Hilltop councils after TDC and
TRC. The surveys ran on 2026-12-14 19:21 UTC. Their raw inputs are in `~/data/hilltop-surveys/es-2026-12-15/` and
`~/data/hilltop-surveys/wcrc-2026-12-15/`. Each council's survey and site decisions will go in its repo's
`assessment/README.md` once the repos exist.

The scripts follow TDC/TRC's (`planning/tdc-trc/`). Three are copies made general. ES serves stage as `Water Level`,
and WCRC serves flow and stage under sensor names (`Flow (bubbler 1)`, `Stage (radar)`), so the measurement names
are now arguments.

| script | what it does | result |
|---|---|---|
| `council_profile.py` | each named measurement's sites by authority, licence, and activity; stores its active cutoffs in `profile.json` | ES active: `Flow` 48, `Water Level` 54, `Rainfall` 44. WCRC active: `Flow (bubbler 1)` 15, `Stage (bubbler 1)` 16, `Stage (radar)` 20, `Rainfall (raw)` 55 (SiteList rows with coordinates) |
| `siteinfo.py` | SiteInfo of the active sites with no recording authority (`unattributed-siteinfo.json` beside the survey, never in a repo) | ES: mostly ES's own (LAWA ids `ES-…`), plus Milford Sound. WCRC: WCRC's own, a site whose data belongs to a hydro company, and ESNZ's Westport |
| `names_per_site.py` | which flow, stage, and rain names each active site serves | ES: one name each. WCRC: flow and stage spread over sensor names (below) |
| `dst_check.py` | raw readings 00:00-05:00 on both 2026 daylight-saving days at every active site of the named measurements (`dst-check.txt` beside WCRC's survey) | WCRC: most sites lose 02:00-03:00 on 2026-09-27, and none repeats an hour on 2026-04-05 |
| `provisional_table.py` | a stand-in `sites-proposed.md` (decision `undecided`) for every active rain gauge, so `rain_overlap.py` runs before the council's config exists | `rain-provisional.md` beside each survey |
| `rain_overlap.py` | each active rain gauge's nearest envlib FENZ, ESNZ, or MetService station; searches every profiled measurement for the rain decisions | ES: none within 2 km. WCRC: Westport EWS is ESNZ's Westport (0.01 km), and Reefton @ Township is 0.14 km from ESNZ's Reefton |
| `site_table.py` | unchanged copy of TDC/TRC's: every active site with config's decision | ES: flow 48, stage 52, and rain 42 kept (`envlib-ingest-es/assessment/sites-proposed.md`) |
| `rain_10min_check.py` | ES's event-logged rain summed at 10 min and at 1 h by the toolkit over the 60-day cache, compared hour by hour | 0 of 58,994 complete hours differ (10,939.5 mm both ways); shifting the 10-min stamps by one interval makes 3,459 differ |
| `raw_mean_check.py` | ES's hourly flow and stage (the gate's dump) against an independent trapezoid mean of the raw readings; `--shift-label` is its own failing test | all judged hours but one agree (8,013 of 8,014 flow, 8,514 of 8,515 stage); the one is the toolkit's documented gap rule; the shifted run fails 8,006 flow hours |
| `gate_diagnose.py` | the gate's unequal recent flow hours by UTC hour, date, and station | spread over the hours of the day, clustered in the 9-11 December flood; median relative difference 0.05 % |
| `tethys_mean_check.py` | tethys's own hourly mean (`discrete_resample`, restated) against tethys's stored flow at the flagged stations | reproduces tethys better than envlib does, but not at every hour |
| `rain_other_check.py` | tethys's own rain rule (minute rounding, first reading per minute, right-closed sum) on today's raw readings, at the gate's "other" rain hours | reproduces tethys's 0 mm at none of the 63 hours |
| `es_datum.py` | each active ES stage site's median level against its SiteInfo `Altitude` and `Datum` (`es_datum.md` in `~/data/es-gate-2026-12-15/`) | the 13 sites above 55 m read elevations, each within 13 m of its altitude; most upland sites read a local datum near 0 m |

## What the surveys found

**ES.** One measurement name per kind, and a fixed NZST clock (continuous 5-min readings across both 2026 changes).
`River Level` repeats `Water Level` at 44 of its 54 active sites (identical stamps and values at the three sites
compared). The other ten include Jacobs River Estuary at Jetty and Milford Sound. Most active sites carry `CC BY 4.0`,
and tethys's ES datasets say CC BY 4.0. Waikaka Stream at Gore has a `Water Level` stamp in 2050.

**WCRC.** No active site serves plain `Flow` or `Rainfall`, and only six serve plain `Stage`. Each site serves flow and
stage under its sensor's name, and a few serve two sensors:

| kind | active sites | names |
|---|---|---|
| flow | 26 | `Flow (bubbler 1)` 17 (4 with a second sensor), `Flow (radar)` 3, NIWA-named 5, other 1 |
| stage | 62 | `Stage (radar)` 33, `Stage (bubbler 1)` 18, plain `Stage` 6, NIWA-named 7 |
| rain | 63 | `Rainfall (raw)` 63 |

A series names one measurement, so the radar stage sites need the item "Per-site measurement names". Of
`Stage (radar)`'s 38 SiteList rows, 17 carry no coordinates. The clock is fixed NZST: on the survey morning
the newest stamps were 07:00 at 07:21 NZST, both at the sites with the September hole and at the continuous ones.
The September hole is an hour of lost readings. Only a few sites carry a `DataLicense` (`CC BY 4.0`), and tethys's
WCRC datasets say CC BY 4.0.

## Rulings (Mike, 2026-12-15)

- ES goes first, config-only. WCRC waits for the toolkit item "Per-site measurement names", which needs a plan, so it
  goes live once, whole. (Released in toolkit 0.13.0 on 2026-12-15, with `rain_overlap.py` as `hilltop_council
  overlap`; the record is `../wcrc-toolkit/README.md`.)
- `rain_overlap.py` moves into the toolkit with that plan. This is its second use, and the survey item says a second
  use moves it.
- WCRC's joint authorities (`NIWA/WCRC`, `WCRC/NIWA`) are used unless something clearly says otherwise.
- Reefton @ Township is probably a different gauge from ESNZ's Reefton, and its values are compared before WCRC's
  site table is approved.

## Exclusions at WCRC

Three exclusions follow from SiteInfo, the SiteLists, and earlier rulings. Kaniere Rv @ Lake Outlet (`Stage`) is a
hydro company's data. Buller Rv @ SH67 Br is tidal. The gauges of `Bathurst` and `BT Mining` are consent holders'
data.

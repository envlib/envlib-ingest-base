# Toolkit 0.13.0: per-site measurement names, the rain overlap command and subhourly event rain (2026-12-15)

The evidence behind the plan for the OPEN_WORK item "Per-site measurement names" and its companions, released in toolkit
0.13.0 on 2026-12-15 (the items closed 2026-12-16; their entries are in `OPEN_WORK_DONE.md`).
The plan was reviewed in round `wcrc-names-plan-1`; its reports and synthesis are in
`~/git/ai-review-harness/results/wcrc-names-plan-1/`, and `review-brief.md` is the brief both arms received. The `.log` files are git-ignored by pattern and are
added with `git add -f`.

| script | what it does | result |
|---|---|---|
| `names_detail.py` | per active WCRC site and kind, every candidate name it serves, with units, interpolation, dates and SiteList presence (survey MeasurementLists) | flow under 8 names, stage under 14; stage units `mm`; flow `m3/sec` except `Flow (encoder)` and Manawa's (`m3/s`) |
| `pins_check.py` | the preference order applied to every kept active WCRC site, with the exclusions; names the sites needing a pin | 18 flow and 34 stage sites; pins at Karamea Rv @ Gorge WCRC (flow and stage, encoder) and Arnold Rv @ Moana (stage, radar). Before the review's exclusion of Waiho Rv @ SHB |
| `sensor_agree.py` | the last 3 days of each live sensor at four multi-sensor sites, compared at shared stamps (GetData) | stage medians within 3-15 mm; Buller Rv @ Woolfs flow bubbler 1 − bubbler 2 +35 m³/s median; Inangahua's bubbler 1 2.2 m from the others (it reads 0.0 at 7 stamps) |
| `sitelist_radar_yes.xml`, `siteinfo_hoki_sh6.xml` | `Stage (radar)` SiteList with `Location=Yes`; SiteInfo of Hokitika Rv @ SH6 Br | 17 of 38 radar rows have no location in any form |
| `es_rain_shape.py` | ES's event rain in the 60-day cache: tip sizes, readings on the 5-min grid, readings worth > 4 tips after a silence > 10 min, codes | tips 0.5 mm; the only such readings are Mataura River at Burnside's daily totals (code 200) |
| `es_burnside.py` | what the hourly event sum stores at Burnside | nothing (its daily readings follow 24-h silences) |
| `es_heartbeat.py` | ES's silences between readings, and the 10-min event sum at `max_gap` 3 h, 10 min and 6 min | silences ≤ 5 min 712,961, 5-10 min 8,589; 10 min stores 354,308 intervals and 10,938.5 mm |
| `v_f1.py` | the review's finding 2 reproduced: a council total after a 60-min silence, on and off the 10-min grid | stored whole at 10:00:01 and with heartbeat zeros kept, at `max_gap` 10 min and 3 h |

## Step 6: checks on real data before the release (2026-12-15)

| script | what it does | result |
|---|---|---|
| `event_rule_live.py` | every cached rain record of the four event-logging councils summed hourly at the series' `max_gap` by 0.12.2's engine and by 0.13.0's; each hour the new outage clause makes missing, with the reading that ends the silence | ES 0 and MDC 0 of 59,075 and 37,598 hours; GWRC 2 of 109,627 (two gauges after the 2026-11-25 outage); TDC 4 of 75,132 (four gauges after a 3-6 h outage on 2026-11-06). Each ends with a single tip (0.2 or 0.5 mm, code 200), not a council total: the stored hours held 1.6 to 11.5 mm |
| `stations_same.py` | every live council's station lists from the adapter, under 0.12.2 (`stations_0122.json`) and 0.13.0 (`stations_0130.json`) | identical in all six councils (GDC, MDC, GWRC, TDC, TRC, ES) |
| `es_10min_runner_check.py` | ES's rain at 10 min through the runner on a copy of ES's repo (`subhourly_max_gap='10min'`): `assess`, `stations`, `create --local`, `backfill --local` (`es_10min_create.log`, `es_10min_backfill.log`); the stored values against `resample` run directly on the raw cache | 41 gauges in the table (flow and stage tables unchanged); 313,382 intervals and 9,387.0 mm up to the backfill's end in both, 0 intervals differing; backfill `kept_existing_differs` 0 |

At ES the clause removes no interval at 10 min either: gauge 7835's 0.5 mm tip after a 15-min silence (2026-12-10),
first counted here as a removal, already loses its interval to coverage (8,587 intervals with the old engine and the
new; corrected after review `wcrc-names-code-1`, finding 11). At WCRC (`max_gap` 6 h) the clause removes 6 hourly
intervals holding 16.0 mm, each closed by a single tip after a 6-50 h silence (that review's arms). The removed hours
are not taken out of datasets already stored: an update never removes a stored value.

The code review (round `wcrc-names-code-1`, `~/git/ai-review-harness/results/wcrc-names-code-1/`) changed the
empty-SiteList refusal into a config problem, judged a name's activity among the site's own records, put `assess` in
the runbook, and added tests for the paths its mutants showed untested. A third departure from the plan, kept by
ruling: a recorded name missing from a site's MeasurementList is refused for the run (with an alarm and the runbook),
not kept. The version notes live in the README's "(0.13.0)" markers; the toolkit has no CHANGELOG file.

**Ruling (Mike, 2026-12-15):** the outage clause stays as built, in every event dataset. Its cost is the first hour
after an outage when a genuine tip ends the silence (that hour is partly unobserved); the alternatives were the clause
at subhourly intervals only, or a one-tip allowance.

WCRC's own lists (2023-11-15, `tethys-extraction-west-coast-env/Green_*.xlsx`) mark each site's sensors Primary or
Secondary and list the "External Sites in Hilltop Server (DO NOT USE)"; Mike's rulings on them are in the plan and the
synthesis, and will be recorded in `planning/hilltop-migration.md`.

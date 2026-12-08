# Evidence for the tracker item "Tipping-bucket rain and other Hilltop gaps found at MDC"

The plan is round `mdc-gaps-plan-1` (Fable 5.2 and Sonnet 5.5, 2026-12-08). The arms' reports and the synthesis
are in `~/git/ai-review-harness/results/mdc-gaps-plan-1/`. The scripts read the raw cache (`~/data/hilltop-cache`)
and the 2026-12-08 gate (`~/data/mdc-gate-2026-12-08/`); they write nothing except where noted.

| script | what it shows | result (2026-12-08) |
|---|---|---|
| `rain_profile.py` | MDC's 26 rain gauges: tips, heartbeats, tip sizes, silences | 9,036 tips, 59,674 zero heartbeats |
| `second_route.py` | the same numbers and the event sum, by pandas | 18 hourly, 7 quarter-hourly and 1 half-hourly heartbeat; 2,393 wet hours, 4,428.0 mm |
| `event_sum_proto.py` | the prototype event sum against tethys's MDC hourly rain | equal at 36,589 of 36,968 shared hours (2 h) |
| `alarm_replay.py` | the runner's mean fit rule against "each interval holds a reading", window by window | agree on 165,294 of 165,312 windows |
| `step1_real.py` | the toolkit's event sum through `runner.dataset_values` over MDC's cache, against the prototype | 0 hours differ; 0 values without a quality code |
| `step3_real.py` | the new assessment on MDC's and GDC's caches | MDC: Doctors Creek fits (factor 0.001), 26 of 26 gauges log events; GDC: 0 of 57 |
| `make_council_fixtures.py` | writes `envlib_ingest_base/tests/data/councils/` from the councils' configs and the gate build | the fixtures the helper tests compare with |
| `mdc_config_migrated.py` | MDC's config on the 0.12.0 helpers (a scratch check; the repo moves after the release) | its `assess` and `stations` reproduce MDC's tables plus Doctors Creek; `HISTORY_START` 2026-10-09T00:00 |
| `mut.py` with `mutants_step1.py`, `mutants_step234.py`, `mutants_step5.py` | each defect applied to a copy of the package, the tests run against it | every mutant killed (three survivors in step 3 and two in step 5 were killed after new tests); patterns refreshed after the review fixes |
| `mutants_review.py` | the code-review fixes undone one at a time, and the review arms' surviving mutants | 32 of 32 killed (three survivors killed after new tests) |

Run a mutant list with `python3 mut.py mutants_step1.py test_events.py` (test files by name). After the code-review
fixes every list was run against `test_events.py test_check.py test_hilltop_council.py test_hilltop.py
test_hilltop_survey.py test_intervals.py test_hilltop_assess.py test_runner.py`: no stale pattern and no survivor.

The code review (round `mdc-gaps-code-1`, Fable and Sonnet, synthesis in the harness results) led to fixes whose
real-data checks were re-run on 2026-12-08: `step1_real.py` unchanged; the migrated MDC config's `assess` and
`stations` give MDC's tables plus Doctors Creek, every station starting 2026-10-09T00:00; GDC's 10-min tables are
unchanged per measurement under the new day rule (flow 29, stage 33).

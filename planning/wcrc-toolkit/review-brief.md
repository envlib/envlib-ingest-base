# Plan review — per-site measurement names, a rain overlap command and subhourly event rain (envlib-ingest-base 0.13.0)

## Framing

I am the author of the plan below and I am reviewing my own plan. I want an independent technical critique before
writing any code. Be direct; if the reasoning is wrong, say so and show why.

The work extends a shared ingest toolkit (`envlib-ingest-base`, Python) that moves regional councils' hydrometric
telemetry (river flow, river stage, rain) from their public Hilltop web servers into the envlib catalogue. Six councils
already run on it (GDC, MDC, GWRC, TDC, TRC, ES); their repos are in scope. The next council, West Coast Regional
Council (WCRC), serves flow and stage under sensor names (`Flow (bubbler 1)`, `Stage (radar)`, ...), sometimes several
per site, and the toolkit takes one measurement name per series. The plan also moves a one-off overlap script into the
toolkit, and allows event-logged (tipping-bucket) rain to feed a 10-minute dataset. Ordinary data engineering; nothing
targets a third party.

The plan is `PLAN.md` at the top of the scope. Read it first. Its "Core" and "Evidence before the plan" sections carry
the claims; "Rulings" lists decisions the data owner has already made.

## What is in the scope

- `PLAN.md` — the plan under review.
- `envlib-ingest-base/` — the toolkit (git-tracked files). The parts that matter most:
  `envlib_ingest_base/hilltop.py` (`HilltopSource.site_rows`, `.measurement`, `cache_record`, `read_record`,
  `site_dir`, `HilltopAdapter`, `site_rule`, `site_factors`, `site_excluded`), `hilltop_council.py` (`datasets`,
  `cache_jobs`, `assessment_groups`, `assess`, `tables`, `verify`, `history_start`, `stations_text`),
  `hilltop_assess.py`, `runner.py` (`_event_gap`, `_values`, `fit_alarm`, `update`, `check`, `main`), `resample.py`
  (the event engine), `intervals.py`, `quality.py`. Tests in `envlib_ingest_base/tests/`. README sections "The runner",
  "Hilltop sources" and the event-logging section; `OPEN_WORK.md` (items "Per-site measurement names", "Subhourly sums
  of event-logged rain", "A `--local` run needs a member toml", "Survey each remaining Hilltop council before its
  plan"); `planning/hilltop-migration.md` ("ES and WCRC"); `planning/es-wcrc/` (the survey scripts, including
  `rain_overlap.py`, the script to be moved, and `rain_10min_check.py`).
- `envlib-ingest-es/`, `-gdc/`, `-mdc/`, `-gwrc/`, `-tdc/`, `-trc/` — the live council repos (`config.py`,
  `stations.py`, `assessment/`). `envlib-ingest-wcrc/` — WCRC's repo so far (its survey in `assessment/`).
- `tethys-extraction-west-coast-env/` — the legacy system's WCRC extraction (`env-raw/env_data.py` and a redacted
  `env-raw/parameters.redacted.yml`): which names it reads.
- `evidence/`, all taken 2026-12-15:
  - `wcrc-survey/` — WCRC's server survey (`survey.md`, `survey.json`, `measurement-lists.json`: every surveyed site's
    MeasurementList; `profile.json`: each named measurement's SiteList rows with coordinates, authority, licence and
    last reading; `dst-check.txt`; `unattributed-siteinfo.json`);
  - `wcrc-own-lists/` — CSV exports of two WCRC spreadsheets dated 2023-11-15 found in the legacy extraction's repo:
    per-site sensors marked Primary/Secondary, and "External Sites in Hilltop Server (DO NOT USE)";
  - `scripts/` — the plan's evidence scripts and their outputs (`names_detail`, `sensor_agree`, `pins_check`,
    `es_rain_shape`, `es_burnside`, `es_heartbeat`; `.log` beside each), plus one WCRC SiteList with `Location=Yes`
    and one SiteInfo answer (`.xml`);
  - `hilltop-cache/odp.es.govt.nz_data.hts/rainfall/` — ES's raw rain cache (60 days, toolkit cache format), which
    ES's `config.py` reads through `CACHE_DIR` (`~/data/hilltop-cache` on the author's machine);
  - `mdc-gaps-plan-1-synthesis.md` — an earlier review's synthesis; its finding 2 is why the toolkit refuses event
    rain at subhourly intervals today.

## How I would like you to work

- **Check the claims, do not take them.** Several of my measurements are load-bearing; re-derive anything a
  conclusion of yours depends on from the evidence files.
- **Execution means running the code under review.** Build the toolkit's environment and run its suite
  (`cd /scratch/work/scope/envlib-ingest-base`, `uv sync --extra hilltop` with `UV_PROJECT_ENVIRONMENT` on disk as
  the preamble says, then `uv run pytest -q`). Then drive the real functions with the staged data. The experiments
  that decide the plan's questions:
  1. **The event rule at 10 minutes.** Run the toolkit's event sum (`resample(t, v, statistic='sum', freq='10min',
     events=True, max_gap=...)`, or `runner._values`/`dataset_values` with a minimal config) on ES records read with
     `hilltop.read_record` from the staged cache (server key `odp.es.govt.nz_data.hts`, measurement `Rainfall`). Plant
     council-made totals in a copy of a record — the shapes of MDC's code-300 stretches described in the synthesis
     (hourly or 15-minute totals replacing the tips, alone or as a run) and any other shape you think a council could
     produce — and show what `max_gap` 3 h, 10 min and shorter store. Does `max_gap` ≤ the interval leave every such
     total out? Which shapes get through?
  2. **The per-site choice on WCRC's real lists.** Apply the plan's order and pins to `profile.json` and
     `measurement-lists.json`, with the exclusions in the plan's rulings, and compare the chosen names with WCRC's
     Primary/Secondary sheet and with what the legacy extraction reads.
  3. **Where the measurement name is used today.** Trace every use of `SERIES[key]['measurement']` and of a
     measurement name as a key (cache paths, SiteList files, assessment dicts, factors and exclusions keyed by name,
     the station tables) and check that the plan's step 1 covers each one. Driving the current adapter with a fake
     source of two SiteLists (the test suite has fakes) is a good way to see what breaks.
  4. If the container reaches WCRC's public server (`https://hilltop.wcrc.govt.nz/`, `data.hts`; hilltop-py's
     `Hilltop(...).get_site_list` / `get_measurement_list` / `get_data`, or the toolkit's `HilltopSource`), you may
     check a claim against it, keeping requests few and one at a time.
  A re-implementation of the logic in a script of your own is a model of your reading, not a test of the code;
  claims from one are weighted as reasoning. Paste the commands and outputs. Mutating your copy to see whether a guard
  actually fires is encouraged.
- **Evidence for every experiment.** For each experiment a finding rests on, paste its command and raw output into
  your reply, whoever ran it.
- **Look for what I did not think to check.** The questions below are where *I* suspect I am weak, which is exactly
  the wrong place to stop.
- **Separate severity.** "Wrong, will publish bad data or lose data" is a different class from "I would design this
  differently".
- Do not open git-ignored local machine configuration — out of scope.

## Reproduction notes

- `scripts/names_detail.py <wcrc-survey dir> 12` and `scripts/pins_check.py <wcrc-survey dir>`: plain Python on the
  survey files.
- `scripts/es_rain_shape.py`, `es_burnside.py`, `es_heartbeat.py`: run from `envlib-ingest-es/` as
  `uv run --project ../envlib-ingest-base python <script> config.py`, after pointing `CACHE_DIR` in your copy of
  `config.py` at `/scratch/work/scope/evidence/hilltop-cache`. They read `assessment/assessment.json` from the working
  directory.
- `scripts/sensor_agree.py` made GetData requests to WCRC's server (3 days at four sites).
- The survey: `python -m envlib_ingest_base.hilltop_survey` with the `--measurement` list in
  `envlib-ingest-wcrc/assessment/README.md`.

## Questions I am least confident about

1. **Coverage of step 1.** Does the plan name every place a measurement name is used or keyed, and is "first listed
   name whose SiteList lists the site with coordinates, unless pinned" well defined when a SiteID has problems
   (missing, shared) in one SiteList and not another, or coordinates under one name and not another?
2. **The string path.** Can anything in step 1 change a live council's stations, stored values, cache paths, dataset
   ids or run behaviour?
3. **The stale-choice alarm.** Is its condition right (MeasurementList `To` in the server's local time, the deep
   window, a failed MeasurementList request, a site whose other name is live only briefly)? Is an alarm without a
   refusal the right outcome, given that the site keeps publishing nothing new?
4. **Event rain at 10 minutes.** Is `max_gap` ≤ the interval sufficient to keep council-made totals out of a 10-min
   dataset? What about the event engine's handling of the window's first segment, `LEAD_HOURS`, the quality codes
   (`interval_worst_code` with events), the trim after the last reading, and the alarm? Is the plan's planted-total
   test built the way real council totals appear, and would it fail against today's code?
5. **The 10-min station table for event gauges.** Is judging an event gauge by the event sum's stored share at the
   dataset's `max_gap` sound, and what does it do with ES's and WCRC's gauges?
6. **The overlap command.** Is the design right: inputs from config and the live SiteLists, owners discovered from the
   catalogue, a restricted catalogue reached by a token file, in a public toolkit?
7. **WCRC.** Anything in WCRC's data the plan misses: units (`m3/s` beside `m3/sec`), stage served in mm at sites a
   comment calls "surveyed to NZVD2016" against the stage encoding's 55 m top, sites without coordinates, rain gauges
   with a 1-h heartbeat, the daylight-saving hole, the order and the three pins, the exclusions.
8. **Anything in the plan that contradicts the toolkit's README, the record (`planning/hilltop-migration.md`) or a
   recorded ruling.**

## Deliverable

A ranked list of findings, most serious first: what it is, why it matters, what has to happen for it to bite, your
confidence, and the evidence — the file and line, or the command and its actual output. For every finding you mark
verified, state **(a)** what you executed or derived, and **(b)** what it depends on that you did *not* check —
assumptions inherited from me, baselines taken on trust, alternatives not tried. Clause (b) is the one I need most.

Do not report a version, a timing or an output you did not observe; "I reasoned this from the source" is a good
answer, invented provenance is worse than none. Refuting one of my claims with evidence is a valuable outcome. If part
of the work is sound, say what you checked to conclude that, not that it looks reasonable.

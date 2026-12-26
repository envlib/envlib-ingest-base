# BOPRC and ORC: probe of their SOS servers (2026-12-21)

BOPRC and ORC are not Hilltop councils. Their tethys extractions (`tethys-extraction-bop-env/env-raw`,
`tethys-extraction-orc-env/env-raw`) read Aquarius through a 52North SOS 2.0 server, with ThinSOS's `SOSish`: one
`GetDataAvailability` (every offering, named Aquarius's way `<Parameter>.<Label>@<Location>`), one
`GetFeatureOfInterest` (the stations), then two `GetObservation` requests per offering. This folder probes both
servers read-only before a plan for an SOS adapter in the toolkit.

| file | what it is |
|---|---|
| `sos_probe.py` | The offerings per `Parameter.Label` (active = a phenomenon time within 30 days), the features and their coordinate order, and a few days of observations per kind with the raw stamps and the response shape. |
| `sos_series.py` | The last 30 days of every active offering of the listed labels, saved as served to `~/data/boprc-orc-probe-2026-12-21/<name>/`, with each one's interval, long gaps and zero share. |
| `rain_hourly_compare.py` | From the saved series (no requests): what the `Master-Hourly` rain series is, against `Master`. |
| `orc-*.json`, `orc-*.log` | ORC's outputs, 2026-12-20 about 20:20 UTC. |
| `boprc-*.json`, `boprc-*.log` | BOPRC's outputs, 2026-12-20 about 20:45 UTC, run on uswest12 (below). |
| `session_checks.py`, `.log` | The plan's checks on the saved data (no request): `'EMPTY'` placement, the listing's ends, rain logging, active labels per site, bad points. |
| `orc_requests.md` | Four GetObservation requests to ORC (2026-12-20 about 21:18 UTC): both ends included, the single-measurement shape, the empty answer. |
| `thinsos_offline_check.py`, `thinsos_retry_check.py` | ThinSOS 0.1.2's parsing on both shapes under pandas 3, and its retry of a read timeout (offline). |
| `maxgap_gt187.py` | GT187's marked gap through the event sum at 65 min, 90 min and 2 h. |
| `thinsos_mutants.py`, `.log`; `sos_mutants.py`, `.log` | The mutation checks of ThinSOS 0.2.0's tests and of the toolkit's SOS tests. |
| `request_ahead_check.py`, `.log` | Step 4.1: ORC's answer to a request ending 2 h after now. |
| `orc_scratch/` | Step 4.2: a scratch ORC config (`--local` only), its logs, and `rain_vs_master_hourly.py` and its log. |
| `boprc_scratch/` | Step 4.3: a scratch BOPRC config, `run.sh` (the container run on uswest12), its logs, and `flow_vs_hourmean.py` and its logs. |
| `sos_site_table.py` | A council's site table for review (`assessment/sites-proposed.md` and `.geojson`). |
| `max_gap_table_sos.py` | Rain at several `max_gap` values over a council's 60-day cache. |
| `gt289_vs_bucklands.py`, `.log` | ORC's GT289 against FENZ's Bucklands, hour by hour: two gauges. |
| `orc_gate_flow_diagnosis.py`, `.log` | Why ORC's gate found three flow stations unequal to tethys (a revision; tethys's unweighted mean). |
| `orc_live_vs_local.py`, `.log`, `_control.log` | ORC's live datasets after the history backfill against the gate's local build; the control reads one step later. |

The raw listings (`<name>-availability.json`, 3 to 5 MB, and `<name>-foi.json`) and the saved series (18 MB for ORC)
are in `~/data/boprc-orc-probe-2026-12-21/`; `sos_series.py` and a re-run of `sos_probe.py` read and write the
listings in the probe directory given.

## ORC (`http://orc52north.orc.govt.nz/service`)

- 6,627 offerings, almost all inactive lab and field data. The active continuous ones: `Discharge.Master` (34 of 35),
  `Discharge.Hydrotel.NIWA` (1, at EM287), `Rainfall.Master` (39 of 41), `Rainfall.Master-Hourly` (25 of 26), plus
  air temperature, wind, PM10, soil moisture and a few water-quality sensors. No stage.
- 1,781 features: identifier (`EM131`), name (`Kakanui at Clifton Falls Bridge (EM131)`) and a point; no altitude or
  other fields. The point is latitude first at 1,773 (so ThinSOS's swap is right) and in neither order at 8.
- Stamps are UTC (`...Z`). The bulk form (`result.fields` and `result.values`) carries only the time and the value: no
  quality code. A gap is served as the value `'EMPTY'` (10 in the 30 days), so Aquarius marks its gaps.
- Flow: every `Discharge.Master` is a steady 5-min record (8,620 to 9,234 values in 30 days; the longest gap 32.5
  min).
- Rain `Master` is a tip record (corrected 2026-12-21; the first reading here called it interval totals). At 35 of 39
  gauges each positive value is one tip (0.2 or 0.5 mm; three gauges hold one 2.0 to 2.5 mm reading) at an arbitrary
  second, between zero heartbeats every hour, 5 min or 1 min. Four gauges sit on a slot grid (EM161, FD137 and GT398
  at 5 min, EM758 at 10 min). The event sum (`'logging': 'events'`) reproduces `Master-Hourly` at every hour
  (`session_checks.log`, and both review arms of round `sos-adapter-plan-1`). Zeros are 41 to 99 % of the values.
- Rain `Master-Hourly` is derived: at all 24 locations with both, each value equals the `Master` sum over (H-1h, H],
  stamped at H (`orc-rain_hourly_compare.log`). Every hour of `Master` held a reading in these 30 days, so whether
  `Master-Hourly` fills an outage with 0 is not seen.
- Telemetry: the newest values were 19 to 79 min old at 20:20 UTC. One `GetObservation` of 3 days takes about 4 s.
- tethys's config gives ORC's data as CC BY 4.0, owner Otago Regional Council; ORC's own terms are not read yet.

## BOPRC (`http://sos.boprc.govt.nz/service`)

The server accepts only whitelisted addresses. Its tethys extraction runs on the swarm's processor nodes (uswest9,
uswest12), which reach it; the manager (uswest11) and this machine time out. So the probe ran on uswest12 (Mike,
2026-12-21), from `/tmp/boprc-probe` (removed afterwards), and its outputs were copied back. The plan's and code's
review arms must not contact this server, ORC's, or the swarm: these outputs are their evidence.

- 4,530 offerings. The active continuous ones for envlib: `Discharge.Primary` (23 of 25), `Stage.Primary` (24 of 25),
  `Precip Total.Primary` (51 of 52); beside them derived or alternative series: `Discharge.HourMean`, `DayMean`,
  `Primary_TideRemoved` (1), `Operational` (1); `Stage.NZVD2016` (8), `Moturiki` (2), `Operational` (2),
  `Operational_Moturiki` (1), `Secondary` (1); `Precip Total.HourTotal`, `DayTotal`, `MonthTotal`, `YearTotal`.
  Also tide, wave, lake and groundwater levels and many water-quality series.
- 3,897 features, the same shape as ORC's (identifier such as `BR518499`, name, point); latitude first at 3,895.
- Stamps are UTC, no quality code. `'EMPTY'` marks gaps in flow and stage (3 to 7 per label in 30 days; 266 in
  `Discharge.Primary_TideRemoved`), never in the raw rain.
- Flow and stage: 5-min records (two stage sites at 1 min); a few gaps, the longest 195 min.
- Raw rain (`Precip Total.Primary`) is a tip record too (corrected 2026-12-21). Its stamps sit off any 5-min grid at
  all 51 gauges, 6,998 of 8,258 positive readings have a zero exactly 1 min before, and zero heartbeats run every 10,
  15, 20, 30 or 60 min by gauge. Tips are mostly 0.5 mm (also 0.42, 0.49, 0.62). Zeros are 80 to 97 % of the values.
  Its gaps are silent: no `'EMPTY'`. One outage is shared by 25 to 32 gauges (by the criterion) from about 06:00 UTC
  on 2026-11-23 to about 00:00 on 2026-11-24; the flow at BR518499 runs through it. The longest gap is 5.5 days
  (CO672223).
- **`HourTotal` fills gaps with zeros.** At 50 locations, 35,887 of 35,895 hourly values equal the raw sum over
  (H-1h, H], stamped at H; in all 1,382 hours with no raw reading at all, `HourTotal` is 0 mm
  (`boprc-rain_hourly_compare.log`). The old tethys extraction feeds tethys's BOPRC rain from `HourTotal`, so tethys
  holds 0 mm through those outages.
- One `GetObservation` of 3 days takes about 4.4 s. tethys's config gives BOPRC's data as CC BY 4.0; BOPRC's own
  terms are not read yet.

## For the plan (next: an SOS adapter in the toolkit)

Both councils go through one new adapter, the runner's fourth source kind after ECan's CSVs, Hilltop and FENZ. It is
a toolkit change, so it gets a plan, Mike's look at the unreviewed draft, and a review round on his go. What the probe
settles or leaves open:

- **Raw series only.** Never a server-derived total or mean (`HourTotal`, `Master-Hourly`, `HourMean`, `DayMean`, ...):
  BOPRC's `HourTotal` reads 0 mm through outages, the Hilltop rule's reason ("NEVER use Hilltop server-side
  aggregation"). envlib computes its intervals from the raw readings, as for Hilltop.
- **The label per series.** Raw is `Primary` at BOPRC and `Master` at ORC; some sites carry variants (BOPRC's
  `Primary_TideRemoved`, `Operational`, stage datums `NZVD2016`/`Moturiki`/`Secondary`; ORC's
  `Discharge.Hydrotel.NIWA`, a NIWA site). A default label per measurement, with per-site pins, like WCRC's sensor
  names (toolkit 0.13.0) and its review rounds.
- **Gaps.** `'EMPTY'` (a string in place of the value) marks a gap in flow and stage at both councils and in ORC's
  rain; BOPRC's raw rain gaps are silent. Every marker sits inside a gap the stamps show (`session_checks.log`), but
  the review showed that the gap rules can still bridge one: at a `max_gap` of 2 h the event sum reads a marked ORC
  gap as dry (`maxgap_gt187.py`). So ORC's `max_gap` is at most 90 min (Mike, 2026-12-21), and a mean bridging a short
  marked gap is a documented limit. (This bullet first said the slot sum handles the rain; both councils' rain is
  tip records, so it is the event sum.)
- **Time.** Stamps are UTC with `Z`: no clock table needed. The derived hourly totals are stamped at the end of their
  hour; that the raw interval totals are end-stamped too is likely but not yet checked.
- **Stations.** `GetFeatureOfInterest`: identifier (the `station_ref`), name (ORC's carries the id in brackets, `Kakanui
  at Clifton Falls Bridge (EM131)`), and a point, latitude first. No altitude, no authority, no licence per site, so
  the site rule must come from elsewhere (owner in the name? NIWA-labelled series?). A few features have unusable
  coordinates (8 at ORC, 2 at BOPRC).
- **Request cost.** One `GetObservation` per series, 4 to 6 s each whatever the window (3 or 30 days); about 75
  series at ORC and 100 at BOPRC, so about 5 and 7.5 min per council run done one at a time. `GetDataAvailability`
  (2 s, 5 to 8 MB) lists every offering. Its end times come from a snapshot the server refreshes now and then: ORC's
  all fall on 2026-11-29/30 and BOPRC's on 2026-12-18, against data to 2026-12-20 (`session_checks.log`).
- **Access.** BOPRC is reachable only from the swarm's processor nodes (whitelist); a probe or local test against it
  runs on uswest12. Review arms must not contact either server or the swarm (Mike, 2026-12-21); the saved outputs are
  their evidence.
- **Not yet read:** each council's own licence terms; whether either serves stations' metadata elsewhere (Aquarius Web
  Portal); BOPRC's stage would be new to tethys, and both councils' tethys products (buckets `bop-env`, `orc-env`,
  version 2022-05-01: flow 1H, `last_value`, rain 1H) are the later feed rows.
- **The outside anchors:** the old extractions (`tethys-extraction-bop-env/env-raw/env_data.py`,
  `tethys-extraction-orc-env/env-raw/env_data.py`), ThinSOS's `SOSish` (`~/git/ThinSOS/thinsos/core.py`), and the
  tethys data they wrote (the gate, later).

## The plan and its first steps (2026-12-21)

The plan builds on ThinSOS (Mike: fix it upstream rather than re-implement it) and puts an SOS source behind the Hilltop
council machinery. Plan review: round `sos-adapter-plan-1` (Fable on `claude-api`, Sonnet on `claude`); its synthesis
and Mike's rulings are in the review folder's `synthesis.md`. The work so far:

- **Step 0, ThinSOS 0.2.0** (`~/git/ThinSOS`, unreleased): a `time` column holding each reading's time in both answer
  shapes (`resultTime` unchanged); strict dates and stamps; typed errors; a timeout and retry count; `dedupe=False`;
  pandas 3; and `urllib3>=2` in place of `requests`. 26 offline tests pass in 0.6 s under pandas 3.0.3 and at the
  pandas 2.0 floor; 15 of 15 mutants are killed (`thinsos_mutants.log`).
- **Steps 1 to 3, toolkit 0.15.0** (unreleased): `envlib_ingest_base/sos.py`, the shared changes in `hilltop.py` and
  `hilltop_council.py`, the README's "SOS sources". The suite holds 809 tests (27.2 s; 774 in 27.6 s before), and 15 of
  15 mutants are killed (`sos_mutants.log`). One mutant first survived: the check test ran on an empty site list.
- **Step 4.1** (`request_ahead_check.log`): a request ending 2 h after now returns what one ending at now returns, at a
  flow and a rain offering.
- **Step 4.2** (`orc_scratch/`): ORC with a scratch config. The 7-day cache took 5 min 16 s (76 series, 78
  requests, no failure); `create --local` stored 35 flow and 38 rain stations; `update --local` took 5 min. The
  hourly rain equals ORC's own `Master-Hourly` at all 3,981 hours both hold (24 gauges). No hour is held by only one
  side. With the hour's label shift removed on purpose, the comparison fails (370 hours differ).
- **Step 4.3** (`boprc_scratch/`): BOPRC with a scratch config, in a throwaway `python:3.12-slim` container on uswest12
  from the two wheels built from source (pandas 3.1.2, urllib3 2.8.1; the folder and the pulled image were removed
  afterwards). The 7-day cache took 561 s (115 series, 117 requests, no failure). `create --local` stored 25 flow, 27
  stage, and 51 rain stations, as predicted for the scratch config's labels. `create` took 572 s and `update` 512 s,
  against the predicted 7.5 min. The update merged 24 flow stations: FO620177's `Primary_TideRemoved` stored 11 hourly
  means in 7 days and none in the update's window. The outside anchor: the hourly flow means agree with BOPRC's own
  `Discharge.HourMean` (end-stamped) within 0.5 % at 95.9 % of 1,650 hours (`flow_vs_hourmean.log`; predicted at
  least 95 %). Without the hour's shift they agree at 46.2 %, and the check fails, as it must
  (`flow_vs_hourmean_control.log`). One site, LM970794, agrees at 59.4 % of hours (median difference 0.4 %).
- **Code review** (round `sos-adapter-code-1`: Fable and Sonnet on `claude`; findings, verdicts, and Mike's rulings in
  its `synthesis.md`). Neither arm found a path that stores a wrong time, a wrong unit, or `'EMPTY'` as a value, and both
  found the Hilltop output unchanged. All remedies were applied (Mike, 2026-12-21):
  - **A:** the import guard catches `ImportError`, so an old ThinSOS no longer breaks the Hilltop councils.
  - **B:** new tests cover the unit factor on every path; a conflicting stamp; `inf`; an `'EMPTY'`-only answer; a
    shared site name; the timeout and retries; the estimate; and the NEMS sentence.
  - **C:** each site's cached pieces record when that site was requested. This fixes a 0.14.0 bug that would have made
    `record` refuse the sites a long pull reached late (Hilltop pulls took 3 to 9 min, so it had not shown).
  - **D, F, H, I** in ThinSOS: the `SOS` class dedupes by `time`; a feature or listing entry without a geometry or
    range no longer stops the list; `Retry-After` is not honoured; `SOSError` is a `ValueError`; `dedupe` is
    keyword-only. Also the stale `setup.py`, `requirements.txt`, and `conda/meta.yaml`.
  - **E:** a unit refusal does not count toward the cache's stop. **G:** `SITE_CLOCKS` is refused for SOS. **H:** a
    hung server is a `FetchError`. **J:** the `'EMPTY'` count is logged at info, and the clock alarms name the right
    cause for SOS.
  - **K:** `flow_vs_hourmean.py` now checks each site and takes an absolute tolerance of 0.001 m3/s. Every site agrees at
    100 % of its hours, LM970794 included (median absolute difference 0.0001 m3/s: `HourMean`'s rounding, as Fable
    traced). The control without the hour's shift fails at all 10 sites. The ORC rain control's log
    (`rain_vs_master_hourly_control.log`) and GT187's (`maxgap_gt187.log`) are saved.

  After the remedies, ThinSOS passes 30 tests (1 skipped) under pandas 3 and at the pandas 2.0 floor, and 21 of 21
  mutants are killed. The toolkit passes 825 tests (about 31 s, against 27 s before), and 31 of 31 mutants are killed.
  Those include every survivor either arm reported.
- **Deviations from the plan, kept:** the cache manifest records the configured unit that every piece was checked
  against, not the served string; the contract test checks each interface member on both sources, and the full chain
  runs per source; the argument is `retries` (one retry, two attempts), not `max_attempts`; ThinSOS reads an answer
  mixing both shapes whole, instead of raising.
- **ThinSOS 0.2.0 and toolkit 0.15.0 are on PyPI** (2026-12-21). Each wheel matches its source file for file, and
  the toolkit's lock takes ThinSOS from PyPI; the temporary local source is gone.
- **The base image** `envlib-ingest-base:0.15.0` is pushed (2026-12-21, 00:49 UTC).
- **ORC's repo** (`envlib-ingest-orc`, 2026-12-21; its `assessment/README.md` holds the detail). Rulings (Mike): EM587
  kept and FA959 left out; EM287 kept under `Discharge.Hydrotel.NIWA`; flow hourly and at 10 min, rain hourly only;
  rain's `max_gap` 90 min. The 60-day cache took 10.5 min (76 series, 154 requests, no failure). 35 flow sites and 38
  rain gauges are kept (`assessment/sites-proposed.md` and `.geojson`, from `sos_site_table.py`). Every `max_gap` from
  65 min to 3 h leaves the same 2 wet hours absent, and from 2 h 9 marked hours read dry (`max_gap_table_sos.py`). GT289
  sits 1.09 km from FENZ's Bucklands but is another gauge (`gt289_vs_bucklands.log`). The licence is open: ORC states
  none for its data (the repo's `PROVENANCE.md`).
- **ORC's rulings, continued (Mike, 2026-12-21):** GT921 left out (it serves only a derived series); the site table
  approved; CC BY 4.0 (ORC's own statements are unclear).
- **ORC's gate** (the repo's `assessment/README.md`, "The gate against tethys"; run files `~/data/orc-gate-2026-12-21/`):
  PASS, and PLANTS PASS. Three flow stations are named as known tethys defects. EM145: ORC revised it after tethys
  stored it. EX666 and EM759: tethys's hourly mean is unweighted; its own method reproduces tethys at 151 of 164 and
  164 of 164 hours (`orc_gate_flow_diagnosis.py` and its log). The first run's stale-cache count was mine: the cache was pulled
  before the build. The gate's scripts took two small changes in tethys-extraction-envlib (the SOS cache key; no stage).
- **ORC in envlib (2026-12-21/22):** Mike ran `create` (20:42-20:46 UTC; every dataset's first stamp 2026-12-14
  20:00; 35, 38, and 35 stations). The history backfills from the cache (2026-10-23 to that stamp: 1,268 hours, and
  7,608 ten-minute steps) exited 0. Only the left-out sites were skipped for empty records (EM567, EM564, EM622). Live
  against the gate's local build, both from the same cache, before 2026-12-14 03:00: every value equal and no hour
  missing on either side, in all three datasets (`orc_live_vs_local.py` and its log); read one step later, the same
  check finds 41,966 flow hours, 6,965 rain hours and 194,541 ten-minute steps differing (`_control.log`). The
  backfills took `--end` at the first stamp, as `create`'s log line says, not one interval later as the council
  READMEs say. The later end would also fill gaps in `create`'s first step, but that step holds every station in all
  three datasets (read 2026-12-22), so nothing was missed.
- **ORC live (2026-12-21):** Mike deployed `orc-env-envlib` (image `envlib-ingest-orc:0.1`, cron at :35). The first
  run, on uswest9 from 21:37:25 to 21:43:31 UTC (about 6 min against the predicted 5), merged 35, 38, and 35 stations
  with no gap step and no QC reject, and it raised no alarm. The datasets then ended at 20:00 (hourly) and 21:10
  (10-min). Its only warning, `PartialDataWarning` on the working copy, is in ES's runs too.
- **ORC's feed row (2026-12-22):** written and rehearsed (PASS); Mike's cutover replaced `orc-env-raw`, and the first
  run's `compare.py --transfer orc` passes (`planning/feed-orc/README.md`). ORC is done: live in envlib and feeding
  tethys.
- **Next:** BOPRC, below.

## BOPRC's assessment (2026-12-25)

It is in the council's repo, `envlib-ingest-boprc/assessment/README.md`: the 60-day pull, the findings, and the rulings it waits for.

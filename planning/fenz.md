# FENZ: the plan and its record

The approved plan (draft 4, 2026-12-01) for the OPEN_WORK item "FENZ's stations into envlib", kept as the item's
record. Implementation notes and results are added below it as the work proceeds.

*Draft 4 (2026-12-01), for the OPEN_WORK item "FENZ's stations into envlib" (`envlib-ingest-base`). It follows
plan-review round `fenz-plan-1` (Fable + Sonnet) and your decisions in the synthesis. The reviewed draft 3 is frozen
at `the session scratchpad (`plan-frozen-fenz-plan-1.md`)`, and the review record is at the end.*

## Core

**Purpose:** publish FENZ's own fire-weather stations to the envlib commons every 6 hours, as hourly and 10-min
datasets, with history from tethys back to 2021. The same API's NIWA and MetService stations go to a separate,
private catalogue, validated with the same envlib metadata.

**The source** (measured, and re-measured by both arms):
- **The API:** FENZ's API, hosted by NIWA. Requests carry the fire-weather website's `Referer`, as tethys's
  always have; the access method is recorded in the ingest repo's PROVENANCE.
- **The site list:** 368 fixed sites: 215 FENZ (`hv`), 117 NIWA or MetService, and 36 council or unidentified
  sites, which are left out.
- **Per site:** one request returns every variable for the last 24 hours (144 slots). There is no date parameter
  and there are no codes.

**Mechanism:** the toolkit's runner with a new `FenzAdapter`, plus four runner changes:
- (1) a source-reach clamp, which moves the raw and publish starts together;
- (2) no stored interval may end after the station's last reading. This applies to GDC too;
- (3) a backfill of values already at the dataset's interval;
- (4) guards: `merge_dataset` refuses a different ref at an existing station's location, a commons merge refuses
  any ref without an accepted suffix, and the envlib floor rises to `>=0.2.0`.

**History from tethys:**
- **Hourly from 2021-01-27:** tethys's hourly values. A rain hour is kept only where tethys holds a temperature
  mean for it, because tethys stored 0.0 mm for outage hours.
- **From each station's 10-min start:** hourly values recomputed from the 10-min readings, and 10-min values from
  2025-03/06.
- **Nothing before 2021:** that record is a different, gap-filled product.

**Top risks:**
- (a) **Restricted data reaching a public bucket.** It is guarded by the suffix filter at the adapter and again
  at the runner, plus a private-bucket allow-list on both tomls. The commons' licence policy can't see stations,
  so it is not a guard here.
- (b) **The 24-hour reach:** three failed runs in a row lose readings for good. A 401 or a unit change alarms on
  the first run.
- (c) **The tethys backfill's identity work:** relocated refs, retired refs, co-located aliases and manifest gaps.
  Each is a reviewed table or a refusal.

## Context

- **tethys today:** `tethys-repos/tethys-extraction-fenz` runs every 8 h. It drops `_ms`, `_nw`, mobile units and
  duplicate coordinates, and writes everything else as owner `FENZ`, CC BY 4.0, to the public bucket
  `fire-emergency-nz`.
  - **Reviews** use a redacted copy of that repo's configuration, never the repo itself.
  - **Its NIWA and MetService refs:** its bucket also holds NIWA and MetService refs from before the `_nw`
    filter. What to do about tethys's copy is tracked separately.
- **The template:** GDC (`envlib-ingest-gdc`, in scratch since 2026-12-01).
- **GDC's 2889 and 2890** are live here as `poroporo_hv` and `pouawa_hv`, 1 m from GDC's sites.
- **The licence policy:** envlib 0.2.0. A catalogue declares `'open'` or `'any'`, and custom licences are
  `LicenseRef-<id>` with a `license_url`.

### Measured (2026-12-01)

**Sites by id suffix** (fixed sites). The suffix decides the operator. `source_code` is null on 77 sites and wrong
on some: eltham_hv and goudies_2_hv carry `ST`, and waimate_coastal_hv carries `HZ`. All three are FENZ's (Mike
checked the councils, 2026-12-01).

| Suffix | Sites | Who | Destination |
|---|---|---|---|
| `hv` | 215 | FENZ | commons |
| `hb` `gd` `hz` `ak` | 11, 8, 7, 6 | council stations relayed | skipped (F0) |
| `cf` `st` | 3, 1 | unknown | skipped (F0) |
| `nw` | 60 | NIWA | separate catalogue |
| `ms` | 57 | MetService | separate catalogue |
| `hvm` | 19 | FENZ mobile units, no data | skipped |

**Observations:**
- **The variables:** air temperature (°C), RH (%), wind speed (kph; ÷3.6 is exact), wind direction (°, integers)
  and rain (mm). Some sites also serve soil temperature and soil moisture. Soil moisture is served as "mm" with
  values of 18–43, which looks like % VWC.
- **The window:** 144 slots, anchored to the hour or the latest reading.
- **Latency:** 10–70 min.
- **Intervals:** mostly 10 min. Some sites log at 30 min (slopedown, ruatahuna) or hourly (kaipara_st).

**tethys** (read by both arms and by me):
- **Labelling:** interval-start. Hourly rain is (H, H+1h] labelled H, and the hourly means are trapezoids.
- **10-min starts:** 10-min temperature from 2025-06-30 at 211 stations; the other 10-min variables from
  2025-03-11.
- **Stamps:** float jitter of ±256 ns, plus real late stamps up to +27 s. slopedown has 62 conflicting duplicates.
- **Chunks:** netCDF3, zstd-compressed. Older keys have no version directory, so keys are always read from the
  manifest.

## Decisions

**F0 (Mike). Commons: FENZ's own `hv` sites only.** Council stations come through each council's own ingest, and
unknown operators are left out.

**F1 (Mike). Two repos and two catalogues.**
- `envlib-ingest-fenz` publishes to the commons.
- `envlib-ingest-fenz-restricted` publishes to a separate catalogue (policy `'any'`) in a **new private B2
  bucket**, which holds both its data and its catalogue.

**F2. Owners and licences.**
- **Commons:** owner `fenz`, `CC-BY-4.0`.
- **Separate catalogue:** owners `niwa` and `metservice`, each with a `LicenseRef-…` and a `license_url`.

**F3. Datasets per catalogue** (`processing_level='raw'`, Mike):

| Variable (envlib) | feature | Hourly | 10-min | Unit |
|---|---|---|---|---|
| precipitation | atmosphere | `sum` | `sum` (slot 600 s) | mm |
| temperature | atmosphere | `mean` | `point` (Mike) | degC |
| relative_humidity | atmosphere | `mean` | `point` | % |
| wind_speed | atmosphere | `mean` | `point` | m/s, 2 decimals (the same as tethys) |
| wind_direction | atmosphere | none (a linear mean of a direction is wrong) | `point` | degree |
| temperature | **soil** (tethys's `pedosphere`) | `mean` | none | degC |
| volumetric_water_content | soil | held until the unit is confirmed (Mike) | none | % ? |

- **The count:** 10 datasets on the commons now, and up to 10 per operator in the separate catalogue.
- **Encodings:** blunt bounds, each with its reason in config.
- **Units:** they come from config, never from tethys's attributes, which label RH and soil moisture as
  `m^3/m^3` although the values are 0–100.
- **10-min station tables:** from the assessment. A station joins if it logs at 10 min.

**F4. Windows: every run publishes what the source can serve.**
- **The clamp:** `config.SOURCE_REACH_HOURS = 24`. The raw start is at most `reach − 1 h` before `floor_hour(now)`,
  and **the publish start moves with it**, to the first whole interval at least `LEAD_HOURS` after the raw start.
  That gives about 21 h per run. It covers update, the daily run, heal and `create`.
- **Why both starts move:** both arms showed that clamping only the raw start still lets the daily run store a
  partial hour over a complete one.
- **A hole older than the reach** raises "unrecoverable from this source" once.

**F4b (Mike). No interval may end after the station's last reading.**
- **The rule:** in every runner path, a station's outputs stop at its last whole reported interval. A station
  35 min late no longer publishes a 5/6-reading hour, or a rain total short by one slot.
- **Scope:** this is runner-wide, so GDC gets it with its next image. Its newest complete hour then appears one
  hourly run later.

**F5 (Mike). Every 6 hours.**
- **The schedule:** cron `25 0,6,12,18 * * *`, sequential, 1 s between sites, about 7 min per run.
- **The load:** 332 requests and about 1.7 MB per run (~1,300 a day), against tethys's ~700.
- **`DEEP_UTC_HOUR`** must be a run hour, which config asserts.

**F5b (Mike). Access.**
- **The request:** the website's `Referer`, with an honest User-Agent (`envlib-ingest`).
- **`PROVENANCE.md`** records the access method beside FENZ's licence statement.
- **A 401 raises its own Sentry alarm** on the first run.

**F6 (Mike: the ref tethys holds; the review gave the reason). Co-located refs.**
- **What the API serves:** the 17 groups are aliases. Live, the `_b`/`_c`/`_d` refs serve values identical to the
  unlettered ref, which alone adds the soil series (both arms).
- **The choice:** `config.CO_LOCATED` picks the unlettered ref, because it serves the most variables. It is also
  the ref tethys holds.
- **The daily check** alarms if siblings ever diverge.
- **A later switch** is refused by the new merge guard (F9), never merged silently.

**F7. Unit check on every fetch.** A series whose served unit differs from config is skipped and alarmed. It never
counts toward the run's stop rule (F10).

**F8 (Mike). History from tethys.**
- **Hourly, 2021-01-27 → each station's 10-min start:** tethys's hourly values, merged as given:
  - temperature, RH and wind speed as served by tethys;
  - **rain only for hours where tethys holds a temperature mean.** tethys's rain sums stored 0.0 mm in outage hours
    (verified: 197 such hours at kaiwhata_hv). Its means drop hours with no reading, so a temperature mean marks a
    reported hour;
  - no wind direction (tethys's hourly direction was a linear mean).
- **Hourly, from each station's first whole hour of 10-min data:** recomputed by our resampler from tethys's
  10-min readings, so these values follow the live product's rules. The as-given batch ends exactly at that seam
  and runs first.
- **10-min:** tethys's 10-min values, through the raw paths: rain through the sum path, because tethys stamps the
  reading and envlib labels the slot start. Stamps are snapped to the 10-min grid within ±60 s, and conflicting
  duplicates are dropped. 10-min wind direction starts no earlier than 2025-03-12.
- **Nothing before 2021-01-27.** That record is a different product (verified at snowdon_b_hv): every hour of every
  year is present, so gaps were filled, and the summer temperature peak moves about 1 h at an era change in
  2012–2018. Its provenance is unchecked.
- **Relocated refs (Mike):** 23 refs (18 `hv`) have tethys history at older coordinates, to 2023-03-26.
  - Moves under 1 km are coordinate corrections, and that history joins the live station.
  - Moves of 1 km or more leave their old history out: naseby_forest 44 km, barnhill 5.6 km, nelson_creek 4.9 km.
  - `config.RELOCATED` lists each case with its distance, for review.
- **Retired stations (Mike):** the `hv` refs tethys holds that the API no longer serves, plus pre-2022 suffix-less
  refs at FENZ locations. They are listed in `config.RETIRED` with tethys's coordinates and name.
  - A retired ref at a live station's location (for example `poroporo`, 1 m from `poroporo_hv`) joins the live
    station instead of making a second row.
- **Manifests:** `record()` reconciles each dataset's manifest against its station list (station count and
  `n_times`) and refuses on a mismatch. The hourly RH manifest lists only 233 of its 414 stations (verified). The
  missing chunks exist under the same key pattern, so a reconciled reader fetches them by key.
- **NIWA and MetService history** goes to the separate catalogue only, under the same rules.

**F9. Operator and identity guards.** The licence policy judges a dataset's licence, never its stations, so it
can't catch a misfiled station (both arms).
- **(1) The adapter's suffix filter,** with unknown suffixes denied by default.
- **(2) The runner's check:** every ref in a commons-side merge (`create`, `update`, `backfill`) carries an accepted
  suffix (`config.ACCEPTED_SUFFIXES`).
- **(3) `merge_dataset` refuses a ref that differs from the stored `station_ref` at the same `station_id`.** Today
  it writes the new ref's values into the old row silently (verified). This is a toolkit fix.
- **(4) The restricted repo checks both tomls (member and catalogue) in every mode, scratch included,** against an
  allow-list of the private bucket.
- **(5) The envlib floor:** `>=0.2.0` in the toolkit, asserted at startup. The toolkit's lock pins 0.1.9, which has
  no policy and no `LicenseRef-` (verified).

**F10. Failures.** The stop rule counts distinct failing sites, not consecutive fetches. The per-site cache also
caches a failure, so a dead site costs one set of retries, not six.

## Steps

### 1. Assessment (read-only; one full pull after your go)
- **`assess.py`** pulls the site list and every fixed site once: 368 requests, about 7 min.
- **It records:**
  - per site, its variables, units and modal interval;
  - the co-located groups;
  - soil-moisture ranges.
- **It drafts the config tables** `CO_LOCATED`, `RETIRED` and `RELOCATED` from tethys's station lists, for your
  review.

### 2. Toolkit 0.11.0 (`envlib-ingest-base`, branch `dev`)
- **`fenz.py`:**
  - `FenzSource`: the site list and per-site fetch with retries and the `Referer`, cached per run, failures
    included.
  - `FenzAdapter(source, series, operators=, co_located=, retired=, relocated=)`:
    - `stations`: the fixed sites of the accepted suffixes, one ref per location;
    - `fetch`: units checked, unit factor applied, stamps parsed to UTC, duplicates collapsed;
    - `check`: collisions, gone refs and sibling divergence;
    - `record`: the tethys reader, by HTTP with no tethysts. It reconciles manifests, snaps stamps and maps
      relocated and retired refs.
  - `OPERATORS`.
- **`runner.py`:**
  - the reach clamp (F4);
  - the last-reading rule (F4b);
  - the as-given backfill (F8);
  - the suffix check (F9-2);
  - the stop rule and the unit skip (F7, F10);
  - a 401 alarm;
  - the envlib assertion (F9-5).
- **`tsortho.py`:** the station_ref guard (F9-3).
- **`CommonsPublisher`:** works with a private member bucket, with no public `db_url`.
- **`pyproject.toml`:** `envlib>=0.2.0`, with locks refreshed.
- **Tests** (failure cases first; fakes built the way the API and tethys build their data):
  - **the clamp:** a fake source serving only the last 24 h, its window anchored the API's way. Replays run at cron
    minutes **:05–:19 and :25** (the :25 case alone passes without a clamp, as both arms showed). The daily run
    never overwrites a complete interval.
  - **the last-reading rule:** a late station, and GDC's replay tests still passing.
  - **the station_ref guard:** a different ref at a stored location raises, in separate calls.
  - **the suffix check:** an `_nw` ref in a commons merge raises.
  - **the as-given backfill:** values equal tethys's after encoding; existing chunks are byte-identical; the seam
    leaves no hole and no double.
  - **the rain mask:** an outage hour with 0.0 and no temperature is dropped.
  - **a manifest mismatch** refuses.
  - **stamps:** jitter, +27 s and +30 s ties, conflicting duplicates.
  - **failures:** one refused series runs the other datasets, and 3 dead sites don't stop the run.
  - **the cache:** one request per site for seven series.
  Each test is mutated and must fail. The runtime is measured before and after.
- **The release:** `0.11.0`, the README, base image `0.11.0`. You publish it.

### 3. `envlib-ingest-fenz` (new repo; after your go)
- **The layout:** config (operators, `SERIES`, `DATASETS`, encodings, `CO_LOCATED`, `RETIRED`, `RELOCATED`,
  `SOURCE_REACH_HOURS`, windows), `stations.py`, `ingest.py` with the scratch guard, `assess.py`, `assessment/`,
  `PROVENANCE.md`, README, `pyproject.toml`, and the Docker and swarm files.
- **`PROVENANCE.md`:** FENZ's CC BY statement with date and channel (**you supply it**), and the access method.

### 4. `envlib-ingest-fenz-restricted` (new repo; after your go)
- **The layout:** the same, with the `nw` and `ms` suffixes, owners `niwa`/`metservice`, and their `LicenseRef-`
  licences.
- **The guard:** both tomls allow-listed to the private bucket in every mode (F9-4).
- **Scratch:** a scratch prefix inside the private bucket, never a public one.

### 5. Scratch week
- **Both repos** run against scratch catalogues.
- **The checks:**
  - every run succeeds;
  - a replay against a single build from saved responses;
  - stored values equal the served values;
  - hourly values compared with tethys;
  - duration and load;
  - every station_ref in commons-side datasets carries `_hv`.

### 5b. Backfill from tethys (scratch first, then production; you run the live ones)
- **The order,** per station batch: as-given hourly up to the seam, then raw-recomputed hourly, then 10-min.
- **The scratch gate:**
  - **values:** as-given values equal tethys's after encoding, and recomputed values equal a single build from
    tethys's 10-min readings;
  - **the rain mask:** no masked hour is stored. Its count per station is reported;
  - **existing data:** existing chunks unchanged;
  - **identity:** each relocated and retired entry lands where the table says;
  - **the comparison:** our hourly against tethys's over the 10-min era, with the differences explained. This
    replaces the lag test, which can't separate rain-closure conventions.

### 6. Production (your go for each step)
- **The commons:** `create`, then the backfill, then deploy. These are live catalogue writes, so you run them.
- **The separate catalogue:** created in the private bucket with `set_policy(licenses='any')`, then the same steps.
- **tethys's FENZ extraction keeps running** until plan 4.

## Records
- **`OPEN_WORK.md`:** the FENZ item's status, and new backlog items:
  - "FENZ soil moisture: confirm the unit";
  - "tethys's FENZ bucket holds NIWA and MetService refs" (neutral wording);
  - "FENZ: an API key of our own".
- **`planning/fenz.md`:** this plan, the measurements and the review record.
- **Memory `fenz-ingest`:** the licence and tethys judgements.

## Verification
- **Toolkit:** pytest with the runtime before and after, ruff and black on touched files, and the mutation pass.
- **Repos:** `check` against the live API, then the scratch-week and backfill-gate checks.
- **Not verified by this plan:**
  - the API beyond the week;
  - whether a served 10-min value is a sample or an average;
  - tethys's 2021–2025 hourly values beyond the 10-min-era comparison (means average across a hole's edge hours);
  - pre-2021 history.

## Review

**Round `fenz-plan-1`** (2026-12-01; the brief and the frozen draft 3 are in the scratchpad, and the results are
in `~/git/ai-review-harness/results/fenz-plan-1/`):

| Arm | Model | Executed | Live requests | Subagents | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: the runner with a fake 24-h source, a mock S3 publish, tethys reads | 32 to the API, plus the bucket | 0 | 26 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: the runner clamp prototype, merge experiments, tethys reads | 22 to the API, plus 57 to the bucket | 1 (tethys reads) | 19 min | 0 |

**What the review changed:**

| Before (draft 3) | After (draft 4) | Why |
|---|---|---|
| tethys hourly from 1996, merged as given | From 2021-01-27; rain kept only where a temperature mean exists; nothing earlier | tethys's outage zeros, and the gap-filled, phase-shifted pre-2021 record (both arms; verified) |
| The clamp moves the raw start | The raw and publish starts move together; tests at :05–:19 | Raw-only still overwrites; a :25 test is vacuous (both arms) |
| The newest interval may be partial | No interval ends after the last reading, runner-wide (F4b) | A station 35 min late publishes a 5/6 hour (Fable) |
| The commons policy is the second wall | Suffix checks at the adapter and the runner, a merge station_ref guard, a private-bucket allow-list on both tomls, envlib ≥0.2.0 | The policy can't see stations; the merge overwrites silently; the lock pins 0.1.9 (both; verified) |
| Relocated refs not considered | `RELOCATED` table: < 1 km joins, ≥ 1 km left out | 23 refs split across two station ids (both; verified) |
| `record()` reads the manifest | Reconcile the manifest with the station list, refuse a mismatch | The RH manifest omits 181 stations (Fable; verified) |
| Jitter: round to the minute | Snap to the 10-min grid within ±60 s, drop conflicting duplicates | Real late stamps up to +27 s, and 62 conflicting duplicates (Sonnet) |
| F6: "longest record"; `_b` may log at 10 min | Aliases; pick the ref with the most variables; alarm on divergence | Live values identical (both) |
| An honest UA, minimal headers | The website's `Referer`, recorded in PROVENANCE, a 401 alarm | 401 without it (both; verified) |
| Unit refusal raises in fetch | Skip and alarm; the stop rule counts distinct sites | One refusal fails every dataset (Fable; verified by reading) |
| Restricted publisher as is | Works without a public `db_url` | `KeyError 'db_url'` (Fable; verified by reading) |
| Soil `feature` from tethys | `soil` | `pedosphere` is not in envlib's CV (Fable; verified) |
| "10-min from early 2025" | Temperature from 2025-06-30, the rest from 2025-03-11 | Per-station spans (both; verified) |

**Verdicts:**

| # | Finding | Arm | Verdict | How often |
|---|---|---|---|---|
| 1 | Hourly rain 0.0 mm in hours with no reading | both | verified (ran: 197 at kaiwhata_hv) | ordinary |
| 2 | Pre-2021 is a different product | both | verified (ran: snowdon_b_hv) | every long record |
| 3 | The RH manifest lists 233 of 414 stations | Fable | verified (ran) | certain for RH |
| 4 | 23 relocated refs | both | verified (ran) | certain for those |
| 5 | The policy can't see stations | both | verified (read; both ran) | rare, but irreversible |
| 6 | Silent merge of a different ref at a location | both | verified (ran) | rare live, ordinary in the backfill |
| 7 | envlib 0.1.9 in the toolkit lock | both | verified | supervised runs |
| 8 | The member bucket is unchecked; GDC-style scratch would be public | both | verified (read) | rare, but irreversible |
| 9 | `Referer` required | both | verified (ran) | — |
| 10 | Raw-only clamp; vacuous test at :25 | both | accepted (both ran) | rare |
| 11 | One refusal stops every dataset | Fable | verified (read) | uncommon |
| 12 | Partial newest hour at late stations | Fable | accepted (mechanism read) | ordinary |
| 13 | Co-located refs are aliases | both | accepted (both ran live) | — |
| 14 | Suffix vs `source_code` | both | verified; Mike checked: FENZ, mislabelled | 3 sites |
| 15 | Late stamps and duplicates | both | accepted (Sonnet ran) | uncommon |
| 16 | Per-station 10-min starts | both | verified | — |
| 17 | poroporo_hv and pouawa_hv are live | Fable | verified | — |
| 18 | `db_url` and `pedosphere` | Fable | verified (read) | certain for the restricted repo |

**Next review:** I'd nominate a **code review after step 2** (Fable + Sonnet). Its triggers hold: the merge guard,
the clamp and the backfill gate are correctness gates, and one author writes both the code and its tests. It gets
its own go.

## Implementation (step 2: toolkit 0.11.0, 2026-12-01)

Uncommitted in the working tree, on branch `dev`, for Mike's review.

- **`runner.py`:**
  - the reach clamp, `_window_hours` (F4);
  - the last-reading rule, `_trim_after_last` in `dataset_values` (F4b);
  - the operator guard, `_check_refs` (F9-2);
  - `SeriesRefused` and `SourceAccessDenied`;
  - the stop rule counting distinct sites, settable through `STOP_AFTER_FAILURES` (F7, F10);
  - `backfill_values` and `backfill --as-given` (F8);
  - `retired_stations` in both backfills;
  - the envlib >= 0.2.0 assertion (F9-5);
  - `CommonsPublisher` without a `db_url`.
- **`tsortho.merge_dataset`** refuses a different ref at a stored station's location (F9-3).
- **`fenz.py`** (new): `FenzSource`, `FenzAdapter`, `Tethys` and `OPERATORS`.
- **Packaging:** `pyproject` sets `envlib>=0.2.0` and adds a `[fenz]` extra (urllib3, zstandard, scipy). The lock
  moves envlib 0.1.9 → 0.2.0, and the base image installs `[hilltop,fenz]`.

**A difference, accepted and documented** (README, "The runner"): updates never store the last, partial interval
before an outage longer than their window, whereas a single build stores it when its coverage passes. It follows
from F4b. `test_rain_after_an_outage_longer_than_the_window_is_kept_without_a_deep_sweep` now asserts exactly
that one interval per dataset.

**A finding during the live smoke test:** tethys's older chunks carry the pre-2022 suffix-less ref as their last
writer (`kaiwhata` for `kaiwhata_hv`). The chunk operator check accepts that one form only: the station's own
base name, read at the station's own location.

**Verification:**
- **The suite:** 472 tests in 20.5 s, against 427 in 18.5 s before. The new files are `test_runner_reach.py`
  (24 tests) and `test_fenz.py` (21).
- **Mutation, on a copy with bytecode off:** 11 runner mutants and 16 fenz mutants, all killed.
  - Removing the clamp fails the replays at :05, :12 and :19, and passes at :25, as both review arms predicted.
  - One surviving mutant was an instrument bug: it flipped the docstring, not the call.
  - Another survived because the test values were too kind (numpy gives 30 × 0.1 = 3.0). A 0.3 case now kills it.
- **The live smoke test,** read-only:
  - 201 `hv` stations after 14 aliases;
  - kaiwhata_hv's API fetch;
  - tethys: temperature as-given 2021-01-27 → 2025-06-29 23:00, then raw from 2025-06-30;
  - rain as-given to 2025-03-11 02:00, with 344 outage hours masked.

## Code review `fenz-code-1` (2026-12-01; Fable + Sonnet; results in `~/git/ai-review-harness/results/fenz-code-1/`)

| Arm | Model | Executed | Live requests | Wall time | Exit |
|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: replays against the real API window, real tethys end to end, 12 mutants | 9 to the API, about 60 bucket objects | 25 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: replays with drift and lateness, a full chunk scan, an xarray decode check | 12 to the API, about 44 MB from the bucket | 22 min | 0 |

**Both arms found the core sound when run:**
- **the clamp:** replays against the real API window at many cron minutes, with late stations and outages;
- **the decoder:** 0 mismatches against independent decodes;
- **the seam:** no hole and no double, and no stored value replaced;
- **the guards** fired on all five write paths.

**What they found:** silent, config-triggered paths and coarse failure handling.

**Changes, by your decisions and the cheap remedies:**
- **Mike's decisions:**
  - an offending ref is dropped with an alarm and the rest merge (`_accepted`, and `merge_dataset(on_clash='skip')`);
  - the rain mask requires a temperature in the hour and both neighbours;
  - backfills are history only by default;
  - `waverly_st` is accepted as an earlier name;
  - no staleness alarm.
- **Cheap remedies:**
  - live stamps are snapped;
  - the identity tables are validated;
  - a chunk must be written by the station itself, with `earlier_names` for `bottle_lake`, `ngaumu` and
    `waverly_st`;
  - `--as-given` checks the values' frequency and the station table, and refuses duplicates;
  - a 401 on the site list gets the access alarm;
  - a kept-ref-gone alarm;
  - one unit alarm per series per run;
  - an unreadable station is skipped and named;
  - the failure streak is per dataset, and `failed` lists only real failures;
  - type checks on the guard settings;
  - the version parse;
  - `check` calls `adapter.check`;
  - `private = true` is required without a `db_url`;
  - the `from` cutoff moves the seam;
  - the time fill is compared within a day;
  - the test fake serves the real API window.

**Verification after the fixes:**
- **The suite:** 491 tests in about 21 s.
- **Mutation, on a copy with bytecode off:** all 33 mutants killed. They are Fable's 12 (M9 and M10 were already
  killed) and 23 for the new fixes. N12, the streak, first survived and got the cross-dataset test.
- **The real-data smoke test:** kaiwhata_hv, bottle_lake_forest_hv, ngaumu_forest_2_hv and waverly_hv read cleanly
  under the strict chunk check. napier_hv raises (its 10-min temperature record is broken in tethys), and a batch
  skips and names it.

**Accepted, with no change** (decided or documented):
- after the seam the recomputation does not reproduce every hour tethys holds (coverage drops, outage zeros);
- a batch `--end` just after an outage begins can lose one interval (in the docstring);
- the stray-early-reading seam case is latent;
- `waituna_hv`/`tisbury_hv`: keep `tisbury_hv` (it serves soil and is the ref tethys holds); it goes in step 3's
  `CO_LOCATED`.

## Open for step 3 (Mike, 2026-12-01)

- **The 10-min station tables.** The hourly datasets take every listed `_hv` site automatically. The 10-min
  datasets use a fixed table from the assessment, so a new site joins them only by a config change (the daily run
  logs it).
- **The proposal to decide in step 3:** drop the table for the three 10-min `point` datasets (temperature, RH and
  wind), so they take every site; a 30-min logger then has values only at :00 and :30. Keep the table for the
  10-min rain `sum`, where a coarse logger's intervals are refused and would alarm on every run.

# FENZ: the plan and its record

The approved plan (draft 4, 2026-12-01) for the OPEN_WORK item "FENZ's stations into envlib", kept as the item's
record. Implementation notes and results are added below it as the work proceeds.

*Draft 4 (2026-12-01), for the OPEN_WORK item "FENZ's stations into envlib" (`envlib-ingest-base`). It follows
plan-review round `fenz-plan-1` (Fable + Sonnet) and your decisions in the synthesis. The reviewed draft 3 is frozen
verbatim in the round's brief (`~/git/ai-review-harness/results/fenz-plan-1/<arm>.brief.md`), and the review record
is at the end.*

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
| volumetric_water_content | soil | `mean` (held in draft 4; released by Mike 2026-12-02, see "Assessment") | none | m3 m-3 (served values ÷ 100) |

- **The count:** 11 datasets on the commons with soil moisture (10 in draft 4, before the 2026-12-02 ruling), and up to 10 per operator in the separate catalogue.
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

**Round `fenz-plan-1`** (2026-12-01; the brief, with the frozen draft 3, and the results are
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

*Resolved in step 3 (Mike, 2026-12-02): the four 10-min point datasets take every station; 10-min rain keeps its
table (`stations.RAIN_10MIN`). See "Step 3" below.*

- **The 10-min station tables.** The hourly datasets take every listed `_hv` site automatically. The 10-min
  datasets use a fixed table from the assessment, so a new site joins them only by a config change (the daily run
  logs it).
- **The proposal to decide in step 3:** drop the table for the three 10-min `point` datasets (temperature, RH and
  wind), so they take every site; a 30-min logger then has values only at :00 and :30. Keep the table for the
  10-min rain `sum`, where a coarse logger's intervals are refused and would alarm on every run.

## Assessment (step 1, 2026-12-02)

`envlib-ingest-fenz`'s `pull.py` and `assess.py`. The findings and the drafted tables are in that repo's
`assessment/assessment.md`, and the rules that build the drafts are in `assess.py`'s docstring.

- **The pull:** the `hv`, `nw` and `ms` sites only (332 requests), because council sites are skipped.
- **The chunk scan:** `assess.py` reads every tethys chunk (0.4 GB) for its own `ref` and for the station list's
  length check. The station lists alone miss most earlier names: `bottle_lake`, `ngaumu` and `waverly_st` are in
  the chunks only.
- **For step 5b, the tethys cache is not content-addressed.** `Tethys._raw` caches by key, and tethys rewrites its
  newest chunks and station lists in place. A backfill run from an old cache stops at the cache's date, and one
  run from a half-fresh cache is refused by the length check. Run each backfill from a fresh cache directory.

**Decisions on the assessment (Mike, 2026-12-02):**
- **Earlier names:** `kaitawa_hv` (at `waikaremoana_hv`), and `snowdon` and `snowdon_hv` (at the retired
  `snowdon_b_hv`), are the same stations. They go into `EARLIER_NAMES` with the three accepted before.
- **Lone readings are dropped.** A reading with no other reading of its series within 60 min is a sensor
  failure. The assessment's pull had them at six dead sensors, each a single value at 00:00 UTC (the fire-weather
  noon). tethys's 10-min history has 2,026 of them, 849 at 00:00 UTC. The rule applies to the live fetch and to the
  tethys reader alike, so it is a toolkit change for the step-3 plan. Hourly values are unaffected either way,
  because a mean or a sum needs two readings.
- **Known limit: tethys's 10-min temperature is incomplete for three stations.** For `napier_hv`, `hokitika_hv`
  and `long_gully_hv`, the station list counts more stamps than the chunks hold (napier: 7,526 listed, 55 in
  the one chunk found). The backfill refuses these three station-dataset pairs, and their hourly records are
  unaffected.
- **`karikari_hv` is left out.** It was an alias of `aupouri_peninsula_hv`, stored 193 m away: its hourly
  temperature is identical in 10,925 of 10,932 common hours, and its rain in all of them. Joining it would add no
  data and cost the 7 hours where the copies disagree.
- **Stuck sensors are published raw, as served.** `rotorua_hv`'s soil temperature has been exactly 0 since
  2026-07-22, and `hakatere_hv`'s wind since 2026-11-17 (direction 0, speed 0 99.3 % of the time). tethys shows
  such failures start and end, so a fixed exclusion would also drop good data. Filtering also has real limits:
  calm nights read 0, high-country soil sits at 0 °C under snow, and a run sees only 24 h. PROVENANCE records the
  known failures, and a quality-controlled product is backlog ("FENZ: a quality-controlled product").
- **30-min loggers in the hourly datasets:** the 14 stations that log at 30 min give the same hourly output as
  10-min stations (checked with the toolkit's `resample` on the pull: 23 hours from 48 readings, as from 144).
- **Soil moisture is published as a volume fraction, `m3 m-3` (Mike, 2026-12-02).** It is CF's canonical unit for
  `volume_fraction_of_condensed_water_in_soil`, and the commons' WRF 3 km soil moisture already uses it (cfdb-vars'
  `soil_moisture`: `m3 m-3`, 3 decimals). The API serves it as "mm" with values of 2–56, and tethys holds 0–100, so
  both the live factor and the tethys factor are 0.01. Taking the values as percent is the assumption: the only
  label FENZ publishes is "OBS FWSYS soil moisture" (Mike), and Harvest's documents give % VWC, but nothing names
  the sensor on FENZ's stations. Units are not identity fields in envlib, so a correction keeps the dataset id.
  **Confirmed by FENZ to Mike, 2026-12-02:** the values are percent; the OPEN_WORK item is closed.
  - **If it is really mm** (water in a layer of depth D, so VWC = mm ÷ D), tethys's hourly history (188 stations,
    since 2021) puts D at about 100 mm, where the two readings coincide. Each station's 99th percentile, its wet
    end, has a median of 46 across stations, a p90 of 54 and a maximum of 67: the saturation range of % VWC. A
    shallower layer would exceed soil porosity at dozens of stations. A 300 mm layer would put `karamea_hv`
    (median 40) and `lake_brunner_hv` (43) at about 0.13 all year. A single wrong depth is fixed by an exact
    rescale. Depths that vary by station would need a per-station table, and the consistent wet ends give no sign
    of that. One tethys spike of 303 falls outside 0–1 bounds.

## Step 3: filling `envlib-ingest-fenz`, with toolkit 0.11.1 (plan approved 2026-12-02)

The step-3 plan, draft 2, approved after plan review `fenz-step3-plan-1` (Fable + Sonnet). It fills the repo with
configuration only (`config.py`, `stations.py`, `ingest.py`, `PROVENANCE.md`, the Docker and swarm files) and makes
small toolkit changes (0.11.1): the unit `offset`, the 00:00 UTC lone-reading rule, the seam fallback for an
unreadable tethys 10-min record, and a required backfill `--end`. Nothing in it writes to the live commons.

### Decisions

**G1 (Mike). Units, and the conversions that produce them.** Served values become `value × factor + offset`, on
both paths. The served unit is still checked on every fetch, which raises `SeriesRefused` on a change.

| Series | API type, served unit | Stored unit | Live factor, offset | tethys factor, offset |
|---|---|---|---|---|
| `temp` | air_temperature, °C | K | 1, +273.15 | 1, +273.15 |
| `rh` | relative_humidity, % | 1 | 0.01, 0 | 0.01, 0 (tethys holds 0–100) |
| `wind_speed` | wind_speed, kph | m/s | 1/3.6, 0 | 1, 0 (tethys holds m/s) |
| `wind_dir` | wind_from_direction, ° | deg | 1, 0 | 1, 0 |
| `rain` | precipitation_amount, mm | mm | 1, 0 | 1, 0 |
| `soil_temp` | soil_temperature, °C | K | 1, +273.15 | 1, +273.15 |
| `soil_moisture` | soil_moisture, "mm" | m3 m-3 | 0.01, 0 | 0.01, 0 |

**G2 (Mike). The 11 datasets** (`processing_level='raw'`, owner `fenz`, `CC-BY-4.0`, `method='sensor_recording'`,
`utc_offset '+00:00'`, `spatial_resolution 'point'`). Precipitation sets `standard_name=
'lwe_thickness_of_precipitation_amount'` (as GDC); without it, envlib picks `precipitation_amount`, whose unit
is kg m-2. The other standard names come from envlib's vocabulary.

| Dataset | Variable, feature | Statistic, interval | Stations | tethys history |
|---|---|---|---|---|
| `precipitation` | precipitation, atmosphere | sum, 1h | all | as given to the seam (masked), then recomputed |
| `temperature` | temperature, atmosphere | mean, 1h | all | as given to the seam, then recomputed |
| `relative_humidity` | relative_humidity, atmosphere | mean, 1h | all | as given, then recomputed |
| `wind_speed` | wind_speed, atmosphere | mean, 1h | all | as given, then recomputed |
| `soil_temperature` | temperature, soil | mean, 1h | all | as given only (tethys has no 10-min soil) |
| `volumetric_water_content` | volumetric_water_content, soil | mean, 1h | all | as given only |
| `precipitation_10min` | precipitation, atmosphere | sum, 10min | **table** | 10-min, from each station's start |
| `temperature_10min` | temperature, atmosphere | point, 10min | all | 10-min, from 2025-06-30 |
| `relative_humidity_10min` | relative_humidity, atmosphere | point, 10min | all | 10-min, from 2025-03-11 |
| `wind_speed_10min` | wind_speed, atmosphere | point, 10min | all | 10-min, from 2025-03-11 |
| `wind_direction_10min` | wind_direction, atmosphere | point, 10min | all | 10-min, from 2025-03-12 |

- **"All"** means every live `_hv` station with data, plus the retired ones in the backfills. A 30-min logger has
  10-min points at :00 and :30 only.
- **What create stores:** stations that served data, so 197, 196 or 151 on the snapshot, not 201. The four dead
  stations join when they report.
- **Lost alarm:** the point datasets have no fit alarm. A station whose stamps drift beyond ±60 s of the grid drops
  out with a log line only (accepted with the table decision).
- **No hourly wind direction:** a linear mean of a direction is wrong.

**G3. Encoding bounds** (envlib's ruling: blunt plausibility limits, outside which a value is stored as missing).
The review found that no bound rejects a genuine reading in the data checked.

| Variable | Unit | Precision | Bounds | Why |
|---|---|---|---|---|
| precipitation | mm | 1 | 0 to 1000 | as GDC and ECan; FENZ serves 0.2 mm steps |
| temperature (air) | K | 2 | 243.0 to 323.15 (about −30 to 50 °C) | rejects the −39 °C sensor floor. 243.0 rather than 243.15, because −30.0 + 273.15 falls just under 243.15 in floating point |
| temperature (soil) | K | 2 | 263.15 to 333.15 (−10 to 60 °C) | rejects the 79.6 °C spike |
| relative_humidity | 1 | 3 | 0 to 1 | as cfdb-vars' RH |
| wind_speed | m/s | 2 | 0 to 75 | NZ's highest gust is about 70 m/s; rejects −0.65 and 92.85 |
| wind_direction | deg | 0 | 0 to 360 | integers as served |
| volumetric_water_content | m3 m-3 | 3 | 0 to 1 | as cfdb-vars' soil moisture; rejects tethys's spikes |

**G4. `stations.py`, generated once from the assessment and edited by hand afterwards (as GDC's).**
- **The identity tables:** the assessment's drafts with Mike's rulings applied:
  - `CO_LOCATED`: 14 aliases;
  - `RETIRED`: 20 refs (the draft's 21 without `karikari_hv`);
  - `EXTRA_IDS`: 11 ids under 11 refs;
  - `EARLIER_NAMES`: five refs. The review found that they match only pre-2021 chunks, so they admit no data.
- **`SLOTS['rain']`:** each station's rain interval in seconds (600, 1800 or 3600). It comes from the pull, and
  from tethys's 10-min record for retired stations and for live stations with no rain in the pull (the four dead
  ones).
- **`RAIN_10MIN`:** `{ref: {'start': ...}}` for every live or retired station whose rain fits 10 min. The starts
  come from `intervals.monthly_fit` and `propose_start` over tethys's 10-min rain, added to `assess.py`.
  - Stable stations get 2025-03-01, which the review measured.
  - A station with no 10-min history in tethys starts at its first live day.
  - `slopedown_hv` gets none (it logs at 30 min since 2025 Q3), so its 2025 Q2 10-min rain is left out.
  - Retired stations in the table make the daily run log "no longer in the site list"; that is a log line only.
- **New stations** join the hourly and point datasets automatically. For 10-min rain, the daily run logs them
  until they are added.

**G5. The run settings:**
- `SOURCE_REACH_HOURS = 24`, `UPDATE_HOURS = 21` and `LEAD_HOURS = 2` (21 = 24 − 1 − 2, so the reach clamp is
  exact);
- `DEEP_DAYS = 1`: the daily run equals the others in window (the reach clamps both to 21 h) and adds the alias
  and unit checks;
- `DEEP_UTC_HOUR = 12`, which must be a run hour;
- `HORIZON_MARGIN_HOURS = 24` and `LOCK_LEASE = 1500` (calibrated in the scratch week);
- `STOP_AFTER_FAILURES = 10`: a hung API costs up to about 16–21 min before the run stops;
- `ACCEPTED_SUFFIXES = ('hv',)`.
- **Cron:** production `25 0,6,12,18 * * *`; scratch `40 0,6,12,18 * * *`.

**G6 (Mike). The 00:00 UTC lone reading is dropped; rain is exempt.**
- **The rule:** drop a reading stamped exactly 00:00:00 UTC (the fire-weather noon, 13:00 NZDT) when the series
  has no other reading within 60 min on either side. Other readings are never dropped. The review showed that a
  general 60-min rule removes real readings at gappy loggers (28 % of `slopedown_hv`'s hourly wind) and changes
  hourly values.
- **Where:** one helper, `_drop_lone_noon`.
  - **Live:** `fetch` applies it to the whole served 24 h, before the window filter.
  - **tethys:** applied inside the 10-min read that both `_seam` and `record` use, so the seam and the readings
    agree.
  - **Not applied** to rain series, or to tethys's hourly values.
- **What stays:** a 00:00 value within 60 min of real readings is kept (9 in the review's 28-station sample).

**G7. The tethys cache for backfills** is a fresh directory per backfill session, named by `FENZ_TETHYS_CACHE`.
With it unset, `ingest.py` passes `tethys=None`, so a backfill refuses ("no tethys reader") rather than caching
into a directory named `None`. The live update never reads tethys.

**G8. Backfills always take `--end`** (toolkit 0.11.1, Mike). `backfill` and `backfill --as-given` refuse to run
without it. The runbook gives the dataset's first stamp at create, records it in the README, and treats `merged:
0` as a failure. GDC gets the same rule when it moves to 0.11.x.

### Review
**Round `fenz-step3-plan-1`** (2026-12-02; the brief, with the frozen draft 1, and the results
are in `~/git/ai-review-harness/results/fenz-step3-plan-1/`). Neither arm made an API request: both worked from
the saved pull and a slice of the tethys cache.

| Arm | Model | Executed | Network | Subagents | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: a 0.11.1 prototype, create/update/backfill with `LocalPublisher`, mutants | none | 0 | 17 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: a prototype subclass, create with and without the rule, replays, Decimal checks | none | 0 | 21 min | 0 |

**What the review changed:**

| Before (draft 1) | After (draft 2) | Why |
|---|---|---|
| Runbook batches with the default `end` | `--end` required (toolkit); the runbook records the create stamp | Later batches stored nothing, silently (both ran it) |
| `_seam` errors propagate | An unreadable 10-min record counts as none; as-given runs to the end | 3 stations would lose about 4.4 years of hourly temperature (both) |
| Lone rule: any reading with no neighbour within 60 min, rain included | 00:00:00 UTC readings only, rain exempt (Mike) | 2,021 real readings dropped, 9 % at 00:00; hourly values changed (both) |
| Rule in `record`, "before the seam" | One helper in the 10-min read used by `_seam` and `record` | A latent hole at the seam (Sonnet) |
| Rain table and `SLOTS` from the pull | Retired 10-min loggers included; dead live stations fall back to tethys | Their 10-min rain would be refused or missing (both) |
| No precipitation standard name | `lwe_thickness_of_precipitation_amount` | envlib would pick kg m-2 for an mm unit (Sonnet) |
| `m s-1`, `degree` | `m/s`, `deg` (Mike) | The WRF datasets' strings (both) |
| Air temperature lower bound 243.15 K | 243.0 K | −30.0 °C rounds just under 243.15 (both) |
| `Tethys(FENZ_TETHYS_CACHE)` | `tethys=None` when unset | It would cache into `./None` (both) |
| Checks: 201 stations; 23.7 °C → 296.85 K; mask test; recompute = single build | Per-dataset counts; a °F order test; no mask test; gates against tethys's hourly and a build without the rule; tolerance; two batches against one | Each original check could not fail (both) |
| README: recompute every hourly dataset | Soil skips it | No 10-min soil source (Sonnet) |

**Verdicts:**

| # | Finding | Arm | Verdict | How often |
|---|---|---|---|---|
| 1 | The default `end` moves after the first backfill | both | verified (read; both ran) | certain on first use |
| 2 | Three stations lose all hourly temperature | both | verified (read) | certain, 3 stations |
| 3 | The lone rule drops real data and changes hourly values | both | verified (ran `hawea_flat_hv`) | ordinary at gappy loggers |
| 4 | Retired and dead stations miss 10-min rain | both | verified (read) | certain for those stations |
| 5 | The seam is computed before the lone rule | Sonnet | accepted (read); latent | rare |
| 6 | The 201-station expectation | both | verified (snapshot counts) | certain |
| 7 | The factor/offset order mutant can't be killed | both | verified (read G1) | certain |
| 8 | The rain-mask test can't fail | Fable | verified (read) | certain |
| 9 | The precipitation standard name | Sonnet | verified (read) | certain |
| 10 | Float ties need a tolerance | Sonnet | accepted (it ran Decimal against float) | 0.57 % of wind values |
| 11 | Unit strings differ from cfdb-vars | both | verified (read) | design |
| 12 | −30.0 °C falls outside the bound | both | verified (arithmetic) | rare |
| 13 | `Tethys(None)` | both | verified (read) | uncommon |
| 14 | The soil recompute step does nothing | Sonnet | verified | harmless |
| 15 | A stuck −15.0 °C for 47 h passes (`kaiwhata_hv`, 2021) | Fable | accepted; Mike's stuck-sensor ruling | no action (QC backlog) |


### Code review `fenz-step3-code-1` (2026-12-02; Fable + Sonnet; results in `~/git/ai-review-harness/results/fenz-step3-code-1/`)

Neither arm requested the FENZ API: both worked from the saved pull and the tethys cache. Sonnet made about 6 reads
of the public tethys bucket.
- **Both arms found every stored value right:** about 120,000–140,000 created values against the raw responses, and
  10–11 million backfilled values against tethys, with none wrong.
- **They also found right:** the conversions, the tables (the drafts except `karikari_hv`), the `end` rule, and the
  Docker and swarm files.

| Arm | Model | Executed | Network | Subagents | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: create, 23-station backfills, 20+ mutants, CLI paths | none | 0 | 23 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: create, 23-station backfills, 22 mutants, fault injection | ~6 GETs to the tethys bucket | 0 | 30 min | 0 |

**What the review changed** (remedies decided with Mike):

| Before | After | Why |
|---|---|---|
| `Tethys._raw` raised `FileNotFoundError` for any non-200; `_seam` caught it and `RuntimeError` | A 404 raises `TethysMissing`; 5xx, 429 and connection failures are retried with backoff; other statuses raise `TethysUnavailable`. `_seam` falls back on `TethysMissing` only (Mike) | One transient 503, or a length or operator refusal, stored as-given values over the 10-min era permanently and silently (both; verified by reading; both ran it) |
| The noon rule judged every type but rain | It judges air temperature, RH and wind speed only (`NOON_RULE_TYPES`, Mike) | Dead vanes serve no 00:00 direction; the rule removed only real readings there (Fable; verified in the snapshot) |
| Any `--end` string accepted | An ISO date or date-time in UTC only; `create` logs each dataset's first stamp "to pass as --end" (Mike) | `20261130` parses as a year; an early end truncates silently (Sonnet) |
| `ingest.py`: a backfill without `FENZ_TETHYS_CACHE` skipped every station and exited 0 | Refused before it starts | Both |
| The version guard crashed on `0.12.0rc1` | It parses the leading `X.Y.Z` | Both |
| Descriptions said every dataset drops lone 00:00 readings | Only the six temperature, RH and wind-speed datasets say it, and only for 10-min readings | False for rain, direction and as-given hourly values (both) |
| Runbook: "`merged: 0` is a failure" | Also: `kept_existing_differs` must be 0 in the recomputed step (0 on a healthy run, 11,355 after a 503); the full list of expected skips; any other skip means a rerun from a fresh cache | `merged` counts stations (both) |
| Tests: 13 mutants | 25 mutants, all killed. New tests cover the retry, a lasting or permanent error, a refused 10-min record, direction left alone, a lone mid-record 00:00 dropped while rain is kept, two 10-min series through one adapter, the strict `--end`, the logged create stamp, `--as-given` without `--end`, and two batches against one | Six to eight survivors in the arms' runs (both) |
| The README's tethys bullet was split by the 0.11.1 insertion | Restored | Sonnet |

**Left as is:**
- **A dropped conflicting duplicate can make a real 00:00 reading lone.** It was constructed only, and none is in the
  data.
- **`RUN_UTC_HOURS`** is documentation, and is now labelled so.
- **The scratch cron** can overlap a production run on a hung API (noted in its file).
- **A handful of lone 00:00 hourly values in tethys's as-given history** (about 1 in 100,000), by G6.

## Production (2026-12-02)

- **The scratch week and the scratch backfill gate (steps 5 and 5b) were skipped** (Mike): envlib has almost no users
  yet, and the datasets were new, so an issue is fixed in place. In their stead:
  - the local checks of step 3;
  - a full-scale local dry run of the backfill driver (221 stations, 15 steps, nothing unexpected; equal to the
    reviewed manual backfill at six stations).
- **The run** (Mike ran every live write):
  - `ingest.py create` (01:08–01:13 UTC; 11 entries, owner `fenz`, dataset ids equal to the local validation);
  - `backfill.py ends` and `backfill.py run` (about 1 h, nothing unexpected);
  - `redescribe.py`;
  - the deploy of `docker-swarm.yml`.
- **What the commons holds:**
  - hourly from 2021-01-27;
  - 10-min from 2025-03-01 (one station each in RH and rain starts there; the rest from 2025-03-11);
  - 10-min temperature from 2025-06-30, and direction from 2025-03-12.
- **Descriptions** were cut to what the data is, with source detail in `PROVENANCE.md` (Mike). `redescribe.py`
  pushes config's description and attribution to the live datasets; neither is an identity field.
- **Soil moisture's unit:** FENZ confirmed it is percent (Mike); it is stored as a fraction.

**Step 4, `envlib-ingest-fenz-restricted` (Mike's intent, 2026-12-02; the plan built on it is "Step 4" below, and it went live on 2026-12-02):**
- **The stations:** NIWA's (`_nw`, owner `esnz`, Earth Sciences New Zealand) and MetService's (`_ms`), with non-open
  licences.
- **Their own envlib catalogue,** reached by an explicit URL, for Mike and his colleagues. It is separate from the
  commons, with policy `any`, so `LicenseRef-` licences register.
- **The data** goes in the owners' buckets (`niwa.toml`, and `metservice.toml`, envlib-ingest-metservice's public-read
  bucket).
- **The transfer, once a licence opens:**
  - change the licence in config and push it (`license` is not an identity field, so the dataset ids stay);
  - then `Catalogue.register_from(own catalogue, dataset_version_id, commons)` per dataset; the data does not move.
- **For the plan:**
  - the runner reads the catalogue toml's `[commons]` section from `ENVLIB_COMMONS_TOML` (hard-coded);
  - `set_policy` needs an existing catalogue;
  - the drafts for `nw` and `ms` are in `assessment/assessment.json`;
  - the open questions: `lincoln_nw` (387 m from `lincoln_2_nw`), the pre-suffix airport refs, and whether
    `niwa.toml`'s key becomes `esnz`.
- **The catalogue's location (Mike, 2026-12-02):** `envlib-restricted/catalogue`, in the `envlib` bucket beside the
  commons (`envlib-commons/catalogue`). It is a general catalogue for non-open datasets, not a FENZ one, and is read at
  `https://b2.envlib.xyz/file/envlib/envlib-restricted/catalogue`.
  - **Access:** for now, the commons credentials (Mike, 2026-12-02: the B2 account belongs to a colleague, so a
    key limited to the `envlib-restricted/` prefix waits). Its toml is `~/.envlib/restricted.toml`, section
    `[catalogue]`: `commons.toml`'s credentials with this `db_key` and `db_url`.
  - **Safeguards meanwhile:** the restricted repo refuses any catalogue key other than
    `envlib-restricted/catalogue`, before any write and in every mode. The commons' `open` policy refuses a
    `LicenseRef-` dataset at publish.
  - **Creation:** the first publish creates it (envlib treats a missing catalogue as empty; a catalogue with no
    recorded policy accepts any licence). (Superseded by plan review `fenz-step4-plan-1`: `set_policy(licenses='any')`
    records nothing, because `any` is the absence of a record, so no policy step is needed.)
  - **Toolkit change:** the runner reads catalogue credentials from `[commons]` only, so the restricted repo's plan
    adds an option to name the section.

## Step 4: filling `envlib-ingest-fenz-restricted`, with toolkit 0.11.2 (plan approved 2026-12-02)

Draft 3, approved by Mike after plan review `fenz-step4-plan-1` (Fable + Sonnet) and his decisions in the synthesis
(R2 raw with no product code; R3 `niwa.toml` stays; R5 `lincoln_nw` separate; R6 the three airport joins; R7
public-read; R10 owner-first member keys; R12 the rain mask over temperature, RH and wind; R13 the re-point refusal,
with the envlib guard as backlog; the MetService toml keeps its `[sftp]` section). The plan follows verbatim, then
the implementation record.

### Core

**Purpose:** put the FENZ API's ESNZ (`_nw`) and MetService (`_ms`) stations into envlib under their own non-open
licences, in the restricted catalogue (`envlib-restricted/catalogue`), usable like the commons by anyone given
its URL, and movable into the commons later without changing a dataset id.

**What is built:**
- **Toolkit 0.11.2:**
  - one `runner.publisher(config, local=None)` that every script uses. The catalogue key is pinned inside
    `CommonsPublisher` (`CATALOGUE` option), not only in `main`;
  - the rain rule judges an hour "down" only when temperature, RH and wind are all missing;
  - three cheap refusals: a stored dataset id that is not config's, a catalogue entry already pointing elsewhere,
    and a trailing slash no longer breaks `db_url`;
  - `LocalPublisher` creates its directory.
- **The repo:** one image, two owners chosen by `FENZ_OWNER=esnz|metservice`, each with its own catalogue setting:
  9 datasets per owner (4 hourly, 5 at 10 min; no soil), member keys `esnz-…` and `metservice-…`, FENZ's units,
  bounds and rules, and two swarm services. History: tethys's hourly values as given (mostly 2022-03 to 2025-03
  for ESNZ, to 2024-09 for MetService). The 10-min datasets start at create.
- **FENZ (live):** the new rain rule, then a fill-only rerun of the hourly rain history (you run it).

**Top risks:**
- (a) **A write to the commons.** The pin now sits where the connection is built, a repo test refuses any script
  that reads `[commons]`, the member guard pins each owner's key and public URL, and the commons' `open` policy is
  the last line.
- (b) **A later feed with the same identity** (R2: no product code) would re-point the catalogue entry. The
  toolkit now refuses that for its own writers; the envlib-level guard is backlog.
- (c) **"Restricted" means unlisted, not access-controlled** (R7, accepted).

### Context

- **Exists:** the repo (initial commit only); `~/.envlib/restricted.toml` (`[catalogue]`, commons credentials, key
  and URL checked; permissions 664, `chmod 600` it); `~/.envlib/niwa.toml` (`db_key envlib/niwa-env`, public
  `db_url`); `~/.envlib/metservice.toml` (`db_key envlib`, public-read bucket beside `point-forecasts`, an `[sftp]`
  section kept for now (Mike), and a `db_url` ending in `/`).
- **Templates:** `envlib-ingest-fenz` (config, stations, ingest, `backfill.py`, `redescribe.py`, Docker, swarm).
- **Measured** (snapshot and tethys cache, no API request; both arms reproduced them):
  - **ESNZ:** 60 `_nw` sites, 58 after 2 co-located aliases. At create: hourly rain, temperature, RH 58, wind 57;
    10-min rain 57 (`cheviot_nw` logs hourly), temperature 58, RH 58, wind and direction 57.
  - **MetService:** 57 `_ms` sites. At create every dataset has 55: `white_island_aws_ms` serves nothing,
    `ashburton_aws_ms` no rain, `south_west_cape_aws_ms` only a lone 00:00 temperature and RH (the noon rule), and
    `taupo_aws_ms` only a lone 00:00 wind.
  - **tethys:** hourly temperature, RH, wind speed and rain only; no `nw`/`ms` 10-min record. Ends 2025-03-11
    (`nw`), 2024-09-09 (`ms`). Most stations start 2022-03-10, when the API added suffixes. After the backfill
    the MetService hourly datasets have 57 stations (`white_island_aws_ms` 2023-12-20 to 2024-09-09,
    `south_west_cape_aws_ms` from 2022-03-10); the 10-min ones stay at 55.

### Decisions

**R1. Two owners, one repo, one image.** `FENZ_OWNER` (required; config refuses without it or with another
value) selects the owner's block: suffix, owner slug, licence, attribution, member toml and its pinned `db_key`
and `db_url`, the **`CATALOGUE` setting**, station tables, member keys and descriptions. Each run requests only
its own stations (site list plus about 58 requests). Crons: ESNZ `35 0,6,12,18 * * *`, MetService
`45 0,6,12,18 * * *` (FENZ :25). `SERIES` without soil, `ENCODINGS`, the run settings and the noon rule are copied
from `envlib-ingest-fenz/config.py`, with a comment naming the source: both sets meet in the commons after a
transfer, so their bounds must stay equal.

**R2 (Mike). Identity: raw, no product code**, as FENZ's. Owner `esnz` or `metservice`, `product_code None`,
`processing_level 'raw'`, `method 'sensor_recording'`, FENZ's variables, statistics and intervals, `version '1'`.
The 29 dataset ids of FENZ, ESNZ and MetService are distinct (both arms).

**R3 (Mike). ESNZ's member toml stays `~/.envlib/niwa.toml`, `db_key envlib/niwa-env`.** The owner slug is `esnz`.

**R4 (Mike; URLs to come). Licences** `LicenseRef-ESNZ-Terms` and `LicenseRef-MetService-Terms`, each with a
`license_url` you supply; attribution per owner, provisional. Until the URLs arrive, `ingest.py`, `backfill.py`
and `redescribe.py` refuse at start-up (before any request) for any non-local run.

**R5 (Mike). `lincoln_nw` is its own retired station** (2022-03-10 to 2025-03-11), not joined to `lincoln_2_nw`.

**R6 (Mike). The three airport refs join** their `_aws_ms` successors (`EXTRA_IDS` + `EARLIER_NAMES`) for
temperature, RH and wind from 2021-01-27 to 2022-03-08, then a 68 h gap. tethys holds no rain under them, so rain
starts 2022-03-10 (2023-01-11 at Wellington). `dargaville`, `ashburton_plains` and `kawerau` stay out.

**R7 (Mike). Public-read storage is acceptable.**

**R8. The catalogue pin (toolkit).** `CATALOGUE = {'env', 'toml', 'section', 'db_key'}`, per owner (R1). `db_key`
is required whenever it is set. `runner.publisher(config, local=None)` loads the catalogue and member tomls and
returns `LocalPublisher` or `CommonsPublisher`. `CommonsPublisher` takes the pinned key and refuses in its
constructor when the catalogue toml's key differs. `main` uses `publisher`. Without `CATALOGUE`, the default
(`ENVLIB_COMMONS_TOML`, `[commons]`, no pin), so GDC and FENZ run unchanged. `runner._load_toml` keeps its signature
(FENZ's scripts import it).

**R9. The member guard (repo).** `ingest.assert_member()`, in all three scripts before any connection: the member
toml's `db_key` and its public `db_url` (trailing slash ignored) must equal the owner's pinned values, and its
bucket must differ from the catalogue's. That identifies MetService's bucket too, whose key `envlib` is shared by
other tomls (`envlib.toml`, `point-forecasts.toml`).

**R10. Member keys (Mike): owner first**, as FENZ's (`fenz-…`, whose owner is FENZ): `esnz-precipitation`,
`esnz-temperature-10min`, `metservice-wind-speed` and so on. No source system in a permanent public name, and no
two owners share a working file.

**R11 (Mike). Descriptions: what the data is, never the source system.** "Hourly time-weighted mean air
temperature (K) at Earth Sciences New Zealand (ESNZ) weather stations, New Zealand. Raw data, not
quality-controlled." (MetService: "at MetService weather stations, New Zealand.") The FENZ API, tethys and the
processing are in `PROVENANCE.md` only.

**R12 (Mike). The rain rule (toolkit; FENZ too).** tethys stored 0.0 mm for hours when a station was down. The rule
now keeps a tethys rain hour when temperature, RH or wind has a value in that hour and both neighbours (`mask_by`
takes a list). Today it needs temperature, so a station whose temperature probe alone had died lost its rain:

| Station | Rain total (mm) | Dropped today | Dropped under R12 |
|---|---|---|---|
| `hanmer_forest_nw` | 3,995 | 1,314 | 13 |
| `puysegur_point_aws_ms` | 6,152 | 1,481 | 7 |
| `south_west_cape_aws_ms` | 3,329 | 697 | 5 |
| `ngaumu_forest_2_hv` (live) | 5,358 | 1,075 | 2 |
| `pudding_hill_hv` (live) | 4,351 | 543 | 18 |
| `barnhill_hv` (live) | 6,110 | 1,038 | 1,038 (no sensor reported in those hours: a known limit) |
| `tuatapere_hv` (live) | 9,237 | 506 | 381 (the 2023-09-21 outage hours stay out; a 125.2 mm hour before it is now kept, as raw) |

FENZ's whole history lost 0.56 % of its rain (5,684 of 1,022,220 mm, measured with each station's first tethys
10-min hour as its seam). A fill-only rerun of FENZ's hourly rain as-given backfill adds the recovered hours and
changes no stored value.

**R13. Same-identity re-point (toolkit; Mike).** `CommonsPublisher.create`/`update` refuse when the catalogue
already lists the dataset id with another bucket or `db_key`. `register_from` copies the same remote, so the
transfer is unaffected. The guard for every writer belongs in envlib's `_upsert_entry`: backlog (E).

**R14. The stored id (toolkit).** `update` and `backfill` (both publishers) refuse when the stored
`envlib_dataset_version_id` differs from config's, as `redescribe.py` already does.

**R15. 10-min tables.** Point datasets take every station; 10-min rain keeps the draft table (ESNZ 57, MetService
55) from 2026-11-30. No scratch mode, and no `policy.py`: a catalogue with no recorded policy accepts any licence,
and `set_policy('any')` records nothing.

### Steps

#### A. Toolkit 0.11.2 (`envlib-ingest-base`, branch `dev`)
- `runner.py`: `publisher` and the pin (R8), `_member` strips a trailing slash from `db_url`, R13, R14,
  `LocalPublisher` makes its directory.
- `fenz.py`: `mask_by` as a key or a list (R12).
- **Tests, failure-first, each with a refusing input and an `ok_` control:**
  - the pin: a `[catalogue]` toml carrying the commons key refuses, in `publisher` and in a directly constructed
    `CommonsPublisher`; a missing `db_key` refuses; no `CATALOGUE` reads `[commons]`; a stale
    `ENVLIB_COMMONS_TOML` is ignored when `CATALOGUE` is set;
  - `db_url` with and without a trailing slash give the same connection;
  - R13: an entry with the same id and another `db_key` refuses; the same remote passes;
  - R14: a stored id from another owner's file refuses `update` and `backfill`;
  - R12: a dead-temperature hour with RH or wind is kept; an hour whose neighbour has none of the three is
    dropped; a single-key `mask_by` behaves as today;
  - `--local` into a new directory.
- **Mutants:** each comparison removed, the default branch taking the option, the mask back to one key, the slash
  strip removed, the mkdir removed. The suite's runtime before and after.
- README, docstrings and changelog. You release it and the base image.

#### B. `envlib-ingest-fenz-restricted`
- `config.py` (R1, R2, R4, R8–R12, R15), `stations.py` (per-owner tables from the drafts with R5 and R6),
  `ingest.py` (`assert_toolkit` ≥ 0.11.2, `assert_member`, the licence-URL refusal, `assert_backfill_cache`,
  `make_adapter` with `ten_min` unset and the R12 mask).
- `backfill.py`: the as-given step of the four hourly datasets only, through `runner.publisher`, with `ends.json`
  and the work directory per owner (`~/data/fenz-restricted/<owner>/`), and FENZ's skip and
  `kept_existing_differs` checks.
- `redescribe.py`: FENZ's, through `runner.publisher`, extended to the licence with `envlib.set_license`.
- `test_no_commons.py` (the repo's one test): fails if any script names `[commons]`, `'commons'` as a section, or
  `ENVLIB_COMMONS_TOML`.
- `PROVENANCE.md` (the rain rule's known limits), README (commands, runbook with a per-owner `INGEST_DATA_DIR`,
  reading the catalogue with
  `Catalogue(remotes=['https://b2.envlib.xyz/file/envlib/envlib-restricted/catalogue'], include_public=True)`, and
  the transfer), `pyproject.toml` (`envlib-ingest-base[fenz]>=0.11.2`), `Dockerfile`, `docker-compose.yml` (one
  volume per owner), `docker-swarm.yml` (two services; secrets `restricted_toml`, `niwa_toml`, `metservice_toml`).

#### C. Local verification (no writes to any catalogue)
- `ingest.py check` per owner against the live API.
- `--local` create per owner, into separate directories, from one live run: dataset ids, units, bounds, station
  counts **at create** against the run's served stations, 10 stations' values against the raw responses.
- `--local` backfill per owner from a fresh tethys cache: as-given values equal tethys's hourly after conversion;
  the airport joins start 2021-01-27 for temperature, RH and wind and 2022-03-10 for rain; `lincoln_nw` is its own
  station; the hourly station counts **after the backfill** (MetService 57); R12's recovered rain at
  `hanmer_forest_nw`, `puysegur_point_aws_ms` and `south_west_cape_aws_ms` equals the table above.
- The guards with real refusing inputs (B's test, R9 with a `envlib/niwa-env` key in the `envlib` bucket, a
  MetService toml from another bucket with key `envlib`, no `FENZ_OWNER`, no licence URL) and their `ok_`
  controls; the repo test fails on a planted `[commons]` line.
- The image builds and imports.
- **FENZ:** a `--local` copy of one affected station's rain (`ngaumu_forest_2_hv`) rerun with R12: only missing
  hours are added, and no stored value changes.

#### D. Production (you run each write)
1. ESNZ: `ingest.py create` (creates the catalogue), then `backfill.py ends` and `run`.
2. MetService: the same.
3. The deploy. A read-only check after each step: entries only in the restricted catalogue, data only in each
   owner's bucket.
4. FENZ: base image 0.11.2, its config's `mask_by` list, then `backfill.py run --dataset precipitation`
   (as-given, fill-only) and a redeploy.

#### E. Records
- **OPEN_WORK (envlib-ingest-base):** the FENZ status; new backlog "envlib: refuse a catalogue entry re-pointed
  to another remote" (R13's envlib guard; it lands in envlib's tracker if you prefer).
- `planning/fenz.md` (this plan and its review), `~/.claude/CLAUDE.md` (`-fenz-restricted` filled, image-based),
  memory (the description rule: no relaying channel either). Commits on your word; source stays staged.

### The transfer later (in the README, not built)
Per owner, once a licence opens: (1) scale the owner's service to 0; (2) set the new licence in config with
`CATALOGUE` still restricted, and run `redescribe.py`; (3) `register_from(restricted URL, dataset_version_id,
commons)` per dataset, which keeps `created_at`; (4) `deregister` from the restricted catalogue; (5) set the
owner's `CATALOGUE` to the commons and redeploy. Dataset ids and data stay where they are.

### Needed from you
The two licence URLs (before the production create); `chmod 600 ~/.envlib/restricted.toml`; the 0.11.2 release
and base image.

### Verification
- Toolkit: pytest on Python 3.10–3.12 with runtimes, the failure-first tests and mutants, ruff and black on touched
  files.
- Repo: section C, each check stating what it ran and what it compared.
- Not verified by this plan: the first live publish creating the catalogue (checked read-only afterwards), B2's
  handling of `//` (the toolkit removes it), the transfer, the owners' terms.

### Review

**Round `fenz-step4-plan-1`** (2026-12-02; the brief, with the frozen draft 2, and the results in
`~/git/ai-review-harness/results/fenz-step4-plan-1/`). Neither arm made an API request: both used the saved
snapshot and a tethys cache slice of every `nw`/`ms` station, and a local moto S3 for the catalogue experiments.

| Arm | Model | Executed | Subagents | Commands | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: prototypes of 0.11.2 and the repo, creates, backfills, guards, transfer, same-identity feed | 0 | 44 | 17 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: the same, plus the template scripts verbatim, the trailing slash, the shared work directory | 0 | 88 | 29 min | 0 |

**What the review changed:**

| Before (draft 2) | After (draft 3) | Why |
|---|---|---|
| The pin in `main` only | Pinned in `CommonsPublisher`, one `runner.publisher`, a repo test | A copied FENZ script reached the commons when its policy was absent (Sonnet ran it) |
| One `CATALOGUE` | Per owner | The first one-owner transfer breaks the other owner's runs (both) |
| Transfer: config, redescribe, register, deregister, redeploy | Stop the cron, relicense in place, register, deregister, redeploy | Both catalogues listed the datasets, and the old cron re-created them (both ran it) |
| Rain kept where tethys holds a temperature | Temperature, RH or wind (Mike); FENZ rerun | Real rain lost at dead-temperature stations, live FENZ included (both; measured) |
| `db_url` used as given | Trailing slash removed | `metservice.toml` ends in `/`: create would push and then fail (Sonnet; verified) |
| Member guard: key and bucket | Key and public `db_url` per owner | MetService's key `envlib` is shared by other tomls (both; verified) |
| No same-identity guard | Toolkit refusal; envlib guard backlog (Mike) | A same-identity feed silently re-points the entry (both ran it) |
| Member keys `fenz-<variable>` | `esnz-…`, `metservice-…` (Mike) | Source system in a permanent name; shared working files (both) |
| — | Stored-id refusal in `update`/`backfill` | Two owners in one file went unnoticed (Fable ran it) |
| Licence URL `None` refused at build | Refused at start-up | 59 requests first (both) |
| `policy.py --set-any` | Dropped | It records nothing (both; verified) |
| Checks: commons toml refusal, bucket refusal, counts, airport dates | Fixtures that reach the comparison; counts at create and after backfill; rain dates | Each original check passed vacuously or was false (both) |

**Verdicts:**

| # | Finding | Arm | Verdict | How often |
|---|---|---|---|---|
| 1 | Scripts bypass the pin | both | verified (read) | uncommon |
| 2 | One `CATALOGUE` for two owners | both | verified | certain at a one-owner transfer |
| 3 | Transfer order | both | accepted (both ran it) | every transfer |
| 4 | Rain mask loses real rain | both | verified (ran) | certain |
| 5 | Trailing slash in `metservice.toml` | Sonnet | verified (toml checked) | certain for MetService |
| 6 | Thin MetService member guard | both | verified (two other tomls share `envlib`) | rare |
| 7 | Same-identity re-point | both | verified (read `_upsert_entry`) | uncommon |
| 8 | Shared working files | both | verified (read) | likely in D |
| 9 | Licence URL refused late | both | accepted | until the URLs arrive |
| 10 | `set_policy('any')` records nothing | both | verified (read) | — |
| 11 | Vacuous or false checks | both | verified | — |
| 12 | No stored-id check | Fable | verified (read) | rare |

**Next review:** I'd nominate a **code review after step A** (Fable alone, or Fable + Sonnet). Its triggers: the
pin and the refusals are the correctness gate, and one author writes them and their tests. It gets its own go.

### Implementation (2026-12-02, uncommitted)

**Toolkit 0.11.2** (`envlib-ingest-base`, `dev`):
- `runner.py`: `CataloguePinError`, `load_catalogue(config)`, `publisher(config, local=None)` (used by `main`),
  `CommonsPublisher(..., catalogue_db_key=None)` refusing another key in its constructor and keeping the pin,
  `_assert_not_repointed` in `create` and `update`, `_assert_stored_id` in both publishers' `update` (the remote
  one through `tsortho.update_and_publish(check_attrs=...)`), the member `db_url`'s trailing slash stripped, and
  `LocalPublisher` creating its directory.
- `fenz.py`: `mask_by` as a key or a list (an hour is kept when any listed series reported in it and both
  neighbours).
- Tests: `tests/test_runner_catalogue.py` (19) and two in `tests/test_fenz.py`; two test fakes adapted
  (`LocalPublisher` now makes its directory; a fake `CommonsPublisher` takes keywords). 510 -> 531 tests, 22.1 s ->
  22.2 s on Python 3.12; all pass on 3.10 and 3.11.
- Mutants (copies restored, bytecode off): 21 of 21 killed (the pin in `load_catalogue` and in the constructor, the
  default branch, the pin not passed (M3b survived first: the publisher now keeps `catalogue_db_key` and the test
  requires it; re-mutated, killed), a missing `db_key`, the mask to one key, an intersection, no neighbours, the
  slash strip, the mkdir, the re-point comparison (removed, bucket only, not in update, not in create), the
  stored-id comparison, `check_attrs` never called or called after the merge, both publishers' stored-id call, and
  `main` building its own commons publisher).
- Against the live commons (read-only): FENZ's 11 config ids are all listed, the re-point check passes for each,
  and it refuses a wrong member key.

**`envlib-ingest-fenz-restricted`:** `config.py`, `stations.py` (generated from the drafts, then R5 and R6),
`ingest.py` (`preflight`: toolkit >= 0.11.2, the licence URL, the tethys cache, `assert_member`), `backfill.py`,
`redescribe.py` (with `envlib.set_license`), `test_no_commons.py`, `PROVENANCE.md`, the README (reading, runbook,
transfer), `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `docker-swarm.yml`. Not locked: 0.11.2 is not on
PyPI yet.

**`envlib-ingest-fenz`:** `config.py`'s rain `mask_by` list; the 0.11.2 floor in `ingest.py`, `pyproject.toml` and
the `Dockerfile`; image tag `0.2`; PROVENANCE (the rule, the 0.56 % and its rerun, `barnhill_hv` and
`tuatapere_hv` as known limits).

**Local verification (section C):**
- `ingest.py check` per owner (live): ESNZ 58 stations (10-min rain 57, `cheviot_nw` out), MetService 57 (10-min
  rain 55).
- `--local` create per owner from one live run each, the raw documents recorded: units, bounds, standard names,
  owner and licence right in all 18 datasets; every 10-min point value equal to the raw value converted (7,085 to
  7,457 per dataset, 0 mismatched); hourly rain equal to the sum of its six 10-min slots (1,178 and 1,149 hours, 0
  mismatched); station counts equal to what the run served (MetService's single-reading station is dropped by the
  noon rule). The comparison fails when the unit offset is dropped from it (7,457 of 7,457 mismatched).
- `--local` backfill per owner from the tethys slice, offline: every stored history value equal to tethys read
  independently and converted (1.1 to 1.5 million per dataset, 0 mismatched), no live-era value changed;
  `lincoln_nw` its own station from 2022-03-10, `lincoln_2_nw` with no history; the airports from 2021-01-27 for
  temperature, RH and wind and from 2022-03-10 (Wellington 2023-01-11) for rain; MetService's hourly datasets at
  57 stations after the backfill. Rain under R12: `hanmer_forest_nw` 3,982.8 of 3,995.4 mm, `puysegur_point_aws_ms`
  6,144.5 of 6,151.8, `south_west_cape_aws_ms` 3,324.1 of 3,329.4 (the plan's table). The comparison fails under
  the old temperature-only rule (12,470 mismatched).
- The guards (functions called directly): the real `niwa.toml` and `metservice.toml` (trailing slash) pass; an ESNZ
  toml in the `envlib` bucket, a MetService-keyed toml of another bucket and `fenz.toml` refuse; a `[catalogue]`
  toml with the commons key refuses (the pin); a missing licence URL refuses `create`, `update` and `backfill`, not
  `check` or `--local`; `test_no_commons.py` passes and fails on a planted commons read.
- FENZ: `ngaumu_forest_2_hv` created locally (one API request), rain backfilled under the old rule, then rerun under
  R12: 9,768 hours (1,072.8 mm) added, 0 of 24,862 stored hours changed, `kept_existing_differs` 0.

**Not verified then:** the images (they need base image 0.11.2), the locks, the first live publish creating the
restricted catalogue, the transfer, and the owners' terms. The first three were verified on 2026-12-03 ("Step 4
production" below); the transfer and the owners' terms remain.


### Code review `fenz-step4-code-1` (2026-12-02; Fable + Sonnet; results in `~/git/ai-review-harness/results/fenz-step4-code-1/`)

Neither arm made an API request: both used the 2026-12-01 snapshot, the raw `_nw`/`_ms` documents of the local
creates (2026-12-02) and the tethys slice, with a local moto S3 for the catalogue paths.

| Arm | Model | Executed | Subagents | Commands | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: moto creates/updates/transfer, an independent tethys decoder, 10 extra mutants | 0 | 65 | 45 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: the repo's scripts as `__main__` on moto, the transfer, 15 extra mutants | 0 | 107 | 49 min | 0 |

Both: no path reaches the commons; the creates match the raw documents and the backfills match tethys decoded
independently (0 mismatches); `stations.py` equals the drafts plus R5 and R6; FENZ's 0.11.1 datasets update under
0.11.2 without a false refusal.

| # | Finding | Arms | Verdict | How often | Remedy (Mike) |
|---|---|---|---|---|---|
| 1 | `--local ""` skipped the repo's guards and published for real (data into a wrong bucket on moto) | both | verified (read) | rare | fixed: refused in `runner.publisher`, `main` and `preflight` |
| 2 | A start-up refusal exited before Sentry: a broken cron was silent | Fable | verified (read; and by an accidental live run, below) | rare, silent | fixed: `runner.main(..., preflight=)` runs the guards after Sentry and reports a refusal |
| 3 | The licence guard demanded a URL of an open licence: the transfer could not run | both | verified (read) | every transfer | fixed: `LicenseRef-` only |
| 4 | The repo test failed at transfer step 5; deleting `CATALOGUE` left it green | both | verified (read) | first transfer | fixed: config judged by a per-owner pin test (`TRANSFERRED` at a transfer) |
| 5 | The stored-id check validates config's vocabulary: an envlib release dropping a term stops every update | both | verified (read) | rare, loud | **documented limit** (runner docstring, README) |
| 6 | `assert_member` did not tie the bucket to the pinned URL | both | verified (read) | very rare | fixed |
| 7 | 17 of 25 extra mutants survived; the restricted guards had no tests | both | accepted (ran) | — | fixed: tests for each; 40 of 40 toolkit and 17 of 17 restricted mutants killed |
| 8 | `verify_create.py` compared no values for 4 of 9 datasets | Fable | verified (read) | — | **not redone**: both arms compared all 18 datasets against the raw documents (0 mismatched) |
| 9 | `mask_by: []` silently disabled the rain mask | both | verified (read) | rare | fixed: refused in `FenzAdapter` |
| 10 | Stale catalogue cache read by the re-point check | Sonnet | accepted (ran) | very rare | README note |
| 11 | `redescribe.py` skipped the re-point check; PROVENANCE said "restored"; a numpy deprecation; the rerun's recomputed step; guards read `argv[:1]` | both | verified (read) | — | fixed or documented (the guards now read the parsed arguments) |
| 12 | `taupo_aws_ms` tethys RH starts 2021-01-27, 14 months before its other series | Sonnet | accepted | — | kept (same station id and writer) |

**After the fixes:** toolkit 547 tests pass on Python 3.10–3.12 (22.2 s); the restricted repo's 19 tests pass; ruff
and black clean on touched files. `ingest.py check` per owner through the new hook: ESNZ 58, MetService 57.

**An accidental live Sentry event (2026-12-02):** while confirming the licence refusal, I ran
`FENZ_OWNER=esnz ingest.py update` with the real `niwa.toml`. It refused before any request ("no license_url for
LicenseRef-ESNZ-Terms") and, by fix 2, sent one event to the Sentry project in `niwa.toml`. Nothing was written.

### ESNZ goes ahead while consent is sought (Mike, 2026-12-03)

ESNZ's DataHub Non-Commercial Use Licence (now `config.OWNERS['esnz']['license_url']`) bars making the data available
for download to third parties without written consent. Mike will ask ESNZ about distribution to colleagues, but runs
the ESNZ datasets meanwhile: the API serves only 24 hours, so waiting would leave a permanent gap, and a reply may
take a long time. MetService also stays in the restricted catalogue (its Open Access tier may not cover these
stations).

### Step 4 production (2026-12-02/03; Mike ran every write)

- **Released:** toolkit 0.11.2 on PyPI (its wheel's 12 modules equal the reviewed working tree, built before commit)
  and base image `0.11.2` (Python 3.12.13, envlib 0.2.0, cfdb 0.12.1, ebooklet 0.13.2, numpy 2.5.5). Both FENZ repos
  locked on 0.11.2; the restricted repo's 19 tests pass in its own environment. Images `envlib-ingest-fenz:0.2` and
  `envlib-ingest-fenz-restricted:0.1` built; `check` inside them: 201, 58 and 57 stations.
- **The licences** (Mike, 2026-12-03): ESNZ's DataHub Non-Commercial Use Licence (v1.5, November 2025) and
  MetService's data access policy, in `config.OWNERS`. ESNZ runs while Mike asks ESNZ about distribution
  ("ESNZ goes ahead while consent is sought").
- **Mike ran:** the image pushes; ESNZ's and MetService's `create` (19:30–19:38 UTC) and `backfill.py ends` and `run`
  (19:47–19:58 UTC); the swarm deploy of both crons; FENZ's rain repair and its redeploy on image `0.2`.
- **Checked read-only (2026-12-02 20:36 UTC):**
  - the restricted catalogue: 18 entries (ESNZ 9 in `niwa-env`, MetService 9 in `metservice`), no recorded policy
    (any licence); the commons: none of theirs, policy `open`, FENZ's 11 entries;
  - spans: hourly 2021-01-27 to now (ESNZ 59 stations, MetService 57); 10-min from 2026-12-01T22:00 (ESNZ 57–58,
    MetService 55–56); both `ends.json` at 2026-12-01T22:00;
  - values equal the local checks: `hanmer_forest_nw` history rain 3,982.8 mm; Christchurch and Chatham Island
    temperature from 2021-01-27T08; Wellington rain from 2023-01-11T05; `lincoln_nw` 25,091 hours; `lincoln_2_nw` 21
    live hours; `white_island_aws_ms` 6,045 hours to 2024-09-09;
  - FENZ's rain repair: `ngaumu_forest_2_hv`'s 34,609 history hours equal the local before/after file (0 missing, 0
    differing, 3,890.0 mm). The catalogue entry's `modified_at` did not move (fill-only, inside the axis);
  - FENZ's datasets advanced at the 18:25 UTC run.
- **Still to confirm:** the first scheduled runs after the deploy (FENZ 00:25, ESNZ 00:35, MetService 00:45 UTC).

## Pre-2021 history: the 2021 archive assessment (2026-12-03, read-only)

For the OPEN_WORK item "FENZ: history before 2021 from FENZ's own 2021 archive". FENZ's dump of 2021-05-10
(`~/data/fenz-data/2021-05-10`) was read file by file. No FENZ API request and no catalogue write was made. The
commons datasets and tethys's public bucket were read. The scripts and their outputs are kept in
`envlib-ingest-fenz/assessment/archive-2021/assessment/` (`convert.py`, `scan.py`, `mapping.py`, `phase.py`, `overlap.py`).

**What the dump is.** Its `index.json` names 870 files, all present. That is 130 stations × five variables (air
temperature, RH, wind speed, wind direction and rain), plus soil temperature and moisture at 110 stations. The two
soil files of `CLIDB_39776` are empty. Each file holds one CliDB product (`status` OK, none disabled), and every
product ends 2021-05-05T12:00Z. 19 stations start in 1996 (the earliest 1996-02-12), 54 in 2017, and soil from
2018-04. The fields `_value_1`, `minusError`, `plusError` and `productID` are always null. Every stamp is UTC
(`+00:00`). `~/data/fenz-data/refenzdata` (2023) holds the station metadata and a 12-hour sample of the same 130
stations, and adds no history.

**The answers to the item's questions.**
- **Flags.** `dataFlags`/`QAFlags` take three forms besides the ordinary `68`/null:
  - `73`/`5` occurs only at exactly 00:00 UTC (noon NZST), on about 120 stations, for temperature, RH and wind speed
    (about 20,500 readings each; none on rain). 68 % of them stand alone, and whole months consist of them (437
    station-months of temperature). Their values vary realistically, so they are not the dead-sensor pattern. Where
    logger readings surround them they differ from those readings by a median 1.55 °C (ordinary readings: 0.10 °C),
    so they are a separate daily noon observation, not a logger reading.
  - `68`/`2` marks suspect values. In temperature (15,729) and RH (23,575) the median is close to its neighbours,
    with a heavy tail (17 °C and 49 % at the 99th percentile). In rain all 260 are spikes (median 99.6 mm in one slot,
    22,398 mm in total). One of them, 63 mm at `bucklands_hv` 2021-04-13T02:00, is also in the live commons hourly
    rain, because the API served it unflagged and tethys stored it.
  - `68`/`1` (rain, 7) and null/`7` (RH 3, wind speed 73, all at 00:00) are rare.
- **Gaps are empty in the dump.** No station holds every hour of its span. Hourly coverage is a median 99.5 %
  (p10 93 %), and the longest gaps reach 92 days (711 days for wind direction and rain). Rain is not zero-filled
  when a station is down: rain readings in hours when no temperature, RH or wind reading exists come to 8,739 readings
  and 24.8 mm in all, almost all zeros.
- **Timestamps.** The dump's stamps follow one convention across every sampling era, and it is the API's:
  - the summer (DJF) diurnal temperature peak, from logger readings on the hour, moves a median −2.6 min between a
    station's hourly era and its 10-/30-min era (41 stations; p10 −16, p90 +6 min);
  - the dump's peak (DJF 2019–2021) and the commons' raw 10-min record (DJF 2026) differ by a median −2.6 min
    (95 stations; p10 −16, p90 +6). The peak is at about 14:15 NZST;
  - the dump resampled by the toolkit matches the stored hourly values (tethys's, 2021-01-27 to 2021-05-05) at lag 0:
    temperature at 113 of 123 stations, RH 112 of 124, wind speed 112 of 124 and rain 122 of 123. The others are
    30-min loggers, where lag 0 and lag 1 fit almost equally: there the stored hourly values sit about half an hour
    from the toolkit's convention.
- **The tethys problems came from the import** (`tethys-extraction-fenz/backload/2021-05-10/backload.py`, through
  `tethys_utils` `discrete_resample` with `closed='right'`), verified at Snowdon (`snowdon_b_hv`):
  - tethys's pre-2021 temperature holds all 189,552 hours of its span. The dump lacks 913 of them in 2016 (January
    2016 has only noon readings), and tethys holds straight lines between those noons (12.0 to 17.6 °C at +0.24 °C an
    hour on 2016-01-10). tethys's pre-2021 rain hours equal the dump's exactly;
  - tethys's hourly-era values are labelled 1 h early against the toolkit's resampling of the dump (MSD 0.001 at lag
    −1 in 2005, 2010 and 2016), and its 10-min-era values are not (best lag −0.15 h in 2019 and 2020). That is the
    ~1 h jump seen at the era change.
- **Sampling eras.** Of the 130 temperature records, 75 are 10-min throughout, 8 are 30-min throughout, and most of the
  rest are hourly and then 10-min (or 30-min). The change came in 2012–2018 (2017 for 54 stations). Hourly-era rain is
  an hourly total ("within the past hour"; 0.1 mm steps in 19,499 of its 519,135 positive readings); 10-min rain is
  in 0.2 mm steps.
- **Stations.** All 130 CliDB ids appear in the 2026 API site list by `externalId`:
  - 112 carry a live `_hv` ref;
  - 18 carry no id in the list (retired). 17 of them are at the coordinates of a `stations.RETIRED` ref (0 m). The
    18th is "Ashburton Plains 2 Raws" (`CLIDB_42725`, 171.62430 E 43.74333 S, 2017-03-29 to 2021-05-05), which has no
    ref in tethys or the commons;
  - 9 live refs now stand elsewhere: `herbert_hv` 173 m and `onamalutu_hv` 224 m (both in `stations.EXTRA_IDS`), and
    7 moves of 1 km or more: `koromiko_hv` 1.18 km, `belmont_hv` 2.75 km, `butchers_dam_hv` 3.0 km, `nelson_creek_hv`
    4.9 km, `barnhill_hv` 5.6 km, `tanner_road_hv` 17.7 km and `naseby_forest_hv` 44 km. Under the rule for tethys's
    relocated refs, their old-location history is left out;
  - 92 of the commons' 221 stations have no file in the dump, and no file lies within 3 km of any of them. 33 of
    those carry CliDB numbers in the dump's own range (39729–43211), so the dump does not cover every station FENZ ran
    in 2021.
- **Units and ranges.** Temperature °C, RH %, rain mm, soil temperature °C and soil moisture % (the stored values
  match after ÷100). **Wind speed is m/s in the dump** (the API serves kph): against the stored values the m/s reading
  gives a median difference of 0.095 m/s, and the kph reading 1.84. Every logger reading lies inside the commons'
  encoding bounds after conversion. The extremes (−35 and 49 °C) are flagged readings. RH is 0 in 2,114 logger
  readings, and soil moisture sits at 1.0 % in 504.
- **Order and stamps.** Files are sorted. About 100 stamps per variable are duplicated, most with different values
  (22–23 per variable pair a `73`/`5` noon reading with a logger reading). About 6,700 stamps per variable lie off
  the 10-min grid, most a minute early (:59, :29), and some at :15, :25 and :45.
- **Against the stored data (2021-01-27 to 2021-05-05).** The dump and the stored hourly values agree where both
  exist: rain equal hour for hour (median and p95 difference 0; totals equal once flagged readings are included),
  temperature within a median 0.11 K, RH 0.003, wind speed 0.095 m/s, soil temperature 0.025 K and soil moisture 0.
  The stored data holds 1,780 temperature hours (0.6 %) and 3,483 wind-speed hours (1.2 %) for which the dump has no
  reading, and about half of them are exact straight lines (`rai_valley_hv` 718 h, `hautu_hv` 299 h). That is
  tethys's interpolation in the live record, and it is small: runs of 6 h or more of exactly linear hourly
  temperature are 0.02–0.04 % of stored hours a year in 2021–2025, against 0.01 % in 2026.

**Mike's rulings (2026-12-03):**
- **Noon observations are dropped:** every `73`/`5` reading, removed before deduplication (so a logger reading at
  the same stamp survives), and every lone 00:00 UTC reading by the existing noon rule (no other logger reading
  within 60 min, judged after the `73`/`5` readings are removed). Ordinary 00:00 logger readings stay (temperature:
  440,099 kept, 20,869 `73`/`5` and 6,028 lone readings dropped).
- **`QAFlags` 2 values are stored as missing** (no quality-code variable), with their counts in PROVENANCE. Mike
  asked about a NEMS flag; it was not chosen because the live datasets have no quality-code plane (declared at
  build), only the archive's values would carry codes, and the mapping of FENZ's undocumented flags would be an
  inference.
- **The archive goes into both the hourly and the 10-min datasets.** Mike hopes for a later dump from FENZ to fill
  the 10-min gap from 2021-05 to 2025-06.
- **The overlap is fill-only:** the stored values agree within tolerance, so only missing values are added.
- **Moved stations:** the five moved sites (`barnhill_hv`, `butchers_dam_hv`, `belmont_hv`, `nelson_creek_hv`,
  `naseby_forest_hv`) keep their own rows at the old coordinates, with the archive and tethys's old-site record from
  2021-01-27 to the move in 2023-03 (this reverses step 3's ruling for them); `koromiko_hv` and `tanner_road_hv` join
  their existing rows (the overlap shows the same instrument; their CliDB coordinates disagree with the API's); Ashburton
  Plains 2 (`CLIDB_42725`) becomes the retired station `ashburton_plains_2_hv`.

**A cfdb finding on the way.** Slicing a variable with numpy-integer bounds (`v[:, np.int64(10):np.int64(20)]`)
returns the whole axis silently. Plain `int` bounds work. Reproduced locally on cfdb 0.12.1.

## The archive backfill (plan approved 2026-12-03)

*Draft 2 (2026-12-03), for the OPEN_WORK item "FENZ: history before 2021 from FENZ's own 2021 archive"
(`envlib-ingest-base`). It follows plan review `fenz-archive-plan-1` (Fable + Sonnet) and Mike's rulings in the
synthesis. The reviewed draft 1 is kept verbatim in the round's brief
(`~/git/ai-review-harness/results/fenz-archive-plan-1/<arm>.brief.md`), and the review record
is at the end. The assessment and the earlier rulings are in `planning/fenz.md`, "Pre-2021 history: the 2021 archive
assessment".*

### Core

**Purpose:** backfill FENZ's 11 live commons datasets from FENZ's 2021 archive (130 stations, 1996-02-12 to
2021-05-05), so they reach back to 1996 instead of 2021-01-27.

**Mechanism:** a new archive adapter in the toolkit returns each station's raw readings, as the tethys 10-min reader
does. The existing `runner.backfill` turns them into each dataset's values and merges them fill-only, so nothing
stored changes. tethys plays no part, except that the stored values the gate compares against came from it.
- **Readings kept:** the ordinary flag only (`dataFlags` 68, no `QAFlags`); then snapping, deduplication and the
  lone-00:00 noon rule. Wind speed is m/s in the archive.
- **Where it goes:** the hourly datasets up to 2021-01-27, and the 10-min datasets up to the archive's end. The five
  moved stations get rows at their old sites, from the archive only. Ashburton Plains 2 becomes
  `ashburton_plains_2_hv`.
- **The gate:** before a station is written, its identity is checked twice, and nothing writes a station that fails.
  - Its CliDB coordinates must equal the row it goes to, apart from a reviewed list.
  - Its rain must equal the stored rain hour for hour over 2021-01-27 to 2021-05-05.

**Top risks:**
- (a) **A station written into the wrong row.** It is caught by the gate and by checks on every merge report.
- (b) **Irreversible writes to 11 public datasets.** They are fill-only, every check runs locally first on copies
  of the live datasets, and Mike runs each write.

### Context

- **The archive:** `~/data/fenz-data/2021-05-10` (870 files, `index.json`; one CliDB product per file).
- **The assessment:** gaps are empty; stamps follow the API's convention in every era; wind speed is m/s; all 130
  CliDB ids map by `externalId`; over 2021-01-27 to 2021-05-05 the archive holds no hour the stored datasets lack
  (except wind at `crofoot_hv`, whose stored record disagrees).
- **The machinery to reuse:**
  - `runner.backfill`: raw readings → `dataset_values` → `_merge_history` with `allow_prepend=True` and
    `fill_only=True`;
  - `fenz._snap`, `fenz._dedupe`, `fenz._drop_lone_noon`, `fenz._convert`, `NOON_RULE_TYPES`;
  - `envlib-ingest-fenz/backfill.py`: batches, skip checks.
  - `cfdb` `Coordinate.prepend` moves the axis origin, so no stored chunk is rewritten. Both arms confirmed that only
    the coordinate chunks change.
- **Mike's rulings:**
  - **2026-12-03, at the assessment:** drop the noon observations and the `QAFlags` 2 values, with no quality-code
    plane; the archive goes into the hourly and the 10-min datasets; the five moved sites keep their own rows;
    `koromiko_hv` and `tanner_road_hv` join their existing rows; Ashburton Plains 2 becomes `ashburton_plains_2_hv`.
  - **At the synthesis:**
    - the former sites take the archive only, with no tethys old-site record;
    - no overlap pass for rows that already hold values;
    - the first rain reading after an outage stays as the live path treats it, documented as a known limit.

### Decisions

**A1. Toolkit: `fenz.FenzArchiveAdapter(archive_dir, series, *, ids, stations, retired, files)`.** It holds no
identity logic: the repo's tables decide every mapping.
- **Inputs:**
  - `ids`: `{ref: CliDB id}`. `stations()` and `retired_stations()` return what the repo passes.
  - `files`: `{series key: (folder, measurement)}`, a literal table, because FENZ's names are irregular (for
    example `CLiDB precipitation_amout` holds `CliDB precipitation_amount+<id>.json`).
- **Reading:** `record(key, ref, start, end)` reads one file and caches the parsed arrays for the current station only.
- **The order of the rules** (Sonnet showed only these two orders change real results, and the tests pin both):
  1. keep only `dataFlags` 68 with null `QAFlags`. This drops `73`/`5`, `68`/`2`, `68`/`1` and null/`7`;
  2. convert (`archive_factor`/`archive_offset` per series, else the API's);
  3. `_snap` (stamps more than 60 s off the grid are dropped and logged);
  4. `_dedupe` (conflicting copies dropped);
  5. `_drop_lone_noon` for `NOON_RULE_TYPES`;
  6. the window.
  - The quality codes are NaN.
  - Because the flag filter runs first, a logger reading sharing 00:00 with a noon observation survives, and loneness
    is judged on logger readings.
- **Missing data:** a ref with no file, or an empty file, returns an empty record.

**A2. Rain slots.** The archive's hourly rain datasets take no slot: the adapter's config view sets no `SLOTS` entry
for the hourly datasets.
- Under today's 600 s slots the toolkit loses whole hours at era seams and in 30-min eras. Both arms measured it: 636
  hours (119.6 mm) at 8 stations, against 58 hours (22.2 mm) with no slot. No value was stored wrong either way.
- The 10-min rain dataset keeps `SLOTS` (600 s), as live.
- Hourly and 30-min totals never enter it: both arms found 0 in about 2.1 M outputs, `lower_wairau_hv`'s
  600/3600/600 eras included.

**A3. The 10-min rain table (`stations.RAIN_10MIN`).**
- **Table stations:** for archive stations already in the table, `start` moves back to the first month of their
  archive 10-min era, generated from the scan and reviewed. Both arms found no table station whose start is after
  2025-03-01 and which has an archive 10-min era, so no start moves forward.
- **Retired stations:** retired archive stations with a 10-min rain era join the table with that start. The deep run
  then logs them as "station table refs no longer usable", as it already does for `hokitika_hv`.
- **Left out:** `alfredton_south_hv` (10-min in the archive, 30-min now), as a known limit.

**A4. Identity tables (`envlib-ingest-fenz/stations.py`).**
- `ARCHIVE_IDS`: `{ref: CliDB id}` for the 124 stations that join existing rows: 107 live and 17 retired. That is the
  129 mapped stations minus the five former sites.
- `FORMER_SITES`: `{ref: {'clidb', 'lon', 'lat', 'name'}}` for `barnhill_hv`, `butchers_dam_hv`, `belmont_hv`,
  `nelson_creek_hv` and `naseby_forest_hv`. The coordinates are the archive's (`refenzdata`), and the name is the live
  station's.
- `ARCHIVE_ONLY`: `ashburton_plains_2_hv` at (171.624298, −43.743328), "Ashburton Plains 2".
- **Disjointness:** `ARCHIVE_IDS`, `FORMER_SITES` and `ARCHIVE_ONLY` are disjoint, asserted at import. The run builds
  its adapters only from these tables, never from the full mapping.
- `config.ARCHIVE_FILES`: the literal folder and measurement names per series. `archive_factor` 1.0 for wind speed.

**A5. The former sites.** A second `FenzArchiveAdapter` with `stations=FORMER_SITES` and no retired stations. They get
new rows at their old coordinates. Their live rows get nothing, and a check confirms it.

**A6. The gate (`archive.py precheck`, read-only; `run` calls it itself and writes only the stations it passes).**
- **Coordinates:** each station's CliDB coordinates (`refenzdata` by `externalId`) are compared with the coordinates
  of the row it would be written to:
  - 0 m is required, except for the reviewed list (`haurangi_hv` 3 m, `herbert_hv` 173 m, `onamalutu_hv` 224 m,
    `koromiko_hv` 1,180 m, `tanner_road_hv` 17.7 km);
  - the station id the adapter would write must be an existing row of that ref in that dataset, or a new row the
    plan expects: the five former sites, `ashburton_plains_2_hv`, and retired stations with no row in a 10-min
    dataset.
- **Data:** over 2021-01-27 to 2021-05-05, against the stored values.
  - **Rain:** the hours differing by more than 0.05 mm must be 0. The `bucklands_hv` hour 2021-04-13T02 is excused,
    by that hour alone. Healthy stations show 0; a 1 h shift shows 91–234; double units show 68–192.
  - **Temperature:** lag 0 must fit at least 1.5× better than ±1 h, apart from the named 30-min loggers. Unit errors
    are caught by medians.
  - **Others:** wind speed, RH and soil are checked by median difference against bounds calibrated from the
    assessment.
  - Every bound must first fail on a planted 1 h shift and a planted unit error.
- **Who it covers:** the five former sites and `ashburton_plains_2_hv` have no stored values, so only the coordinate
  check covers them.
- **Failures:** a failure of the coordinate check or the rain check excludes the station from every dataset. A
  failure in another series excludes the station from that series' datasets. `crofoot_hv` wind is the one expected
  case, and the precheck names it for Mike.

**A7. `archive.py run` and `former`** (`--local DIR`, `--dataset`, `--batch`).
- **Ends:**
  - hourly datasets end 2021-01-27T00:00 for stations with stored rows, and at the archive's end for the new rows (the
    five former sites, `ashburton_plains_2_hv`);
  - the 10-min datasets end at the archive's end, because nothing is stored before 2025-06-30.
- **After every batch:** `new_rows_for_existing_refs` must be 0, and `new_stations` must equal the expected count for
  that batch (in `former` and for `ashburton_plains_2_hv`: exactly one new row per ref per dataset, the first time).
- **Skips:** the expected skips are derived exactly: the 89 live stations with no archive file, and `CLIDB_39776`'s
  empty soil files. Any other "empty record" stops the run.
- **Reruns:** "exactly the expected state per dataset" replaces "must not exist yet", so a rerun after a partial run
  is safe.
- **The five live rows:** after the run they must hold nothing before their first stored stamp (2023-03-26T05, and
  2023-03-20T13 for `nelson_creek_hv`).

**A8. What stays as it is.**
- **No rain mask on the archive:** it does not zero-fill outages.
- **No quality-code plane.**
- **The stored values from 2021-01-27 on are untouched**, including the QA-2 readings the API passed on (rain 1,
  temperature 34, RH 74, wind 7).
- **The first rain reading after an outage** is treated as on the live path (Mike).

### Steps

#### A. Toolkit 0.11.3 (`envlib-ingest-base`, branch `dev`)
- `fenz.FenzArchiveAdapter` (A1).
- **Tests, failure-first, each with an `ok_` control,** from small files in the archive's exact format:
  - every flag form;
  - a noon observation and a logger reading at one stamp (the logger one survives);
  - a lone 00:00 logger reading next to a QA-2 reading (dropped);
  - wind m/s against kph;
  - :59 snapped and :15 dropped;
  - conflicting duplicates;
  - a missing file and an empty file;
  - a ref outside `ids`.
- **Real-data rain cases through `runner.dataset_values` with no slot:** an hourly→10-min seam; a 30-min era with a
  stray reading (`rai_valley_hv`'s 2014-06-18 pattern); an hourly→30-min seam. Each stored hour must equal the plain
  sum of its readings, and the same cases with slot 600 must show the loss.
- **Mutants:** the flag filter after deduplication; the noon rule before the flag filter; each rule removed; the kph
  factor. Then the suite's runtime before and after. README and changelog. Mike releases it and the base image.

#### B. `envlib-ingest-fenz`
- `stations.py` (A3, A4); `config.py` (`ARCHIVE_FILES`, `archive_factor`); `archive.py` (A6, A7); toolkit floor 0.11.3
  in `ingest.py`, `pyproject.toml` and the `Dockerfile`.
- `PROVENANCE.md`: a section "History from FENZ's 2021 archive". It covers what the archive is, the flag and noon
  rules with counts (temperature: 20,869 `73`/`5`, 15,729 `68`/`2`, 6,218 lone 00:00), the units, the eras, and the
  former sites. Its known limits:
  - hourly-era means are 2-point means, about 1 % of them across a one-hour gap;
  - hourly-era wind and temperature are point readings in the 10-min datasets;
  - QA-2 drops leave partial hours (for example `bucklands_hv` 2020-09-04T14 holds 1.4 mm without its 95 mm spike);
  - the first rain reading after an outage counts as one slot;
  - conflicting duplicates at logger changeovers go absent (`rai_valley_hv` 2013-09: 86.8 mm);
  - 33 stations FENZ ran in 2021 are not in the archive;
  - the 10-min gap from 2021-05 to 2025-06;
  - the five former sites' gap from 2021-05 to 2023-03;
  - `alfredton_south_hv` has no 10-min rain from the archive;
  - the CliDB coordinates of `koromiko_hv` and `tanner_road_hv` disagree with the API's;
  - the stored record's tethys artefacts (interpolated stretches, the half-hour offset at 30-min loggers, the
    `bucklands_hv` 63 mm spike).
- The statements that the history starts in 2021 are updated: PROVENANCE, the README and the `fenz.py` docstring. The
  README runbook covers the new commands.

#### C. Local verification (no catalogue writes)
- Local copies of the 11 live datasets (read-only downloads), then `precheck`, `run` and `former` with `--local` into
  the copies.
- **The checks:**
  - every value stored before the run is unchanged;
  - the five former sites have one new row each, at their old coordinates, and their live rows hold nothing before
    their first stored stamp;
  - `ashburton_plains_2_hv` is new;
  - no other ref gains a row;
  - the first stamps per dataset are as expected (hourly 1996-02-12T05 after `former`; 10-min rain 2012-11-20);
  - the dropped counts equal the PROVENANCE counts.
- **An independent recomputation for 10 stations across the eras,** not through the adapter's code: rain as the plain
  sum of the raw readings per hour, and a separate trapezoid for a sample of mean hours.
- **The gate fails on purpose:** a planted wrong CliDB id (Fable's mutation, `koromiko_hv` given Lower Wairau's file),
  a moved ref through the ordinary adapter, and a 1 h shift.
- **Size:** the 10-min datasets' key count and file size before and after (the index growth Sonnet estimated at
  about 7×). The image builds and imports.

#### D. Production (Mike runs each write; a read-only check after each)
1. `archive.py precheck` against the commons, with its report reviewed (`crofoot_hv` wind, any others).
2. `archive.py run`: the hourly datasets, then the 10-min datasets.
3. `archive.py former`.
4. The image tag bump and redeploy (for the floor only).

#### E. Records
`planning/fenz.md` (this plan, its review and the implementation), the OPEN_WORK item, memory. Commits on Mike's
word; source stays for his review with a walkthrough.

### Needed from you
The 0.11.3 release and base image after the code review.

### Verification
- **Toolkit:** pytest on Python 3.10–3.12 with runtimes; the failure-first tests and mutants; ruff and black on the
  touched files.
- **Repo:** section C, each check stating what it ran and what it compared.
- **Not verified by this plan:** the upload time and remote index size of the production run, and whether FENZ's flags
  mean what the assessment inferred.

### Review

**Round `fenz-archive-plan-1`** (2026-12-03; the brief, with the frozen draft 1, and the results in
`~/git/ai-review-harness/results/fenz-archive-plan-1/`). Neither arm made an API request. They worked from 11
stations' archive files, the API snapshot, a tethys cache slice and read-only reads of the commons.

| Arm | Model | Executed | Subagents | Commands | Wall time | Exit |
|---|---|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes: archive-adapter prototype, local merges, mutations, the former sites | 0 | 44 | 20.5 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes: the same, plus planted-hole fill tests and rule-order permutations | 0 | 85 | 27 min | 0 |

(`arm_activity.py` reported Fable as "nothing executed" because it reads each command's first word, `cd`. Fable ran
Python in 48 commands and Sonnet in 96.)

**What the review changed:**

| Before (draft 1) | After (draft 2) | Why |
|---|---|---|
| `ARCHIVE_IDS` held all 129 refs | The five former sites are a separate, disjoint table, asserted; a check that their live rows stay empty | The moved refs' old-site history landed in the live rows with clean reports (both ran it) |
| Precheck: live coordinates against the live row | CliDB coordinates against the target row; failures exclude a station from every write | The check was vacuous, and a wrong CliDB id wrote 47,532 hours (both mutated it) |
| Precheck kept failures out of the overlap pass only | `run` calls the gate itself and writes only stations that pass | A failed station still got its history (Fable) |
| Merge reports checked for `kept_existing_differs` | `new_rows_for_existing_refs` 0 and `new_stations` as expected, every batch | An extra row showed up only as a count (Sonnet) |
| One absolute tolerance per series | Rain equality per hour; a relative lag test for temperature; planted failures | No absolute bound separates a 1 h shift from a 30-min logger's noise (both) |
| Rain under `SLOTS` (600 s); a clean synthetic test | No slot for the hourly datasets; real-data seam and 30-min tests | 636 hours lost at seams and 30-min eras (both; verified) |
| Former sites: archive plus tethys's old-site record to 2023-03 | Archive only (Mike) | The tethys part brought a refusal (`barn_hill`), a rain-mask loss of 1,033 mm, and 14 hours shared with the live rows (both; verified) |
| An overlap pass, fill-only, 2021-01-27 to 2021-05-05 | None for rows with stored values (Mike); the comparison stays as the gate | It fills 0 hours (both; verified on `overlap.json`) |
| `former` refused when its rows exist | "Exactly the expected state per dataset" | A partial run could not be resumed (both) |
| Expected skips by reason | Derived exactly; any other empty record stops the run | A typo'd id passed as one more "no file" station (Sonnet) |
| Lone 00:00: 6,028 | 6,218 | Re-derived under A1's order (before the brief) |
| — | PROVENANCE limits: 2-point hourly means, partial hours after QA-2 drops, post-outage rain readings (Mike), changeover duplicates | Both |
| — | `config.ARCHIVE_FILES` literal names | Irregular folder names would read as "empty record" everywhere (Sonnet) |

**Verdicts:**

| # | Finding | Arm | Verdict | How often |
|---|---|---|---|---|
| 1 | Moved refs into the live rows | both | verified (read; both ran it) | ordinary |
| 2 | The gate is vacuous; wrong ids pass; history ungated | both | verified (read; both mutated it) | rare, irreversible |
| 3 | Merge reports unchecked for extra rows | Sonnet | accepted (both arms' runs show it) | rare, irreversible |
| 4 | The tolerance cannot be calibrated as one absolute number | both | accepted (both ran it) | certain |
| 5 | Slot-600 rain loss | both | verified (ran a synthetic seam: 6 hours lost with slot 600, none without) | ordinary |
| 6 | Barnhill old site (`barn_hill`, the hole, the mask) | both | verified (ran) | certain; moot after Mike's ruling |
| 7 | 14 hours shared between old-site and live rows | Fable | verified (ran at Naseby, 14 of 14) | certain; moot after Mike's ruling |
| 8 | `former` neither rerunnable nor checked | both | verified (read) | certain on a rerun |
| 9 | The coordinate rule and retired stations in the 10-min datasets | Fable | accepted | certain |
| 10 | The overlap pass fills nothing | both | verified (`overlap.json`) | certain |
| 11 | Post-outage rain reading stored as one slot | Fable | accepted | uncommon, small |
| 12 | Changeover duplicates; partial hours after QA-2 drops; 2-point means | both | accepted | small |
| 13 | 10-min index about 7× larger | Sonnet | accepted-unverified (estimate) | once |

**Next review:** I'd nominate a **code review after steps A and B** (Fable alone, or Fable + Sonnet). Its trigger is
that the adapter's rules and the gate are the correctness gate, written by one author with their tests. It gets its
own go.

### Implementation (2026-12-03, uncommitted)

**Toolkit 0.11.3** (`envlib-ingest-base`, branch `dev`):
- `fenz.FenzArchiveAdapter` and `fenz.ARCHIVE_ORDINARY_FLAG` (A1); the version, the package and module docstrings and
  a README entry ("FENZ fire-weather stations").
- `tests/test_fenz_archive.py`, 30 tests (42 after the code review):
  - the adapter's tests are built from files in the archive's exact format;
  - five rain-era tests run through `runner.dataset_values`, and their counts are exact. With no slot, only the first
    hour (which has no reading before it) is not stored, at an hourly→10-min seam, at a 30-min stray reading and at an
    hourly→30-min seam. With slot 600, 7 and 8 hours are lost. Every stored hour equals the plain sum either way.
  - Two of my first test series had a gap at the seam, which the toolkit rightly refused; I closed them.
- **Suite:** 577 passed in 23.4 s (547 in 23.4 s before), and the FENZ tests pass on Python 3.10 and 3.11. ruff and
  black are clean on the touched files; the package's 19 other ruff findings predate this change.
- **Mutants** (copies, no bytecode): 19 of 19 killed after re-mutation. The first pass left 2 survivors (a cache not
  keyed by series; a station counted twice), both closed by a new test.

**`envlib-ingest-fenz`:**
- `stations.py`: `ARCHIVE_IDS` (124), `FORMER_SITES` (5), `ARCHIVE_ONLY`, disjointness asserted at import;
  `RAIN_10MIN` starts from `propose_start` over the archive (99 moved back; 14 retired stations and
  `ashburton_plains_2_hv` added; `alfredton_south_hv` and `motukarara_hv` keep none).
- `config.py`: `ARCHIVE_DIR`, `ARCHIVE_FILES` (each literal name resolves: 130 files per series, 110 for soil) and
  `archive_factor` 1.0 for wind speed.
- `archive.py` (A6, A7), the README runbook, and the PROVENANCE section with the drop counts and the known limits.
- **A deviation from the plan, small:** the cron's toolkit floor stays 0.11.2. Only `archive.py` needs 0.11.3, and it
  checks that itself. It runs where the archive is, not in the image. So the `Dockerfile`, the image tag and the
  redeploy (step D4) are dropped. `pyproject.toml` moves to 0.11.3 once it is on PyPI, because `uv lock` cannot
  resolve it before.

**Local verification (copies of the 11 live datasets, no catalogue write, no FENZ API request: `--sites` read the
2026-12-01 snapshot):**
- **The gate:** 0 of 130 stations refused. `crofoot_hv`'s wind is kept out (median difference 2.598 m/s).
  `--plant shift` and `--plant units` each left 0 survivors among the 124 stations with evidence.
- **Defects found and fixed on the way:**
  - The Bucklands excused hour is labelled 2021-04-13T01, not T02: the spike reading is stamped 02:00, and the hour
    is labelled at its start.
  - The wind check compared medians only, so crofoot passed. It now also bounds the median difference.
  - The planted-shift test demanded that the unit checks fail a shift. It now judges each station's identity on rain
    and temperature.
  - The expected-empty check ignored the 10-min rain table's start. That stopped the first `run` loudly, at
    `hakatere_hv` and `kaiwhata_hv`.
  - `verify` read the five live rows through an adapter that excludes them, and a `former` rerun would have refused.
- **`run`** (rerun after the stop) and **`former`:** every batch passed its row and skip checks. The rerun added no
  row.
- **`verify`:** 51 live rows checked, none holds anything from the archive.
- **Independent checks** (the raw JSON with its own rules; `envlib-ingest-fenz/assessment/archive-2021/verification/verify_archive.py`):
  - 0 stored values changed in any dataset;
  - only the five moved refs gained a second row, at their old sites, and the only other new row is
    `ashburton_plains_2_hv`;
  - the first stamps are 1996-02-12T05 (hourly; 10-min temperature, RH and wind) and 2012-11-01 (10-min rain);
  - rain equals the plain hourly sums in 1,089,361 of 1,089,361 hours at 10 stations, and temperature a hand
    trapezoid in 11,198 of 11,198 sampled hours.
  - The trapezoid check first failed 14 hours: it fell back to 30-min steps when one 10-min reading was missing. That
    is a defect of the check, now restricted to an hour's own spacing.
  - Planted failures: one rain value +0.4 mm is caught. A wrong CliDB id (`koromiko_hv`, 13.2 km), a moved ref
    through the ordinary table (Naseby, 44 km) and an unexcused spike (Bucklands) are refused, and no other station.
- **Sizes (local files):** hourly 3–13 MB → 4–27 MB; 10-min 2–19 MB → 4–63 MB. Remote index growth and upload time are
  not measured.

### Code review `fenz-archive-code-1` (2026-12-03; Fable + Sonnet; results in `~/git/ai-review-harness/results/fenz-archive-code-1/`)

Both arms executed: `archive.py` on copies of the live datasets with the 11-station archive subset, independent
parsers, mutants, interrupted runs. No FENZ API request, no write. Neither found a defect in what would ship: no
stored value changed, every recomputed value matched (Fable: all 11 datasets; Sonnet: about 1.29 M hourly values and
the 10-min datasets), refused stations were never written, interrupted and repeated runs ended identical, and the
cron's behaviour is unchanged. Their findings were about guards and checks narrower than the docs claimed.

| Arm | Model | Executed | Wall time | Exit |
|---|---|---|---|---|
| Fable | claude-fable-5-2 (high) | yes | 38.7 min | 0 |
| Sonnet | claude-sonnet-5-5 (xhigh) | yes | 75 min | 0 |

**Verdicts and remedies:**

| # | Finding (arm) | Verdict | How often | Remedy (Mike's ruling where marked) |
|---|---|---|---|---|
| 1 | `run` exits 0 with refusals; `--plant` passes on 0 tested (both) | verified (read) | uncommon | unreviewed refusals stop every command before any write; the number tested is printed and 0 fails |
| 2 | The expected-empty check is circular: a missing file passes (both; Sonnet removed two) | verified (read) | uncommon | `index.json` decides: every listed file must be on disk (checked at start) and non-empty where expected |
| 3 | A whole-entry swap in `FORMER_SITES`/`ARCHIVE_ONLY` passes (Sonnet ran it) | verified (read) | rare | the ref is tied to its site: the site list's `externalId` (live and moved refs), an id-less site-list entry at a retired row's coordinates, FENZ's name as the ref for the archive-only station; ids and sites unique (asserted) |
| 4 | `new_stations` checked with `>`; `clashed` not fatal (Sonnet) | verified (read) | rare | exact equality and `clashed` fatal |
| 5 | Nothing tests that `run` obeys the gate (both) | accepted (both ran it) | regression | `gate_mutants.py`: 8 cases with their reasons, including `run` on a fresh copy |
| 6 | Adapter mutants survive (both) | accepted | - | 12 tests added (42); the adapter refuses one id for two refs; 30 of 30 mutants killed |
| 7 | `verify_archive.py` covered hourly rain and temperature only (both) | verified (read) | - | every series, both directions, fill-only after 2021-01-27, the reviewed decisions |
| 8 | Docs: the gap claim, slots of the 15 added stations, 30 tests, the working cache after a kill (both) | verified (Fable's gap and the slots, ran) | - | corrected |
| a | Hourly means bridge gaps up to 3x the local spacing, 9.5 h at Molesworth (Fable) | verified (ran) | uncommon | PROVENANCE corrected; no toolkit change (Mike) |
| b | `crofoot_hv` wind refused on 99 stored hours (Fable) | verified: the stored 2021 hours are daily 00:00 values; levels agree | - | let in by a reviewed override (Mike) |
| c | `koromiko_hv` wind direction differs from the live record, TV 0.39 (Sonnet) | accepted | - | left out (Mike) |
| d | RH, wind, direction and soil unchecked before 2021; a shift confined to them unchecked (Sonnet) | verified (read) | unknown | `archive.py years`: a per-year table a person scans before production; documented (Mike) |
| e | The batch checks fire after the merge, in production after the publish (Sonnet) | verified (read) | rare | accepted as a limit; a fresh same-day dry run with the live site list before production (Mike) |

**After the fixes (fresh copies of the live datasets, whole archive, `--sites` snapshot):**
- **The gate:** 0 refused; Crofoot's wind let in, Koromiko's direction left out. `--plant shift` and `units`: 124
  tested, 0 survivors.
- **`run`, `former`, `verify`:** clean.
- **`verify_archive.py`:** 0 values changed; 0 added after 2021-01-27 to an existing row; rain 1,146,250 hours, and the
  sampled means of every series, equal; the 10-min points match the raw readings both ways at the 11 sample stations (13.1 M
  stored, 12 readings not stored); Koromiko's direction absent, Crofoot's wind present.
- **`gate_mutants.py`:** 8 of 8 as expected.
- **Gate mutants** (`mutate_archive.py`; each check's unmutated baseline stays alive): 13 of 13 killed, among them
  the lag test set to 0 and removed. A first variant with `LAG_RATIO` at 0.1 survived: it is not inert (a shift's
  lag-0 misfit is still large enough to fail).
- **The years table** (`archive-years.tsv`, 8,027 station-series-years): most large changes in wind direction are
  years with little preferred direction (resultant length 0.15 or less). Three stand out: `kaiwhata_hv`'s direction
  turns from about 220 to 350 degrees from 2018 on; `awatere_valley_hv`'s 2005 sits about 80 degrees off; and
  `okato_hv` in 1997 has a median wind of 0.3 m/s (3.4-4.0 other years), a fixed direction and a high RH into 1998.

**Release (2026-12-04):** 0.11.3 on PyPI (the wheel's 12 modules equal the reviewed working tree) and its base image on
Docker Hub (Mike). `envlib-ingest-fenz`: floor `>=0.11.3` in `pyproject.toml`, the lock moved with `uv lock
--upgrade-package envlib-ingest-base`, and `archive.py` starts and `verify` passes on the released package. The
`Dockerfile` and the cron stay on 0.11.2.

### Production (2026-12-04; Mike ran every write)

- **The same-day dry run** (`~/data/fenz-backfill/dryrun-20261204`, `archive.py copies`, then the live site list):
  Mike ran `copies`, `precheck` and `--plant shift`; I ran `--plant units`, `run`, `former`, `verify` and `years`.
  - **The gate:** 0 of 130 stations refused against the live site list; both planted errors failed all 124 tested
    stations.
  - **`run` and `former`:** 55 batches, none unexpected.
  - **`verify_archive.py`** against a pristine copy taken before `run`: 0 values changed, nothing added after
    2021-01-27, rain and every series' sampled means equal to the raw files, and the 10-min readings equal both ways.
  - **`years`:** the same table as on 2026-12-03.
- **Production:** Mike ran `precheck`, `run`, `former` and `verify` against the commons, with a fresh `INGEST_DATA_DIR`,
  between the 06:25 and 12:25 UTC cron slots; the gate refused none (`~/data/fenz-backfill/archive-gate.json`).
- **Checked read-only afterwards** (`envlib-ingest-fenz/assessment/archive-2021/verification/check_prod.py`): each of the 11 live datasets equals the dry run in
  every row and every value over the dry run's time axis (0 rows missing, 0 values differing, 0 dry-run values absent
  live). They start 1996-02-12T05 (hourly; 10-min temperature, RH and wind), 2018-04-15 (soil) and 2012-11-01 (10-min
  rain), with 227, 187, 209 and 224 rows. The catalogue entries agree.
- **The first cron runs after the backfill** (checked read-only at 18:17 UTC 2026-12-04): FENZ's 12:25 UTC run extended all 11
  datasets (10-min to 12:10-12:20, hourly to 11:00), and ESNZ's and MetService's 12:35 and 12:45 runs extended theirs. The
  11 FENZ datasets still equal the dry run in every row and value over its time axis.

## The production soak and the lock lease (2026-12-06/07)

Two bullets of the OPEN_WORK item's "Open:" list, resolved and moved here verbatim on 2026-12-07:

- the scheduled runs extend the entries (checked read-only 2026-12-03 20:49 UTC and 2026-12-04 18:17 UTC, after the archive backfill: all 29 datasets end at the latest slot; the stations not reporting are retired rows and old sites). Checked again 2026-12-06 19:23 UTC (`planning/readonly-checks-2026-12-07/fenz_ends.py`): all 29 end at the 18:25–18:45 UTC runs' latest slots, the five tasks kept per service exited 0, and the last 30 h of logs hold no error. No Sentry email (Mike, 2026-12-07: nothing has failed), so the close-check's "a few days with no alarms" is met;
- `LOCK_LEASE` (1500 s) to calibrate from the production runs' session lengths. Measured 2026-12-07 (`planning/readonly-checks-2026-12-07/holds.py`, five runs per service from 2026-12-05 18:25 UTC): an upper bound on each hold, the time between consecutive datasets' `stations merged` lines, is at most 49 s for FENZ (median 28 s), 27 s for ESNZ and 23 s for MetService. **Decided (Mike, 2026-12-07): keep 1500 s.** An abandoned ticket then blocks for at most 25 min, less than the gap to the next run, and the margin covers retried calls in a B2 stall.

## Tracker history (the OPEN_WORK item's status text up to 2026-12-03, verbatim)

- [ ] **[ingest/fenz] FENZ's stations into envlib** (added 2026-12-01, Mike: next after GDC). **Status 2026-12-02:** the plan is approved (draft 4, after plan review `fenz-plan-1`), and its record, with the code review and the open step-3 decision, is `planning/fenz.md`. Step 2 is done: toolkit 0.11.0 (the FENZ adapter and tethys reader, the reach clamp, the last-reading rule, the as-given backfill, and the operator and station-ref guards) passed code review `fenz-code-1` (Fable + Sonnet; 491 tests, 33 of 33 mutants killed). It is released (PyPI; the wheel equals git `979b028`; the Python 3.10 CI fix is `5eb798c`, test-only), and its base image `envlib-ingest-base:0.11.0` is published (Python 3.12, envlib 0.2.0, cfdb 0.12.1, ebooklet 0.13.2; the fenz, hilltop and runner modules import). Both repos exist (Mike, 2026-12-02: `envlib/envlib-ingest-fenz` and `envlib/envlib-ingest-fenz-restricted` on GitHub, `main`, initial commit only). **Step 1, the assessment, ran 2026-12-02** (uncommitted in `envlib-ingest-fenz`: `pull.py`, `assess.py`, `assessment/`). One pull of 332 sites (`hv`, `nw` and `ms`, councils skipped) found no failures and every unit as expected. Every tethys chunk was scanned for its ref and length. The drafts of `CO_LOCATED`, `RETIRED`, `EXTRA_IDS`, `EARLIER_NAMES` and the 10-min station tables pass the adapter's identity check; Mike ruled on the drafts' questions (`planning/fenz.md`, "Assessment"). **Step 3 is built, 2026-12-02, uncommitted** (plan approved after plan review `fenz-step3-plan-1`, Fable + Sonnet; record in `planning/fenz.md`, "Step 3"). It has two parts:
  - **Toolkit 0.11.1** on `dev`, not released: the unit `offset`, the 00:00 UTC lone-reading rule, the seam fallback and a required backfill `--end`. Code review `fenz-step3-code-1` (Fable + Sonnet) is done and its fixes applied: 510 tests pass on Python 3.10–3.12, and 25 of 25 mutants are killed.
  - **`envlib-ingest-fenz`:** `config.py`, `stations.py`, `ingest.py` (which refuses toolkit < 0.11.1), `PROVENANCE.md`, the Docker and swarm files, and the README runbook. Local verification passed (`--local` create and backfills; values against the raw sources).

  **Released 2026-12-02:** toolkit 0.11.1 is on PyPI (the wheel equals git `be138ec`), and base image `0.11.1` was checked (envlib 0.2.0, cfdb 0.12.1, ebooklet 0.13.2, numpy 2.5.5; the suite passes under numpy 2.5.5). The FENZ repo now floors `>=0.11.1`, re-locked. Its image `mullenkamp/envlib-ingest-fenz:0.1` builds and was checked locally (not pushed): `ingest.py check` from inside it shows 201 stations and no alarms. **FENZ IS LIVE (2026-12-02).** Mike pushed the image, skipped the scratch week (envlib has almost no users yet; issues are fixed in place), and ran the production steps:
  - `create` (01:08–01:13 UTC);
  - the tethys backfill with `backfill.py`, about 1 h, with nothing unexpected;
  - `redescribe.py` (short descriptions, Mike);
  - the deploy of `docker-swarm.yml`.
  In the commons: 11 entries, owner `fenz`. Hourly from 2021-01-27; 10-min from 2025-03-01 (temperature from 2025-06-30, direction from 2025-03-12). **Step 4 is built, 2026-12-02, uncommitted** (plan approved after plan review `fenz-step4-plan-1`, Fable + Sonnet; record in `planning/fenz.md`, "Step 4"):
  - **Toolkit 0.11.2** on `dev`, not released: `config.CATALOGUE` (a catalogue other than the commons, pinned to its key inside `CommonsPublisher`), `runner.publisher`, the rain mask over several series (temperature, RH or wind), the stored-id and re-point refusals, the `db_url` trailing-slash fix, and `LocalPublisher` creating its directory. 547 tests pass on Python 3.10–3.12 after code review `fenz-step4-code-1`; a `preflight` hook in `runner.main` reports a repo's start-up refusals to Sentry.
  - **`envlib-ingest-fenz-restricted`:** ESNZ's (`_nw`, owner `esnz`) and MetService's (`_ms`) stations, 9 datasets each, for the restricted catalogue. Local verification passed (live `check` and `--local` creates against the raw responses; offline backfills against tethys; the guards with real refusing inputs).
  - **`envlib-ingest-fenz`:** the wider rain mask and the 0.11.2 floor (image tag `0.2`). The live history lost 0.56 % of its rain to the temperature-only mask; a one-station local rerun restored exactly the missing hours and changed none.
  **Next:**
  - **Released 2026-12-03:** 0.11.2 on PyPI (the wheel equals the reviewed working tree, built before commit) and base image `0.11.2` (envlib 0.2.0, cfdb 0.12.1, ebooklet 0.13.2). Both FENZ repos locked on 0.11.2; images `envlib-ingest-fenz:0.2` and `envlib-ingest-fenz-restricted:0.1` build, and `check` inside them shows 201, 58 and 57 stations. The licence URLs are set (Mike, 2026-12-03; ESNZ's DataHub Non-Commercial licence, MetService's data access policy). ESNZ runs while Mike asks ESNZ about distribution (`planning/fenz.md`);
  - **RESTRICTED IS LIVE (2026-12-02/03; Mike ran every write).** Checked read-only: the restricted catalogue holds 18 entries (ESNZ 9 in `niwa-env`, MetService 9 in `metservice`), the commons none of theirs; hourly from 2021-01-27 (ESNZ 59 stations with `lincoln_nw`, MetService 57), 10-min from the create (2026-12-01T22:00); history values equal the local checks (e.g. `hanmer_forest_nw` 3,982.8 mm, the airport joins from 2021-01-27). FENZ's rain repair ran: `ngaumu_forest_2_hv` equals the local before/after file over 34,609 hours (0 missing, 0 differing). **Still to confirm:** the first scheduled runs of the restricted crons (00:35 and 00:45 UTC) and FENZ's on image 0.2 (00:25 UTC) extend the entries;
  - code review `fenz-step4-code-1` (Fable + Sonnet) is done and its fixes applied (Mike chose the remedies; the vocabulary-drift refusal is a documented limit): 547 toolkit tests, 40 of 40 and 17 of 17 mutants killed;
  - confirm the first cron runs extend the FENZ entries;
  - FENZ's CC BY statement (`config.ATTRIBUTION` is provisional; `redescribe.py` updates it).

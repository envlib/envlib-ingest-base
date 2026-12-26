# Hilltop councils → envlib: measurements and checks

The record of the OPEN_WORK item "Move the Hilltop councils from tethys to envlib, and keep tethys fed until its last consumer moves". The item holds the decisions and the status; this file holds the evidence behind them.

  - **Measured at GDC (2026-11-27 and 2026-11-28):** today flow and stage are logged mostly every 5 min, on the clock grid (flow: 27 sites at 5 min and 4 at 1 min; stage: 32 at 5 min, 6 at 1 min and 1 at 10 min; one day each). Rain is declared `Incremental` (per-slot totals). Of the 90 rain sites on one day, 55 logged every 1 min, 4 every 10 min, 10 every 60 min and 21 had no data. All ten 60-min sites are named "HBRC …" and are left out (see "Checks before plan 1"). In March 2000 the logging was irregular (48–61 min at Kanakanaia, 2.5–4.5 h at Waiapu, off-grid stamps). Hilltop's MeasurementList gives no logging interval, only `From`/`To` for the whole record. So each station's subhourly start must be inferred from the data. The full backfill fetches the whole record anyway, so the inference costs no extra requests.
  - **Rain-resampling test (2026-11-28):** subhourly rain follows the same coarsest-per-council rule as the other variables. A rain gauge fits a sum dataset only if its interval divides the dataset's cadence. Otherwise the toolkit's `'sum'` engine silently misplaces it: tested 2026-11-28, 10-min totals at `5min` land whole in the second 5-min slot and the first stays empty, and 10-min totals at `15min` lose a third of the rain to the coverage rule.
  - **Checks before plan 1 (2026-11-28, against GDC):**
    - **hilltop-py needs no release.** 2.4.0 is on PyPI (tethys pins 2.3.1) and now requires `pydantic>=2`. It installs beside envlib-ingest-base 0.8.1 on Python 3.12 with pandas 3.1 and numpy 2.5. Site list, SiteInfo, measurement list and data all work, and `get_data` returns naive `datetime64[us]` times and `float64` values.
    - **The 1-min rain zeros are readings, not padding.** Over 60 days, outages come back as gaps: East Cape at Lighthouse has a 29-h gap on 3–4 Nov, and Kanakanaia lacks 8 minutes. Not checked: whether a blocked gauge logs zeros, which would be a sensor fault rather than padding.
    - **SiteInfo carries per-site metadata, including a licence.** `DataLicense` is `CC BY 4.0` at GDC's own sites. The `HBRC …` sites have no `DataLicense`, and their `Comment` says the data belongs to HBRC and that re-distribution rules apply, so they are left out (tethys's `gdc-env` includes them today). `RecordingAuthority1` names the owner. `Inactive` is unreliable: the decommissioned `Hikuwai River at WillowflatBackup` reads 0. So the assessment judges activity by the last reading.
    - **Station fields to keep**, as station-intrinsic: `Altitude`, `LawaSiteID`, `SiteID`, `FirstSynonym` and `Comment` (it holds gauge-datum notes). Fields to leave out, as feature or derived: `Catchment`, `CatchmentArea`, `MALF7Day`, the flow statistics, `NZReach` and `NZSegment`. `LawaFlowMeasurement` names the measurement to use at a site with several level series; Kanakanaia has `Water Level`, `Water Level 3`, `Water Level 4` and `Level`.
  - **Plan 1 (2026-11-28): measurements, review corrections and real-data checks.** Plan review round `hilltop-plan-1` (Fable + Sonnet); verdicts in the plan's "Review" section. Measured against GDC with read-only requests, most through the new adapter:
    - **Identity.** SiteID is filled at every site (1,292 server-wide; 45/45 flow, 64/64 stage, 90/90 rain), unique, all digits, no leading zeros, so it is `station_ref`. FirstSynonym is a former name or an archive number (29 of 45 flow sites). LawaSiteID is missing at about a quarter of the sites and not unique: `LAWA-100356` is held by `Poroporo Fire` and `Poroporo Telemetry Station` (the plan first named `Poroporo River at SH35 Bridge`, a grep error). No co-located sites at 5 dp.
    - **Text.** No non-ASCII text in GDC's site fields today, so the hilltop-py 2.4.1 fix (it deleted non-ASCII characters) changes nothing visible at GDC. Some Comments are bare archive numbers.
    - **Licence.** All 15 HBRC sites (5 stage, 10 rain) have no DataLicense and no RecordingAuthority1; the redistribution restriction is only in their Comment.
    - **Two flows.** At Kanakanaia the time-series `Flow` (`cumecs`, Instant) is a rated item of the `Water Level` datasource; `Flow [Gauging Results]` (`m3/sec`, Discrete) is separate. Rain is `Incremental`. hilltop-py silently drops the `StdQualSeries` and `CheckQualSeries` datasources (its enum lacks them).
    - **Requests.** Hilltop does not decode `+` as a space (use `%20`). `TimeInterval` includes both ends. An empty window answers `No data from …` or an empty `<Hilltop>`. An unknown measurement has given four different error texts. GDC serves only the last 100 years and clips a window straddling that limit with no error. `<Gap/>` markers exist (Kanakanaia, 2026-06-05 12:15 → 15:30) and hilltop-py drops them.
    - **Time.** No duplicate hour and no hole across both 2026 DST transitions at Kanakanaia, Willowflat (5 min) and Uawa (1 min). The latest reading was 10 min old under +12 (70 min under +13), and the server reports its own clock time as NZST. Fixed NZST.
    - **Rain intervals (one day, 2026-11-28):** 55 sites at 1 min, 4 at 10 min, 10 HBRC sites at 60 min, 20 with no data that day. Quality codes come through.
    - **Logging eras.** Kanakanaia stage, whole reachable record (1.6 M readings from 1927): irregular and hourly-ish eras to 2003, then 30 min (2004–09), 15 min (2010–12, 2014), 10 min (2013, 2015–16) and 5 min from 2017. The early-2020 clock drift (stamps at :02:30, :07:30, …) sits inside the 5-min era. Kanakanaia rain: 15 min (2014), 10 min (2015–18), 1 min from mid-2019. Wharerata at Radio Track Rd rain switches between 10 min and 1 min (10 min now).
    - **Proposed starts (`propose_start`, threshold 0.9, floor 0.5; clean months score 1.0, misfits about 0.2 for a point product and 0 for a sum):** Kanakanaia stage at 5 min, 2020-07 (after the drift); Kanakanaia rain at 5 min, 2019-09 (the first full 1-min month), and at 30 min, 2014-01 (every era divides 30 min); Uawa (1 min) and HBRC Hangaroa (5 min) from the start of their one-year windows; Wharerata at 10 min, 2021-11 (its five-year window), but at 30 min only 2023-09.
    - **Left-out slots occur at GDC too.** The Wharerata case: in August 2023 the 10-min gauge left out many slots (gaps of 20–80 min), so that month stores 0.72 at 10 min (tolerated) and 0.49 at 30 min (below the floor). The assessment measures unmarked data, so such a month can move a proposed start later than the build needs; plan 2's build marks left-out slots from each station's configured interval (`subhourly_series(..., slot=)`). Read the timeline before accepting a start that follows a weak month.
    - **ECan gate.** ECan's live rain through 0.8.1's and 0.9.0's `resample('sum')`: unmarked, 87 of 90 sites differed only by their first hour and 3 lost hours to the straddle rule (217810, 315910, 322211, gauges that leave hours out); with left-out hours marked (`-ecan-env` branch `mark-missing-hours`), 90 of 90 differ only by their first hour and nothing straddles. Whether those left-out hours are dry is OPEN_WORK "Are ECan's left-out rain hours dry?".
  - **Requirements plan 2 inherits from plan 1's review.** Moved here from OPEN_WORK on 2026-11-29 (the item's size budget):
    - Each station's config holds its subhourly `start` **and its `slot`** (logging interval); the build calls `subhourly_series(..., start=, slot=, window_start=)`, with `window_start` estimated never earlier than the true fetch window.
    - **Every subhourly update calls `intervals.fit_report` and raises an alarm** when `straddled` is above zero or `stored_frac` falls. A station that starts logging coarser than its slot is otherwise not noticed: a run of up to 7 coarser readings is stored whole (the documented limit in the README, "The slot estimate").
    - A final cache piece is never revisited, so a refresh policy for late council edits is plan 2's to choose.
  - **Plan 1 code review (round `hilltop-code-1`, Fable + Sonnet, 2026-11-28) and the fixes of 2026-11-29.** Both arms ran the real code, about 30 live requests to GDC and ECan, and mutation runs. Verified findings and what changed:
    - **Markers turned the straddle rule off.** A marker vouches for the next reading's slot, so a late stamp, a slot declared too fine, or coarse data after a configured start was stored whole in one interval (hourly 1 mm with 05:00 stamped 05:01:30: 05:00 = 2.0). Now `mark_missing_slots(round_to=)` places no marker before an off-grid reading, and `subhourly_series` protects the readings that straddle unmarked (`protect=`). Decided by Mike.
    - **The first-slot rule** now applies to the series' first *stamp*, marker or reading, whatever `min_coverage` is. A leading marker had exempted a window's partial first hour.
    - **ECan's first wet hour after a dry spell was dropped** (Fable, live: 217810 sends only wet hours, so that hour was every window's first reading; lost for good after a dry spell longer than a week). Counted 2026-11-29: 1 of 90 ECan gauges sends only wet hours, and 27 leave out short runs of hours. Now ECan marks left-out hours from its fetch window's start (`mark_missing_slots(start=)`, estimated one hour late so a marker never claims the endpoint's partial first hour); the gate then shows 217810's first wet hour stored. Decided by Mike.
    - **The cache** could leave a permanent hole after a failed prefix fetch, and deleted its non-final pieces before refetching them. Now pieces are written first and the manifest only once a span is complete; the kept run must be contiguous; unnamed piece files are swept. The cache key includes the host (two councils both serve `data.hts`). A reply that is not a Hilltop document, a nested `<Error>`, and any "No data from" text other than GDC's exact wording now raise.
    - **The evidence measure** now feeds each series as the build will (`monthly_fit(slot=)`), and for a sum counts only intervals the coverage rule would keep, so left-out slots are not a misfit. At Wharerata in August 2023, the 30-min proposal no longer jumps to 2023-09, and the build stores 583 complete intervals where the unmarked series published 49 holding 2 of 3 slots.
    - **Documented, not fixed** (Mike): a run of up to 7 coarser readings, or a few at a series edge, is credited one fine slot and stored whole: the same class as 0.8.1, now stated in the README ("The slot estimate") instead of claimed impossible. Plan 2 alarms on `fit_report`.
    - **Record corrections:** GDC does serve non-ASCII text, as XML character references (temperature units `&#176;C`, which 2.4.0 returned as `C`); the earlier "no non-ASCII at GDC" came from a byte scan and holds only for the site fields. hilltop-py stays 2.4.1 (Mike), with that example in its release note.
  - **Round `hilltop-code-2` (Fable alone, on the fixes, 2026-11-29) and its fixes.** The round-1 fixes held, re-tested against each round-1 reproduction. What it found, and what changed (Mike: fix what is not excessively complicated for a rare case; no further rounds):
    - **The marker guard dropped only the marker directly before a suspicious reading,** so a total 3× or more coarser than the slot kept an earlier marker and was stored whole, and the measure, fed the same way, proposed a start inside such an era. Now every marker back to the previous reading goes, and the subhourly path also protects readings in a stretch whose shortest local spacing exceeds the slot (a coarse era never has two readings one slot apart). Measured on synthetic eras (15-min, 30-min and 60-min before a finer era): 0 wrong values and the start proposed at the change; Wharerata's real August 2023 still stores 583 complete 30-min intervals.
    - **ECan's window-start estimate had no margin in NZDT:** the endpoint's window opened one hour later than assumed (live, 2026-11-29), and the estimate was computed once per run, so a site fetched after the top of the hour would publish the endpoint's partial first hour again. Now it is computed per site just before the request, two hours late, and not at all for the `1_Month` backfill (a calendar month at the endpoint). Tests in `-ecan-env` `raw/tests/test_window_start.py`.
    - **Cache:** the orphan sweep is gone (it deleted another process's pieces, and every piece when a manifest was missing); fresh pieces never reuse a name a manifest may hold; pieces older than the 100-year limit are always kept. Documented instead (recent pieces only, fetched again by the next full call): a call with a later `start` or an earlier `end`, and two processes caching one site.
    - **Smaller:** an assessment that finds no site list raises; measurement names match regardless of case; the forecast builder logs changed station text too, and the warning names the stations. Backlog: "An HTTP 5xx reply with an empty `<Hilltop>` body is cached as an empty, final piece".
    - **Pre-existing, unchanged:** ECan's cadence guard skips a wet-only gauge whose wet hours in a window are scattered (Fable, synthetic: 19 of 23 isolated wet hours never stored). The same as 0.8.1; it bears on OPEN_WORK "Are ECan's left-out rain hours dry?".
  - **Released 2026-11-29:** hilltop-py 2.4.1 (wheel sources match git `c4144f3`) and envlib-ingest-base 0.9.0 (wheel matches `c1f6aac`); base image `envlib-ingest-base:0.9.0` pushed (envlib 0.1.9, cfdb 0.12.1, ebooklet 0.13.2, booklet 0.12.11, s3func 0.10.0; no `[hilltop]` extra). The ECan rollout (re-lock, image, deploy, gate on the released wheel) is the open part of plan 1 (OPEN_WORK, the Hilltop item's status line).
  - **ECan rollout, 2026-11-30.** The marker change is merged to `-ecan-env` `main` (`c666cd0`), and the lock is on 0.9.0 (`e4ee860`). Mike built, pushed and deployed image `envlib-ingest-ecan-env-raw:0.12` on base 0.9.0. Inside the image, `pip list` shows envlib-ingest-base 0.9.0, envlib 0.1.9, cfdb 0.12.1, ebooklet 0.13.2, booklet 0.12.11 and s3func 0.10.0, and `source.py` holds `WINDOW_START_MARGIN_H = 2` and the `mark_missing_slots` call. The ECan gate was re-run on the merged code against 0.8.1's `resample.py` (from `774d976`). Results: 3 sites identical, 86 differing only by their first hour, 0 straddles, and one DIFF at 326112. That DIFF was the gate's own two fetches: ECan published the 18:59:59 reading between them. Re-run alone, 326112 differed only by its first hour. The gate's docstring now names this hazard.
  - **Live check after the deploy, 2026-11-30 02:59 UTC.** The published rain dataset (last step 01:00) was compared with a fresh `1_Week` fetch through `fetch_and_resample`, using each station's live point. Two stations, 305810 and 310311, each have a second, dead point under another `station_id`. All 14,474 station-hours agreed except the latest two at 219910. Earlier, at 02:45, 14 stations' newest hour was stored low (307001: 3.0 stored, 16.0 at ECan): ECan fills in an hour's total as telemetry arrives, and the 02:49 run's 2-day window overwrote each of them. This predates 0.9.0.
  - **Rain re-fetch, 2026-11-30 20:06 UTC (Mike's go).** To repair hours that pre-0.9.0 images stored truncated, production's `ingest.run_dataset('precipitation', …)` was run once in image `:0.12`, with `config.DEEP_UPDATE_PERIOD = '1_Month'` and `DEEP_UPDATE_UTC_HOUR` set to the current hour in-process, between two cron runs. It fetched 90 sites, pushed 51 KB and committed. Before, against ECan direct `1_Month` (each ref's live point): 62,660 of 62,716 station-hours agreed, with 40 low (26 at 12 UTC, mostly 0.5), 15 high (small ECan revisions, chiefly 314412) and 1 NaN. After: 62,722 of 62,722 agree. ECan's month starts at 2026-10-31T21; earlier hours are out of the endpoint's reach. The comparison script is `planning/ecan_rain_month_compare.py`.
  - **Plan 1 closure** (moved from OPEN_WORK on 2026-12-01, the item's size budget):
    - **Plan 1 status (2026-11-30): done; plan 2 is next.** Three review rounds, findings fixed (`planning/hilltop-migration.md`, "Plan 1"); no further rounds (Mike). hilltop-py 2.4.1 is released (wheel matches git `c4144f3`). envlib-ingest-base 0.9.0 is released (PyPI 2026-11-29; the wheel matches git `c1f6aac`), with `hilltop`, `hilltop_assess` and `intervals`, the station text fields, and `resample('sum')`'s straddle rule, first-stamp rule and guarded missing-slot markers; the base image `envlib-ingest-base:0.9.0` is pushed (without the `[hilltop]` extra). **ECan rollout (2026-11-30):** merged to `-ecan-env` `main` and re-locked. Image `envlib-ingest-ecan-env-raw:0.12` (base 0.9.0) is pushed and deployed (Mike); its contents and the re-run gate are checked (`planning/hilltop-migration.md`, "ECan rollout"). Its runs succeed (Mike), and on 2026-11-30 at 02:59 UTC the stored rain matched a fresh `1_Week` ECan fetch at 14,472 of 14,474 station-hours (`planning/hilltop-migration.md`, "Live check").
  - **Repo per council (Mike, 2026-12-01).** Replaces the one shared `envlib-ingest-hilltop` repo of 2026-11-28. The reasons: it matches the one-source-per-repo convention, each council is its own owner with its own licence, bucket and credentials, failures and deploys stay separate, and it maps one-to-one onto `tethys-extraction-<council>`.
    Mike added that councils change data systems, so the repo is the council, not the system: a switch changes only the adapter its config names. The toolkit holds the adapters and a system-agnostic runner; how far the runner generalises (and whether ECan moves onto it) is decided in plan 2 and after GDC, per OPEN_WORK "Consider promoting the ingest orchestration into envlib-ingest-base".
  - **Plan 2 (2026-12-01): onboarding GDC.** The plan is approved as draft 4 after review round `hilltop-plan-2`
    (Fable + Sonnet; results in `~/git/ai-review-harness/results/hilltop-plan-2/`). Phase A is real-time ingestion
    (the priority); phase B is history, which Mike backfills in stages later.
    - **Server-side aggregation is unusable (both arms; re-checked).** Where both the server and `resample` have
      a value they agree exactly, in every era tested (a stage day: 21 hours to 2e-7; a rain week: 169 hours to
      4e-16, with the server's stamp read as the interval's END). But GDC's server fills unmarked holes:
      - rain `Total` returned 0.0 for all 29 hours of East Cape at Lighthouse's outage (2026-11-03 09:46 → 11-04
        14:56);
      - stage `Average` returned 721 values of 0.822 for March 1961 at Kanakanaia, a month with no readings;
      - `Total` spreads a daily manual read evenly over 24 hours;
      - only gaps GDC marked with `<Gap/>` are left out, and `GapTolerance` is ignored.
      So every value is computed by the toolkit from raw readings (Mike: "most councils aren't diligent enough to
      put gap markers").
    - **Other review findings, verified:**
      - GDC processes in batches 36–70 days apart. A stretch from 2026-06-01 to 08-11 at Kanakanaia was still
        code 0 on 11-28, and older decades are mostly code 200.
      - At irregular stations, an update can store an interval a single build refuses: the resampler's local
        median is centred, so a window's newest end decides without look-ahead.
      - The inactive-series skip as drafted was defective and stateful.
      - The merge's global-minimum memory premise was out of date: the merge has worked per station since 0.3.0.
    - **Mike's decisions:**
      - real-time products follow GDC's edits for 7 days only: an hourly 6-h window and a daily 7-day sweep
        ("keeping up with council changes to their raw data is practically impossible");
      - a fixed 2-h head start, and the irregular-station drift accepted (the simpler option);
      - real time first, then history for both products, in stages;
      - the site rule: `DataLicense` is `CC BY 4.0`, or a listed GDC site without the field (GDC gave
        permission for its monitoring data in the past), never a third-party site;
      - the subhourly datasets: flow and stage as a 10-min `mean`, rain as a 10-min `sum`, on the grid of GDC's
        met and soil logging (the `point` of 2026-11-28 is replaced);
      - quality codes on all six datasets: the worst NEMS code per interval, with code 0 ranked with 200, just
        below it;
      - a server survey for every council before its plan.
    - **Measured (2026-12-01):**
      - **Raw XML size:** 54–64 bytes per reading with codes, uncompressed (both arms).
      - **Usable sites:** 130 of 195 measurement-sites carry `CC BY 4.0`. Under the site rule, 170 series are
        usable (40 flow, 54 stage, 76 rain).
      - **The 60-day pull** cached the 120 active series: 414 requests, 0.378 GB, 0 failures.
      - **1-min rain is mostly single bucket tips.** The median gauge was dry in 99.45 % of minutes, and wet
        minutes were 0.2 mm (23,280) or 0.5 mm (4,050).
      - **Gisborne Airport Met Station (4211)** logs at 10 min from 2017-07-12. It is GDC's own and a full met
        station.
      - **The survey:** 1,292 sites and 972 measurement names, 85 of them continuous. Met and soil log at
        10 min, groundwater at 5–10 min.
    - **Built (toolkit 0.10.0 and `envlib-ingest-gdc`):**
      - **The toolkit:** the runner, `quality`, `hilltop_survey`, `HilltopAdapter`, `merge_dataset(allow_prepend=,
        fill_only=)` and the base image's `[hilltop]` extra.
      - **Change-only writes:** the merge writes only the span that changes, so an unchanged chunk keeps its
        timestamp and is not re-pushed.
      - **float64 by default:** the runner decodes new datasets as float64. With float32, cfdb's offset-and-scale
        packing stored 0.65749975 m (precision 3, minimum −5) as 0.658, because (x+5)·1000 rounds to 5657.5 in
        float32. That limit applies to every dataset built with `decoded_dtype='float32'`: at most one unit in the
        last stored decimal.
      - **cfdb's `Coordinate.prepend`** adds history as new chunks at negative positions, and leaves every
        existing data chunk byte-identical.
    - **Checks:**
      - 387 tests, 15.4 s (349 in 13.3 s before);
      - 19 mutants of the new code, all killed (three survived the first pass, and their tests were strengthened);
      - **a local dry run against GDC:** `create` of all six datasets took 47 s, then an `update` 31 s. All 137,189
        stored values equal the cached raw readings through the same code. A three-station backfill prepended
        1,273 hours, kept 501 live values (3 differ: the cache's newest partial hour) and rewrote no live chunk.
    - **Code review `hilltop-code-p2` (Fable + Sonnet, 2026-12-01).** Results are in
      `~/git/ai-review-harness/results/hilltop-code-p2/`. Fable ran 20 mutants and `CommonsPublisher` end to end on a
      mock S3; Sonnet ran 176 prepend combinations and a value/code oracle. Neither used subagents.
      - **Held:**
        - updates equal a single build on regular logging, through stations joining and leaving, outages
          across window edges, varying minutes and lag, and a healed 3-day cron outage;
        - prepend and `fill_only` are exact;
        - the commons publish path is right;
        - live GDC runs gave 0 alarms.
      - **Fixed the same day (Mike's rulings where marked):**
        - **Mean quality codes counted readings across a hole** (222 of 2,095 intervals in random series). The
          rule is now the resampler's own: both endpoints of every segment that overlaps the interval and is not
          a hole. An oracle test, which perturbs each reading and checks which values move and which codes it
          sets, now covers mean, sum and point; the old rule fails it.
        - **A failed merge** deletes the working cache, so a half-written backfill is never published later.
        - **Dated backfill batches** read a head start and a lag and store whole intervals only, so batches meet
          without a seam (both arms showed partial seam intervals stored permanently).
        - **Backfill codes are strict:** an unranked code raises.
        - **A station table's `start`** is honoured by `create` and `update` too, and a start inside an interval
          never stores its partial mean.
        - **A failed daily check** skips the check, not the run. A refused site is reported as a Sentry warning.
          It is still refused for that run only: verifying each fetch's unit is backlog (Mike).
        - **The mean alarm** compares with the dataset's interval, not the slot.
        - **A station-table ref missing from the site list** is logged as a warning.
        - **A missing or shared SiteID at a site the usable rule rejects** is skipped and logged; at a usable site
          it still raises (Mike).
        - **The merge skips identical values**, so a re-supplied window rewrites no chunk (Mike: yes).
        - **The survey** records "No data from" as no data and writes its store atomically.
        - **Deletions are not followed:** this is documented in the descriptions and the README (Mike).
        - **Site 2892** is kept: Harvest manages the logging there, it does not own the site (Mike).
      - **Tests:** the wiring the arms found untested is now covered: `HilltopAdapter`, `main --local`, the lease,
        the `Fetcher`, the heal threshold, the horizon guard, the backfill's `start`, and outages longer than the
        window without a deep sweep. 427 tests, 18.5 s. Every mutant from both arms and from the fixes is killed,
        except two redundant guards: `backfill` cuts a confirmed start in two places, so removing either one alone
        changes nothing.
      - **Backlog or documented:**
        - verifying each fetch's unit (hilltop-py 2.4.2);
        - backfill memory and the event-only rain eras, both on the phase-B item;
        - a coarse logger silent just over the head start;
        - a rain station without a slot losing the first interval after a long outage until the deep sweep;
        - a SiteID renumbered at the same coordinates.
    - **Released and running in scratch (2026-12-01).** Toolkit 0.10.0 is on PyPI; its wheel's 11 package files equal
      git `e81b9a1`. The base image `envlib-ingest-base:0.10.0` runs envlib-ingest-base 0.10.0, envlib 0.2.0,
      hilltop-py 2.4.1 and pandas 3.1.2. GDC's repo is re-locked to 0.10.0 (`check` passes from its env and inside
      its image). Mike built and pushed `envlib-ingest-gdc:0.1`.
      - **Scratch setup:**
        - catalogue `envlib-commons-scratch/catalogue`, data under `envlib/scratch/gdc-env`;
        - tomls `~/.envlib/commons-scratch.toml` and `~/.envlib/gdc-scratch.toml` (no Sentry);
        - `ENVLIB_SCRATCH=1` makes `ingest.py` refuse non-scratch keys (tested both ways);
        - stack `gdc-scratch` from `docker-swarm-scratch.yml`.
      - **First runs:** `create` (Mike) published the six datasets from 2026-11-24T01:00 at 01:25 UTC. The first cron
        run (02:20 UTC) committed all six by 02:24:35: the hourly ones to 01:00, the 10-min ones to 01:50–02:00. The
        live commons holds no GDC entry. Scratch week first, and later councils may go straight to production if it
        is clean (Mike).
    - **Why plans 1 and 2 were split** (Mike, 2026-11-28): plan 1 was reversible library code with tests and a
      release, whereas plan 2 is supervised work on the live commons.

## Toolkit 0.11.0 and GDC (2026-12-02)

Toolkit 0.11.0 was released for FENZ (record: `planning/fenz.md`). It changes the runner for every source. GDC
stays on 0.10.0 for its scratch week and moves to 0.11.x (now 0.11.2) after the A5 checks, which brings two changes:
- **The last-reading rule:** no stored interval ends after a station's last reading, so GDC's newest complete hour
  appears one hourly run later. GDC's replay tests still pass under it (code review `fenz-code-1`).
- **History-only backfills by default:** without `--end`, a backfill stops at the dataset's first stored stamp.
  Phase B batches are unaffected; a repair inside the live period needs an explicit `--end`.
  - **Superseded by 0.11.1 (2026-12-02):** the default moved back with the first backfill, so later batches stored
    nothing (plan review `fenz-step3-plan-1`). From 0.11.1 every backfill needs an explicit `--end`, as an ISO date
    or date-time in UTC, and `create` logs each dataset's first stamp to pass. GDC moves straight to 0.11.2 (the
    latest), and Phase B's runbook passes `--end` on every batch.
  - **0.11.2 (2026-12-03) adds two refusals to every update** (FENZ plan step 4): an update or backfill refuses a
    dataset whose stored `dataset_version_id` is not config's, and a publish refuses when the catalogue lists the id
    at another bucket or `db_key`. FENZ's live datasets passed both under 0.11.2; at GDC's move, `check` and the
    first update show whether GDC's do (a scratch dataset created from an older config would refuse loudly).

The guards are opt-in or inert for GDC. The operator guard is off without `ACCEPTED_SUFFIXES`, and the station_ref
guard cannot trip, because no two of GDC's assessed sites share a location.

## Plan 2, step A5: the scratch week's checks (2026-12-05)

Run on 2026-12-04 between 19:20 and 21:30 UTC, after 90 hourly runs. The scripts are in `envlib-ingest-gdc/checks/a5/`
(its README gives each command), and their inputs, outputs and logs are in `~/data/gdc-a5/`. The step's text is plan 2
draft 4, A5, recovered from the plan session's transcript (the plan file was overwritten).

- **Mike's rulings (2026-12-05):**
  - **No deep history in the raw datasets.** They are real-time products. Older history is a council QA product, asked
    of each council explicitly (whether the council answers "pull it from Hilltop" or runs a query itself). This
    replaces phase B.
  - **They take the 60 days of raw readings already cached** for the site assessment (2026-10-01 22:03 to 2026-11-30
    21:45 UTC, 120 series, 0.378 GB from GDC): every subhourly station's `start` is 2026-10-02T00:00 in
    `stations.py`, and production gets the same backfill right after its `create`.
  - Server-side aggregation stays unused. Mike asked again; a real-time outage would read as 0 mm (East Cape at
    Lighthouse, 2026-11-03 to 11-04, 29 hours of `Total` = 0.0), and the 7-day sweep cannot repair it, because the
    readings never arrive.
- **Check 1, replay** (`fetch_raw.py`, `replay_compare.py`). One fresh fetch of all 170 usable series over
  2026-11-23T23:00 to 2026-12-04T19:37 UTC (46 s, 28 MB stored), built once with the runner's own `dataset_values`
  and `build_local`, against the cron copy. Stage hourly: all 8,495 values identical. Every difference is one of:
  - **GDC revised flow at 2600, 350, 396 and 397 between 2026-12-03 12:20 and 12-04 12:20 UTC.** Stage at those sites
    is unchanged, so it looks like a re-rating. Stamps before 2026-11-27T12:00, the start of the last deep sweep, keep
    the old values (Taruheru 2600: 4 to 8 times GDC's current values). This is the 7-day ruling working as designed.
  - **Codes only at rain 176:** stored code 0 for 2026-11-24 01:00 to 11:00, now graded 500 by GDC.
  - **The newest edge:** the 19:00 and 19:10 intervals arrived after the 19:20 run.
  - No extra interval at an irregular station (D9) was found. The stored `dataset_version_id` equals config's for all
    six datasets, so 0.11.2's stored-id refusal passes.
- **Check 2, raw readings** (`raw_oracle.py`). An oracle with no toolkit code judges only clean intervals (the trapezoid
  mean with readings at both ends and no wide gap; the right-closed sum with a reading in every slot) and the worst
  NEMS code. The single build agrees at every clean interval (214,803), and no clean interval is missing. On the
  cron copy every mismatch is one of check 1's differences.
- **Check 3, tethys `gdc-env` 1H** (`tethys_fetch.py`, `tethys_compare.py`; joined on `station_id`). Every envlib
  station is in tethys; tethys's extra stations are exactly the sites the licence rule leaves out (538, 5546, the ten
  HBRC sites, the FENZ stations 2889 and 2890). The hours present match exactly. Flow 7,443 of 7,482 values equal,
  stage 8,464 of 8,495, rain 14,705 of 14,706. The differences: tethys's 2026-12-04 18:00 hour (written at 18:45
  while still filling; tethys has no coverage rule), older tethys values at 128 (11-24 01:00 to 11:00) and 541 (11-24
  11:00) that GDC has since replaced (the fresh fetch matches envlib), and four single hours in the last decimal.
  Tethys's hourly products: rain is a right-closed pandas sum labelled at interval start, with no coverage rule;
  flow and stage are `discrete_resample` means; `last_value` is the reading interpolated to HH:00
  (`tethys-extraction-gdc/env-raw/env_data.py`).
- **Check 4, `last_value`.** Tethys's `last_value` equals the fresh reading interpolated to HH:00 at 7,139 of 7,150
  hours (the 11 are 128's older values). Moving it to the 10-min mean from HH:00 (decided 2026-12-01) changes the
  value by at most 1 % at 83 % of hours and 5 % at 96 %; the largest change is 50 % at Wharekahika (453).
- **Check 5, runs and load.** swarm-cronjob started all 90 runs, 2026-12-01 02:20 to 2026-12-04 19:20 UTC, with no
  gap; every run whose status it recorded completed (exit 0). The swarm keeps the last 5 tasks' logs: each run takes
  about 4.5 min, most of it the fetch. From GDC: about 2 MB per hourly run and 45 MB per daily sweep (the plan's table
  said 3 and 60 MB), with 170 GetData requests and 3 SiteLists. Pushed per run: about 0.32 MB of data groups, and each
  dataset's commit reports a db object of about 0.87 MB (the backlog item "Each GDC commit reports a 0.87 MB db
  object", closed 2026-12-07: explained, in `OPEN_WORK_DONE.md`). Alarms: scratch has no Sentry, so `alarm_replay.py` replays `fit_alarm` over all 90 run windows: 0 alarms
  in 10,699 station-windows. It cannot see the daily unit check or fetch failures.
- **Check 6, lease.** A 10-min dataset's whole session (values, merge, push, commit) takes 18 to 28 s on hourly runs,
  against `LOCK_LEASE = 1500`. The 12:20 UTC deep run was not among the retained logs, so it is still to be measured.
- **Check 7, the backfill (reduced by the rulings above).** GDC moved to toolkit 0.11.3 first (the floor, the
  Dockerfile's base image and the image tag 0.2; the base image's packages match the lock and PyPI; `check` passes).
  All 119 table stations fitted their interval over the cache (`fit_alarm` over each cached record: no alarm).
  `checks/a5/backfill_60d.sh scratch 2026-11-24T01:00` then backfilled `--start 2026-10-02T00:00` in about 4 min,
  2026-12-04 20:25 to 20:29 UTC: 1,273 hours and 7,638 10-min steps prepended in each dataset, `kept_existing` 0, and
  only inactive sites skipped (empty record). Each push carried the new chunks plus, for the 10-min datasets, one
  partly filled remote group repacked (60 to 116 existing members, 5 to 61 KB). The gate (`backfill_gate.py`, before
  and after snapshots) passes:
  - (a) every stored history value and code equals the runner's single build from the cache (1,049,697 values);
  - (b) the oracle agrees at all 1,048,910 clean history intervals, with none missing;
  - (c) the live period is unchanged at every station, from 2026-11-24T01:00 to 8 h before the first snapshot;
  - (d) against tethys over the overlap: stage 12,851 of 12,859 equal. Flow 10,210 of 11,353: seven stations differ
    in unbroken stretches from tethys's first hour (2026-11-07 12:00), with stage unchanged, so GDC revised the flow
    after tethys fetched it. Rain 72,268 of 72,493: 160 of the 225 differences fall in the 11:00 UTC hour (23:00 to
    24:00 NZST), where tethys holds 0 mm and the cache has rain (230 mm against tethys's 4.5 mm in all 225), which
    looks like a seam in tethys's extraction at NZST midnight.
  - **The first cron run after the backfill** (21:20 UTC, still toolkit 0.10.0) merged all six datasets normally. Gated
    against the post-backfill snapshot, history and the older live period are unchanged. Against a fresh fetch
    (21:30), its new hours match, except at station 188 (Maraetaha), which went quiet at 19:45 (rain at 19:49).
    The cron stored 188's 19:00 hour from 45 min of readings (coverage exactly 0.75) and a 19:40 10-min rain total
    from 9 of 10 minutes. The single build, now on toolkit 0.11.3, refuses both under the last-reading rule (0.11.0),
    so this comparison differs in the toolkit version as well as the time: it shows what GDC's move to 0.11.3 fixes.
- **Production (2026-12-05).** `create` (Mike, 04:54 to 04:57 UTC): six datasets with first stamp 2026-11-28T04:00, each
  catalogue entry's id equal to config's and its remote under `envlib/gdc-env`; a `--local` dry run with the production
  config had given the same first stamp minutes before. Then `backfill_60d.sh production 2026-11-28T04:00` (Mike,
  05:00 to 05:04 UTC): 1,372 hours and 8,232 10-min steps prepended in each dataset, `kept_existing` 0, as in the dry
  run. The gate passes (1,132,164 history values equal the single build from the cache; the oracle agrees at all
  1,131,328 clean intervals; the live period unchanged) and its mutant fails as it should.
  - **The history is GDC's data as served on 2026-11-30, accepted (Mike, 2026-12-05: "just meant as a raw short term
    dataset").** Between the cache pull and 2026-12-05, GDC changed 12 of 119 series over 11-24 to 11-30, the span
    both copies hold. Values changed at flow 2600 (the re-rating: the cache's values are about 7 times today's), 128
    (about 6 %, with code 0 becoming 400), 350, 396 and 397, and at stage 128 (+4 cm, code 400). Only codes changed at
    rain 128 and 176 and at 188's three series. Stage 5762 gained 125 late readings. The live period from
    2026-11-28T04:00 was fetched on the day of `create`, so those six series step at the seam (Taruheru flow drops
    about sevenfold). Revisions before 11-24 were not measured. Re-pulling the cache before the backfill would have
    avoided the step; a later council would check the cache's age, and re-pull it if GDC-style batch processing has
    happened since.
  - **Deployed and checked.** Mike deployed `docker-swarm.yml` as the stack `gdc-env-envlib` (image `envlib-ingest-gdc:0.2`,
    hourly at :35; swarm-cronjob registered it at 05:19 UTC). Its first run (05:35:33 to 05:39:50 UTC) merged all six
    datasets with no warning, alarm or hole. A fresh fetch at 05:40 (`A5_PUB_START=2026-11-28T04:00`,
    `A5_DB_URL=…/envlib/gdc-env`) equals the stored values from the first stamp to the newest hour in all six datasets
    (140,871 values), except 42 10-min rain values from readings that arrived after the run.
- **The checks' own failures, each a defect in the check:** the first tethys join found no common station, because a
  partly pulled EDataset file reads unpulled chunks as fill (`replay_compare.py` now loads each copy whole); and the
  first backfill gate compared packed stored values with unpacked floats (it now allows half a unit of the last
  decimal). Every comparison was made to fail on planted defects: `replay_compare_mutant.py`, `raw_oracle_mutant.py`,
  `backfill_gate_mutant.py`, and the alarm replay with two stations decimated to 20-min logging (alarms in all 90
  runs).
- **Found on the way:** in cfdb 0.12.1, after `Coordinate.prepend`, a write with a bare `[:]` or `.loc[:]` on a
  variable miscomputes its shape (the axis origin is counted twice: `(33, 2805)` for a `(33, 1532)` variable), while
  `[:, :]` works and reads are right. The toolkit's merge writes with explicit two-dimensional slices, so the
  backfill was not affected. It is a known cfdb bug, now seen on the ts_ortho layout: envlib's `OPEN_WORK.md`,
  "[cfdb] Writing to a multi-dimensional variable fails once a NON-first coordinate has a nonzero origin".

## The envlib→tethys feed (2026-12-05)

The job that keeps tethys's products current from envlib, so a council's tethys extraction can stop. Repo
`tethys-ts/tethys-extraction-envlib` (local `~/git/tethys-repos/tethys-extraction-envlib`); its README holds the
operation, the secrets and the limits. The window is `window_hours` in its `transfers.yml`, and each council's
schedule is in its `docker-swarm.yml`.

- **Decisions (Mike, 2026-12-05):**
  - `last_value` and 1H only; tethys needs 2 weeks;
  - tethys-utils' normal merge (new values win, older rows stay), replacing the earlier "rewrite, never merge";
  - each run writes the last 7 days (envlib's own revision window), plus 2 h for the 12:20 UTC daily sweep;
  - one cron service per council, in one stack, so each council has its own schedule;
  - GDC's three 24H products and the stations envlib leaves out (the two GNS-contract sites and the 12 HBRC and FENZ
    rain sites) may go stale.
- **Shape.** One envlib-api `/area` request per product, on the internal address (no `CF-Ray`, Cloudflare
  `CDN-Loop` or public `Host`, so no quota; `envlib-api/envlib_api/api/client.py:50-62`). Measured through the public
  host for 14 days: 1.8 to 2.7 s and 1 to 2 MB per collection, against 22.6 s for 29 per-station requests.
  `last_value` is the 10-min collection with `step=PT1H` (the 10-min mean from HH:00, decided 2026-12-01).
- **Plan review, round `tethys-feed-plan-1`** (Fable high, Sonnet 5.5 xhigh; synthesis at
  `~/git/ai-review-harness/results/tethys-feed-plan-1/synthesis.md`). Both arms drove tethys-utils 0.7.36 against
  moto. The merge behaves as planned on a clean run. But tethys-utils swallows failed reads (the bare `except`s in
  `tethys_utils/s3.py:262-291`; `tethysts/main.py:140-149` never calls `.result()` on its thread pool), so about
  five read points each let a run exit 0 after replacing history, dropping stations or dropping catalogue entries.
  Two plain crashes were also found: tethys-utils' merge needs `public_url` (`misc.py:586-594`), and a station with
  no values in the window raises for the whole run (`processing.py:1125`). The remedies Mike accepted: a guard on
  the staged objects before upload; the startup refusal unless tethys-utils is 0.7.36 (the guard uses private
  names); `public_url` per row; skipping empty stations; `timeout 20m`; a 503 retried after `Retry-After`; a raise
  when a product's newest value is more than 3 h old; one secret per council; and a moto rehearsal.
- **Rehearsal** (`checks/rehearse.py`, logs in `~/data/tethys-feed-rehearsal/logs/`). A moto copy of GDC's live
  tethys objects (183 objects, 2.8 MB, taken 2026-12-05 07:48 UTC):
  - **Clean run:** about 20 s. Every envlib value in the window is in tethys (25,170 values: 4,928 + 4,957 + 5,598 +
    9,687, none missing or differing). Every seed row outside the window or at an unwritten station is kept
    unchanged (601,161 rows). All 7 catalogue ids are kept.
  - **Failure modes** (`rehearse-20261205T0758.log`): each public read of `datasets.json` (8 reads), of the
    `last_value` stations file (3) and of the flow 1H manifest (4) was failed in turn after the baseline read, plus
    every `datasets.json` read at once: 13 modes. With the guard off, 9 damaged the bucket, reproducing the arms'
    findings:
    - one dataset's history replaced (4 modes);
    - the licence-excluded stations dropped from all four stations files;
    - the 24H ids dropped from the catalogue;
    - 2 stations dropped from `last_value`;
    - 2 stations' chunks lost from the manifest;
    - all of them at once.

    With the guard on, each of the 9 exited 1 with the bucket byte-identical. Three modes looked harmless (exit 0, a
    normal write); the code review showed they had injected nothing (see below). One crashes inside tethys-utils
    (`TypeError`, exit 1, nothing written).
  - **`checks/compare.py --self-test` on the rehearsed bucket:** the data passes, and each of the seven planted
    defects fails on the check it targets.
  - **The image:** built locally on `mullenkamp/tethys-extraction-base:1.13`. Its tethys-utils, tethysts and
    tethys-data-models sources are identical to the rehearsal environment's (36 files hashed).
- **The rehearsal's own failure** (a defect in the check): the first full run reported PASS while 12 of its 13 modes
  had crashed in seconds for an unrelated reason. Two rehearsals had shared one local secret path, so the second
  re-pointed the first one's runs at its own proxy, which had exited. The secret path is now unique per rehearsal.
  The modes were re-run alone, giving the results above.
- **Baseline for the cutover check:** `checks/baseline-gdc.json`, live tethys at 2026-12-05 17:47 UTC: 7 datasets;
  31, 31, 35 and 69 stations. It now records each station's first non-null value, replacing the 07:55 snapshot,
  which held only `from_date`.
- **Code review, round `tethys-feed-code-1`** (Fable high, Sonnet 5.5 xhigh, run 2026-12-05 22:40 NZDT; synthesis
  at `~/git/ai-review-harness/results/tethys-feed-code-1/synthesis.md`). Neither arm found a way for a guarded run
  to damage the bucket. Between them they injected about 20 failure shapes beyond the rehearsal's, and neither
  found a false alarm. The defects found were in the checks and the alarm path:
  - `compare.py` and `rehearse.py` read tethys's `precision` (a step size, 0.0001) as a count of decimals, so they
    accepted values about 0.5 units off;
  - a run killed by `timeout`, and every refusal at start-up, reached no Sentry;
  - one product's failure stopped all four;
  - the baseline reads had no retry;
  - `compare.py` had gaps: a 14-day history floor, no envlib station-set check, and a quiet window that ended at :46;
  - 3 of the rehearsal's 13 modes injected nothing. Its read log was taken after its own read-back, so the 3
    "harmless" modes reported above were not failures of `feed.py` at all.

  Mike accepted every remedy proposed, and all are in:
  - a tolerance of half a step, or the merge's rtol 1e-5 where larger;
  - Sentry first, and SIGTERM turned into an error (checked against a local stand-in Sentry: the killed run sends
    `FeedError: killed by SIGTERM…`);
  - per-product writes, and baseline reads tried three times;
  - check b against each station's baseline first value, the envlib station set, and quiet :35–:59;
  - in the rehearsal: the read log taken before the read-back, every mode required to fire, and a guarded refusal
    required to be the guard's own (or a crash before any upload);
  - the guard also requires the entries of unwritten stations to stay unchanged.

  Documented in the README: tethys-utils' rtol 1e-5 merge; one version per fed dataset; a corrupt body is swallowed
  without a log line; the Fernet key line.
- **Rehearsal after the review fixes** (`rehearse-20261205T1748.log`, a fresh seed taken 17:48 UTC):
  - **clean run:** 25,166 envlib values, none missing or differing; 602,791 seed rows kept unchanged;
  - **`compare.py --self-test`:** passes, and each of its 11 planted defects fails on its check;
  - **failure modes:** 10, every one of which fired (`feed.py` makes 7, 2 and 3 reads of the three targets). With
    the guard off, 9 damaged the bucket; with the guard on, the guard itself refused each of the 9, with the bucket
    byte-identical. The tenth crashes inside tethys-utils (`TypeError`) before any upload.
- **Cutover (2026-12-05/06).**
  - **Mike's steps:** he created `tethys-ts/tethys-extraction-envlib` on GitHub and committed and pushed the code
    (`390070f`, 2026-12-06 11:51 NZDT, the code the image was built from), built and pushed image `0.1`, created the secret `tethys_feed_gdc` from
    `gdc-env-raw`'s bucket key and Sentry DSN, removed the stack `gdc-env-raw`, and deployed the stack
    `tethys-extraction-envlib`.
  - **Deployment, checked read-only on `uswest11`:** the `gdc` service is on `envlib_api_edge`, and swarm-cronjob
    registered it at 22:52:49 UTC (`45 * * * *`).
  - **The first two runs** (23:45 and 00:45 UTC) both completed, each with
    `-- guard: the staged objects keep every dataset, station and chunk tethys held…`. The first wrote 29, 29, 33
    and 57 stations, with `last_value` newest at 2026-12-06 00:00.
  - **`checks/compare.py` on live tethys** at 01:13 UTC: PASS. Of 25,017 envlib values (4,899 + 4,928 + 5,557 +
    9,633), none missing or differing; every baseline dataset and station listed; every station's first value where
    it was.
  - **A tethysts read of `last_value`** (Hikuwai at Willowflat, Waipaoa at Waipaoa Station): newest value at
    2026-12-06 00:00, 685 rows from 2026-11-07 12:00. The history is intact.
  - Log: `~/data/tethys-feed-rehearsal/logs/first-runs-20261206T0113.log`.
- **The first day of unattended runs (checked 2026-12-07 01:23 UTC, read-only).** swarm-cronjob started all 26 runs from
  2026-12-05 23:45 to 2026-12-07 00:45 UTC, with no skip; every task the swarm still kept exited 0, and a read at
  2026-12-06 19:22 UTC saw the guard pass on each kept task. `checks/compare.py --transfer gdc` passed at 19:22 UTC and
  again at 01:23 UTC, after the runs that follow the 12:35 UTC deep run (0 of 25,017 envlib values missing or
  differing).
- **The alert (2026-12-07).** Mike ran `feed.py --transfer alert-check-20261207 --secret ~/.envlib/tethys_feed_gdc.yml`
  from his machine: it fails with `FeedError` right after Sentry starts, before any read or write, and the feed's Sentry
  project (the old GDC extraction's) emailed him. That closed the item "The envlib→tethys feed over a day of
  unattended runs, and its alerts" (`OPEN_WORK_DONE.md`).

## MDC (2026-12-07)

Moved from the tracker item on 2026-12-08, verbatim. The survey and the site decisions are in
`envlib-ingest-mdc/assessment/README.md`.

MDC's raw tethys datasets are in `gwrc-env` by mistake (its `env-raw/parameters.yml` was copied from GWRC's; Mike, 2026-12-07), next to GWRC's raw datasets, while `mdc-env` holds MDC's weekly QC datasets. The feed refuses two transfers on one bucket, so MDC cannot join the feed on its own as GDC did. **Ruling (Mike, 2026-12-08):** tethys's MDC data stays in `gwrc-env`, and the feed takes MDC and GWRC together once GWRC's envlib ingest is live (one transfer for the bucket, which needs the feed to take two version dates); until then MDC's tethys extraction keeps running. **MDC rulings (Mike, 2026-12-07):** envlib uses the `mdc-env` bucket; only MDC's own sites are used, and their licence is CC BY 4.0 (no MDC site carries a `DataLicense`, so the site rule cannot be GDC's: `RecordingAuthority1` names MDC at most sites, and NIWA at 80 of the 189 rain sites).

### Setting up MDC (2026-12-08)

No plan for MDC itself: it is GDC's pattern with MDC's config, and the condition was no toolkit change (Mike agreed,
2026-12-08: a plan would defeat the purpose of the generic ingester). Instead, a local gate before `create`: the
dry run, a full `--local` build and backfill, and a comparison with tethys's MDC hourly data. The repo
`envlib-ingest-mdc` (uncommitted) holds the config, `stations.py` and its generator, the scripts, and the checks. The
evidence is in `~/data/mdc-gate-2026-12-08/`.

- **Site rule.** `RecordingAuthority1` of `MDC` or `MDC-ESM`, plus two rain gauges without an authority (Mike).
  `MDC-WM` marks consent holders' water meters (GISTag `Water Meter`, a private consent holder as SecondSynonym),
  so it is third-party data. Bores (a well number or the word "Well" in the name) and lakes are left out of stage,
  as MDC's tethys extraction did. Kept: 36 flow, 50 stage, and 30 rain sites.
- **Clock.** Fixed NZST: no hole or repeat across either 2026 daylight-saving change, and the newest stamp sits
  just behind NZST.
- **Raw cache.** 115 series estimated, 83 cached (the rest ended before the window), 0 failures, 286 requests,
  0.070 GB, from 2026-10-08T20:54 UTC.
- **Decisions (Mike).** Flow and stage at GDC's 10-min mean (every active site logs every 5 min). Rain hourly only.
  Stage's QC top is 100 m because MDC's levels are on the NZVD2016 datum (Taylor River at Dam reads 54.92 m). The
  deep sweep runs at 13 UTC, an hour after GDC's.
- **Gate against tethys** (`checks/tethys_compare.py`, joined on station_id). Flow and stage pass. Over the last 7
  days, where both fetched fresh, they agree at all but the still-filling newest hour. Older flow differences sit
  where stage agrees (MDC's rating revisions after tethys fetched, as at GDC). Tethys's own defects: its stage at
  Taylor River at Dam and Are Are Creek overflows int16 (54.92 − 65.536 = −10.61), it fills an MDC outage at Taylor
  River at Hutcheson Street (no readings 2026-10-21 00:30 to 08:00 UTC), and its Spring Creek at Motor Camp stopped
  in August.
- **Rain fails.** MDC's gauges log each bucket tip as it happens (0.5 mm, 0.551 mm at Rai Falls) with a 0 reading
  every hour or quarter hour, and the toolkit's sum keeps 996 of tethys's 2,300 wet hours (1,224 mm against 4,207
  mm) at all 26 gauges. No slot setting helps (the station's slot, none, 1 min). Read in
  `intervals.subhourly_series`, not isolated by experiment: the gap rule (3 × the local median spacing) treats the
  quiet stretch after a run of tips as an outage.
- **Doctors Creek at Battys Road** serves flow of 113–122 under `m3/sec` for a small creek: L/s mislabelled (Mike).
  The toolkit has no per-site unit correction, so the site is left out for now.
- **Hold (Mike, 2026-12-08).** MDC goes live with all its datasets once the toolkit changes are released: OPEN_WORK
  "Tipping-bucket rain and other Hilltop gaps found at MDC". The steps are in `envlib-ingest-mdc/README.md`, "Going
  live". Done already: the swarm secret `mdc_toml` (Mike). Not yet checked: that MDC's B2 key can write.
- **For the feed, later.** Tethys stores MDC's stage as int16, so a stage above 32.767 m overflows (Taylor River at
  Dam, Are Are Creek). The envlib→tethys feed will write those values into the same products, so the overflow
  stays until tethys's encoding for MDC's stage changes or those stations are left out of the feed.
- **For `mdc-flow-forecasts`.** Its third rain input, Wairau at Narrows (SiteID 2309), has had no reading since
  2025-09-16 09:00 NZST, nor has Wairau River at Narrows stage. The server still lists the site as active.

### MDC live (2026-12-09)

The toolkit changes MDC waited for were planned, reviewed and released as 0.12.0 (closed tracker item "Tipping-bucket
rain and other Hilltop gaps found at MDC"). Plan review `mdc-gaps-plan-1` and code review `mdc-gaps-code-1` (Fable +
Sonnet; reports, syntheses and Mike's rulings in `~/git/ai-review-harness/results/`). Evidence scripts and their
results: `planning/mdc/README.md`.

- **What 0.12.0 changed for MDC.** Rain is summed as events (each tip, with heartbeats as the liveness signal;
  `max_gap` 2 h, Mike). Doctors Creek is back with a unit factor of 0.001. The assessment judges flow and stage by
  the mean's fit rule and flags event logging. MDC's config, like GDC's, is built with `hilltop_council.datasets` and
  `hilltop.site_rule`; `stations.py` comes from `hilltop_council stations`.
- **Release.** 0.12.0 on PyPI 2026-12-08 19:05 UTC; the wheel equals the source. Base image 0.12.0 (Mike).
- **GDC moved first.** Config on the helpers: six definitions identical to HEAD's, every key and id; the site rule
  equals the old one on 195 saved rows. Image `-gdc:0.3`, redeployed by Mike; its 08:35 NZST run updated all six.
- **MDC's gate** (`~/data/mdc-gate-2026-12-09/`). Raw cache refreshed (83 series, 0 failed, 286 requests). Tables:
  MDC's plus Doctors Creek (flow 25, stage 32), every start 2026-10-09T00:00. Against tethys: rain 37,087 of 37,466
  shared hours equal, the 379 others classed by `checks/tethys_compare.py` (tethys's rounding 139, its 7-day window
  edge 50, tip sizes recalibrated since tethys fetched 146, code-300 values 29, other 15 against a ceiling of 30);
  flow and stage over the last 7 days 4 of 3,507 and 33 of 4,663 hours unequal (yesterday's passing gate: 93 and
  118).
- **Go-live.** `create` by Mike; the five history backfills by Claude at Mike's request (`--stations all`, from
  `HISTORY_START`; one precipitation run failed at its first SiteList request, an empty answer from MDC's server,
  and passed on retry); `kept_existing_differs` 0 throughout (`~/data/mdc-backfill-2026-12-09/`). Stack
  `mdc-env-envlib` deployed by Mike, cron at :39 (Mike: after MDC's readings for the hour arrive, before the feed at
  :45). First run 20:39 UTC: all five datasets updated, the hour just ended published, about 6.5 min long.
- **For the feed, later.** MDC's run ends at about :45, when the feed starts; when MDC and GWRC join it, move one of
  the two a few minutes.
- **Log noise.** Each run logs 231 SiteList entries with neither a SiteID nor coordinates as SiteID warnings (OPEN_WORK
  "Sites with neither a SiteID nor coordinates are logged as SiteID problems every run"; Mike: next release).

## GWRC (2026-12-09)

The plan (one Fable plan review `gwrc-plan-1`, one Fable code review of the gate `gwrc-gate-code-1`; reports,
syntheses, and Mike's rulings in `~/git/ai-review-harness/results/`) was written before the survey was committed,
against the item "Survey each remaining Hilltop council before its plan". The survey and the site decisions are in
`envlib-ingest-gwrc/assessment/README.md`; the reasons for each setting are in its `config.py`; the evidence scripts
and their results are in `planning/gwrc/` (its README).

- **What GWRC needed from the toolkit.**
  - 0.12.1: GWRC labels flow `m³/sec`, which 0.12.0 refused at every site; a per-series site exclusion, so the lake
    and wetland sites' rain gauges stay in rain while their levels leave stage; SiteList entries without coordinates
    no longer logged as SiteID problems.
  - 0.12.2: GWRC's server answered bursts of MeasurementList requests with empty lists (two bursts on 2026-12-09, of
    about 50 and 23 sites). An empty list is now a failed request, not a refusal, and a failed request leaves the site
    unchecked in the run rather than refused and alarmed (the code review's finding 9). The cache estimate no longer
    samples series outside its window.
  - Both releases: the wheel equals the source; base images by Mike.
- **Site decisions (Mike, 2026-12-09).** Every GW-authority site under CC BY 4.0 (GWRC's Legal page default; a third
  of the active sites carry no `DataLicense`), including the joint authorities `GW-Western/Niwa`, `GW-Western/WWL`
  and `MetService/GW-Western`; `GW-Eastern/Fire Index` out. Bores and backup loggers out of every series; 16
  non-river stage sites out of stage only; two dead flow sites out of flow (459, 1503: every request fails). Kept:
  49 flow, 76 stage, and 77 rain sites. Per-site measurement names (8 sites) are deferred to their own toolkit item.
- **Rain.** All 80 GW gauges log tips as events (0.2 or 0.5 mm) with zero readings that lapse: some gauges are quiet
  over 2 h every night, and on 2026-11-25/26 the zeros stopped for 7-20 h while tips went on. MDC's largest silence
  starts the same night (2026-11-26 02 UTC). Over 60 days, `max_gap` 2 h leaves 55 of 12,043 wet hours absent and 3
  h 53; 3 h stores 250 more dry hours. Mike chose 3 h (`LEAD_HOURS` 3).
- **Interval.** 15 min, not 10: 30 of the 73 fitting flow and stage sites log every 15 min (Mike). Stage QC top 150 m
  for Waipoua River at SH2 Bridge (113 m on an elevation datum); flow keeps its 0 floor (Turanganui at Te Rata Rd
  serves slightly negative flow and stays empty until it turns positive).
- **The gate.** Moved into tethys-extraction-envlib (`checks/gate.py`, `compare.py --gate`), replacing GDC's and
  MDC's copies (MDC's in git at `df6a5e1`; GDC's kept in `checks/a5/` as the record of its step A5). The code review
  found the first version passing wrong rain (doubled, shifted, or lost) and empty comparisons; all nine findings
  were fixed.
  The gate reproduces MDC's 2026-12-09 gate exactly.
- **GWRC's gate** (`~/data/gwrc-gate-2026-12-09/`; local build on 0.12.2, `create` first stamp 2026-12-02T03:00).
  - Rain passes every criterion: envlib equals the sum of its own raw readings in every hour; "other" 14 against a
    limit of 57; no wet hour absent while the logger was alive (all 952 absent hours in silences, 76 % on
    2026-11-25).
  - Flow and stage pass with four `--known` stations: Waipoua at SH2 (tethys's int16 stage wraps twice at 113 m:
    -131.072 m), and Pouaruhe, Pounui Lagoon, and Waipoua at Colombo Rd (tethys's unweighted hourly mean at 15-min
    loggers stamping off the quarter hour; at most 15 mm, 7 mm, and 0.016 m³/s). Recent unequal hours: flow 8 of
    7,212, stage 4 of 10,718.
  - All 12 planted defects caught on GWRC's data; the 3 documented limits pass.
- **Freshness** (2026-12-09 04:14 UTC). Median newest reading 13-14 min behind; 40 Wairarapa sites report in
  batches hours apart. Cron at :30 (Mike); `UPDATE_HOURS` stays 6, so a batch station's oldest hour can wait for the
  daily sweep (Mike: not a real-time use).
- **Go-live.** `create` by Mike; the five history backfills by Claude at Mike's request (`--stations all` from
  2026-10-11, every one first time, `kept_existing_differs` 0; `~/data/gwrc-backfill-2026-12-09/`). Stack
  `gwrc-env-envlib` deployed by Mike, cron :30. First run 04:30 UTC: all five datasets updated, the last written at
  04:42:21 (about 12.5 min).
- **GWRC's server** has failed some requests in bursts since about 2026-12-07, which matches tethys's GWRC
  extraction failing often in those days (Mike): empty MeasurementLists, an empty SiteList, and a gateway timeout
  answered with an HTML page.
- **For the feed, later.** GWRC's run ends near :43 and MDC's near :45, when the feed starts: one or both move
  earlier, or the feed later. When the feed replaces tethys's GWRC extraction, the tethys stations envlib leaves out
  stop updating (third parties, dead sites, the non-river stage sites, the per-site-name sites). Settled in "MDC and
  GWRC join the feed": the feed waits for envlib's runs, and the stations that stop updating were confirmed.

## MDC and GWRC join the feed (2026-12-09/10)

The plan (draft 2), its evidence and the scope's secret sweep are in `planning/feed-gwrc-mdc/` (its README). The plan
review is round `tethys-feed-gwrc-mdc-plan-1` (Fable + Sonnet; both reports, the synthesis and Mike's rulings are in
`~/git/ai-review-harness/results/`). The code is in `tethys-extraction-envlib`; its README holds the operation.

- **The shape.** One row, `gwrc` (named like GDC's: row, service `gwrc` and secret `tethys_feed_gwrc`, Mike
  2026-12-10; the bucket is `gwrc-env`), with two groups by tethys version date: MDC's (2023-03-20) first, then
  GWRC's (2022-06-21). They are written one after another in one process, each with its own baseline and guard; one
  group's failure does not stop the other. GDC's row moved to the same shape.
- **Always after envlib (Mike, 2026-12-09).** Before a group is written, each of its collections must have published
  the interval ending at the top of the hour, which only that hour's envlib run can do. The feed reads this from the
  API's `/collections/{id}`; the API's mirror updates a catalogue entry only after the dataset's index. One deadline
  (`WAIT_MINUTES`, 30) runs from the start, and a ready group is written at once. Cron :47, timeout 45 min.
- **What the review changed** (the synthesis's table, all adopted, F6 in a leaner form):
  - a timeout kill was caught as an ordinary error and the run uploaded anyway, in GDC's service too; it is now
    `FeedKilled`, a `BaseException`;
  - the rehearsal could not judge two groups, so its pass rule is now per group, and its clean check uses
    `compare.py`'s own comparison;
  - the forecast claim was wrong. The forecasts read the newest tethys value, so the MDC forecast now starts from the
    last complete hour, an hour earlier than before (Mike: envlib's way is the correct one);
  - the wait is per group, with MDC first;
  - the three int16 stage stations are a named `known_unequal` skip in `compare.py` (a wrap anywhere else already
    fails check c).
- **Rulings (Mike, 2026-12-10).**
  - Doctors Creek's older tethys values (about 115, L/s mislabelled) stay.
  - GWRC `last_value` an hour older at about half of its stations is accepted.
  - 52 active stations stop updating: the 51 envlib leaves out by earlier rulings, plus Turanganui (negative flow).
    The six 24H products go stale.
  - The cutover checks are as planned.
  - Sentry is the old GWRC extraction's project.
- **The deep runs** (2026-12-09): MDC's ended at 13:48:02 and GWRC's at 14:44:39. Ordinary runs ended by :44:48. A
  feed at :47 therefore waits about 2 min on MDC's deep hour.
- **Rehearsals** (logs in `~/data/tethys-feed-rehearsal/logs/`):
  - **GDC on the new code** (`gdc-full-20261209T1758.log`): the clean run in 25 s, 0 missing or differing. Of 10
    failure modes, 9 damage the bucket with the guard off, and the guard stops each one. The kill and the two wait
    modes pass, and the self-test catches all 12 planted defects.
  - **`gwrc`** (then still named `gwrc-env`: `gwrc-env-full-20261209T1819.log`; seed of 491 live objects, 14.5 MB,
    taken 17:49 UTC): the
    clean run in 53-58 s, 0 missing or differing in all eight products, and every seed row outside the window
    unchanged.
    - The three int16 stations hold envlib minus 65.536 m (Are Are Creek, Taylor River at Dam) and minus 131.072 m
      (Waipoua at SH2), with no blanks, as predicted.
    - Of 20 failure modes, 18 damage the bucket with the guard off. With the guard on, each leaves the failed group
      unchanged, and the other group is written and equals envlib.
    - The kill passes, and so do both wait modes (held for the cap, MDC's group is written after GWRC's).
    - The self-test catches all 12 planted defects.
  - **Mutants** (`checks/feed_mutants.py`, `feed-mutants-*.log`): 6 of 6 killed, each by the mode meant for it. Each
    selection passed on the unmutated copy first. The six:
    - group 2 skipped after a group-1 failure;
    - `FeedKilled` caught by the isolation handlers;
    - one wait for the whole row;
    - the wait target at HH:00 for hourly collections (killed by the clean run's no-wait rule, because the proxy
      shows each collection's end no later than envlib does);
    - the wait removed;
    - the poll result ignored after the first answer.
  - **A defect in the check, found by the rehearsal.** The planted "perturbed value" first passed in the `gwrc` row. It
    had perturbed Clarence River at Jollies, a station envlib does not carry, which check c never compares. The plant
    now picks a row envlib holds.
- **The baseline for the cutover check:** `checks/baseline-gwrc.json`, live tethys at about 17:48 UTC on
  2026-12-09 (14 datasets).
- **Code review, round `tethys-feed-gwrc-mdc-code-1`** (Fable alone, 2026-12-10; synthesis and Mike's rulings in
  `~/git/ai-review-harness/results/`). It found no path to damaged reader data. It refuted three claims by
  execution, and all its fixes were adopted:
  - a SIGTERM inside a tethys-utils read was swallowed by tethysts' bare `except:` (already true at HEAD). The
    handler now sends Sentry a message at once and records the kill, and checkpoints raise it again, the last just
    before the upload;
  - the rehearsal could not judge the wait. A pre-run mode now has every collection where it stands before this
    hour's run, and a non-first `step` collection of group 2 is held back;
  - on one hour MDC's run published until 23:50:30. The cron stays :47, since the wait covers such hours (no cap-out
    alarm: Mike asked, and every cause of a cap-out but a slow envlib run already raises its own alarm).

  New with the change and fixed: an unreadable `/collections` document dropped its group for the run. It now counts
  as not yet published. Also fixed:
  - the self-test's plants are now in every group;
  - at a `known_unequal` station a missing hour now counts;
  - a group's failure now sends its traceback;
  - the compose tag is now `0.2`;
  - the interval and local-host refusals were tightened.

  No re-review (Mike). The deviation from the plan (one deadline instead of a cap per group) is described in
  "Always after envlib" above.
- **After the code review's fixes** (2026-12-10, logs `gwrc-env-full-20261210T0029.log`, `gdc-full-20261210T0126.log`,
  `feed-mutants-20261210T0149.log`):
  - **`gwrc` (then `gwrc-env`): PASS.** The clean run took 52 s. Of 20 failure modes, 18 damage the bucket with the guard off, and
    the guard stops each one.
    - Both kill placements pass. Inside tethys-utils' read, the run exits 1 with the bucket unchanged.
    - All four wait modes pass. In the mode before this hour's run, all 8 collections were named.
    - The self-test passes, with plants in both groups.
  - **GDC: PASS.** Of 10 failure modes, 9 damage the bucket with the guard off, and the guard stops each one. Both
    kills and all four waits pass.
  - **Mutants: 10 of 10 killed**, each selection passing on the unmutated copy first.
- **Cutover (2026-12-10).**
  - **Mike's steps:** committed and pushed the feed (`f26b4ff`); built and pushed image `0.2`; created the secret
    `tethys_feed_gwrc`; removed `mdc-env-raw` and `gwrc-env-raw`; redeployed `tethys-extraction-envlib`.
    swarm-cronjob registered `gdc` (:45) and `gwrc` (:47) at 03:21 UTC.
  - **The image was built before the row's rename.** At `f26b4ff` the row is still `gwrc-env`, and the deployed
    service runs `--transfer gwrc-env`. The rename to `gwrc` (row, swarm command, baseline file, mutants) is in the
    working tree, so the next deploy must ship the image and the swarm file together.
  - **First runs:**
    - `gdc` 03:45:00–03:46:23 and `gwrc` 03:47:00–03:49:49, both exit 0, and neither waited;
    - the guard passed for each group, and MDC's group was written first;
    - the newest hourly label was 02:00, and `last_value` was at 03:00.
  - **Stations envlib holds no value for in the window** (skipped by the feed): Turanganui River at Te Rata Rd
    Bridge (flow), and Floodway at Jenkins Dip and Whakatikei River at Dude Ranch, whose tethys records already
    ended on 2026-11-23 and 2026-10-12.
  - **`checks/compare.py` on live tethys** at 04:00 UTC: `gwrc` PASS, 0 missing or differing in all eight products,
    with no stale-entry warning; `gdc` PASS. Log: `~/data/tethys-feed-rehearsal/logs/first-runs-gwrc-*.log`.
  - **tethysts read-back:** MDC `last_value` at Wairau at Barnetts Bank and GWRC's at Hutt River at Taita Gorge hold
    their history from 2025-11 to 2026-12-10 03:00.
  - **The MDC forecast's next run** (03:55 UTC, the first on fed data) exited 0.
- **The first day live (2026-12-10, checked at 09:20 UTC).**
  - Every feed run exited 0 (`gdc` and `gwrc`, 03:45 to 08:47), and the guard passed for every group. The MDC
    forecast's 03:55 and 06:55 runs exited 0.
  - **GWRC's Hilltop server failed two of GWRC's envlib runs:** at 04:30 (SiteList read timeouts) and at 08:30 (3
    sites failed in a row). Each time, the feed wrote MDC's group at once, waited the cap for GWRC's group and wrote it
    at about :19, naming the collections that had not published.
  - **`compare.py` at 09:00 failed while the 08:47 run was still waiting.** Envlib was ahead of tethys for GWRC's
    flow (70 missing, 2 differing): the documented case, a check run during a wait.
  - **At 09:20, after that run,** every value matched in all eight products. Only check e failed, for GWRC's stage
    and rain: envlib itself held them only to 06:00, so their staleness comes from the source, not the feed. Logs:
    `compare-20261210T0900.log`, `compare-20261210T0920.log`. The four new ones are a group
    waiting for its first collection only, a target an hour too lenient, the kill checkpoints removed (caught by the
    kill inside tethys-utils' read: the run went on and wrote both groups) and an unreadable document dropping its
    group.

## Flaky Hilltop servers: what happens, and where (2026-12-11)

GWRC's Hilltop server has failed requests in bursts since about 2026-12-07, which shaped the toolkit's 0.12.2 and
the feed. This section says what each layer does when a council's server misbehaves, and points to where each rule
lives. The rules themselves are in the code and READMEs named, not here.

**What a failing server looked like at GWRC:**
- empty MeasurementLists for a burst of sites (two bursts of about 50 and 23 sites on 2026-12-09);
- an empty SiteList;
- a gateway timeout answered with an HTML page;
- SiteList reads timing out (120 s each, tried four times) until hilltop-py gives up with "The Hilltop request tried
  too many times...the server is probably down" (2026-12-10, 04:30 and 08:30 UTC).

**The envlib ingest (toolkit).**
- **A failed request is not a refusal.** An empty MeasurementList, an HTML page or a timeout is a failed request,
  which says nothing about the site. The daily check leaves such a site in the run, unchecked, and names it in one
  warning (`HilltopAdapter.check`, `hilltop.py`). It is never refused and alarmed as if the site had stopped serving
  data.
- **One dead site does not stop a series; a dead server stops the run.** `max_consecutive_failures` (default 3)
  sites failing in a row, or failures at more than half the sites, raise (`HilltopSource.fetch_many`,
  `HilltopAdapter.check`). The runner then stops the later datasets of that run, since they would fail too
  (`runner.Fetcher.stopped`). Each failed dataset sends its own Sentry event.
- **The cache pull and the assessment** skip a failed site, name it at the end, and stop on a streak
  (`hilltop_council.cache_jobs`, `cache_estimate`). Re-pull the sites a `cache` run names as skipped.
- **Healing needs nothing from an operator.** A missed hour is fetched again by the next run, whose window covers the
  last `UPDATE_HOURS` (6 at GDC, MDC, and GWRC; each council's `config.py`). A longer outage is healed by the daily
  sweep of the last `DEEP_DAYS` (7) at `DEEP_UTC_HOUR`. Only an outage longer than that needs a supervised backfill.
- **A run can take longer than usual** before it fails (four 120-s timeouts per request; GWRC's failed runs took
  9-10 min). Nothing downstream depends on the run's length, because the feed waits on what was published.

**The envlib→tethys feed (`tethys-extraction-envlib`).**
- **It waits on what envlib published, not on the clock.** A group is written once each of its collections has
  published the hour, or at the 30-min cap with what envlib holds (README, "How a run works", step 1). When GWRC's
  envlib run failed, MDC's group was written on time, and GWRC's at about :19.
- **An unreadable `/collections` document** only delays its group.
- **A run killed by its timeout stops**, even when the kill lands inside a tethys-utils read that swallows it
  (`check_killed`). A hung read is the case the timeout exists for.
- **The guard** refuses an upload that would lose anything, whatever caused the failed read (README, step 6).
- **Catch-up is automatic.** Each run rewrites the last 170 h, so whatever envlib heals reaches tethys within the
  hour.

**Where it alarms, and where it does not.**
- A failed envlib run alarms in the council's own Sentry project (the DSN in the member toml's `[sentry]`, or
  `SENTRY_DSN`; `runner.main`).
- The feed raises only when a product's newest value is more than 3 hours older than its start, so it catches an
  outage longer than about 3 hours. A run that waits out the cap raises nothing by itself (Mike's ruling,
  2026-12-10; synthesis of `tethys-feed-gwrc-mdc-code-1`, F4).
- `checks/compare.py` run while the feed is still waiting can fail on timing alone: envlib is then ahead of tethys
  for the collections already published (2026-12-10 09:00 UTC; the same check passed at 09:20). Run it again after
  the feed's run has ended.

**When a council's server misbehaves, check, read-only on the swarm:**
1. `docker service ps <council>-env-envlib_task`, and each task's state with `docker inspect`: a failed task
   (`exit 1`) is a failed envlib run.
2. `docker service logs --timestamps <council>-env-envlib_task`, grepping for "timed out", "server is probably down"
   and "FAILED", to see which request failed.
3. The feed's log for the same hour (`tethys-extraction-envlib_<row>`): "has not published … after 30 min" names the
   collections it gave up waiting for.
4. The next hour: both should be back to normal with no action. Nothing needs re-running unless the outage outlasts
   the `DEEP_DAYS` sweep.

## TDC and TRC (2026-12-11)

Tasman District Council and Taranaki Regional Council come next, together, after HRC was found unreachable from the
swarm (its tethys extraction has failed every run since about 2026-12-10 03:47 UTC; its server answers from New
Zealand but times out from the swarm, as HBRC's does). Both surveys are in the council repos (`envlib-ingest-tdc`,
`envlib-ingest-trc`, `assessment/README.md`); the evidence scripts are in
`planning/tdc-trc/` (its README).

- **No plan** (Mike, 2026-12-11): both are config-only councils on toolkit 0.12.2, so each follows MDC's path (a local
  gate against tethys before `create`). A toolkit change found by the assessment would get its own plan.
- **Rulings (Mike, 2026-12-11).** Owners `tdc` and `trc`, the sibling councils' abbreviations (the repos, tomls and
  stacks follow). Nelson City Council's sites on TDC's server are taken as TDC's: Nelson has no Hilltop server of its
  own. Neither server carries a `DataLicense`. Both councils' published terms amount to CC BY 4.0, and that licence
  applies to every site used. A consent holder's compliance records on a council's server are left out, even a
  river level (STDC's two water-supply intake sites on TRC's server), as MDC's consent holders' water meters were.
- **What the surveys found.** Both servers answer from the swarm. Units are in the toolkit's table (TDC `m3/sec` and
  `mm`, TRC `m³/sec` and `m`). TDC's clock is fixed NZST; TRC's could not be tested across a daylight-saving change but
  reads NZST in daylight time. TDC's sampled rain gauges log tips as events, TRC's log 1-min totals. Both tethys
  extractions write GDC's seven products and use the server's own site names (TDC's carry the `HY ` prefix).
- **Site decisions** are in each `config.py`, reviewed and approved by Mike on the map
  (`assessment/sites-proposed.geojson`, 2026-12-11). The councils' recording authorities are less tidy than MDC's or
  GWRC's: TDC writes its own three ways, and a third of TRC's active river sites carry no authority, so they are
  listed by SiteID.
- **Assessment decisions (Mike, 2026-12-11).** TDC: 10-min flow and stage (40 sites fit 5 and 10 min; 15 min adds four
  stage sites logging every 15 min), rain hourly only as events with `max_gap` 3 h. TRC: 10-min flow, stage and rain
  (TRC logs 1-min rain totals), and two more sites out of stage: Motunui M39 at Weston W3 (a bore level, RiverNumber
  `GND0213`) and Piakau 2 u/s Airport Farm (a water-quality site whose stage reads about 0 m). 60-day caches pulled
  2026-12-11 (TDC 143 series, TRC 136, none failed); `HISTORY_START` 2026-10-13 for both.
- **The gate** (`~/data/tdc-gate-2026-12-11/`, `~/data/trc-gate-2026-12-11/`; built by
  `planning/tdc-trc/gate_build.sh`).
  It needed changes in tethys-extraction-envlib (2026-12-11, Mike: no plan). TDC's tethys rain is 0 mm, and the
  planted "every wet hour removed" passed, so lost rain is now also judged from the raw record. TRC's dump was refused
  for want of a `max_gap`, so slot-logged rain is judged by each gauge's slot.
- **Code review `tdc-trc-gate-code-1`** (Fable alone; report, synthesis, and Mike's rulings in
  `~/git/ai-review-harness/results/tdc-trc-gate-code-1/`). It rebuilt both councils' hourly rain with the toolkit's
  own code: identical to the local builds in every gauge-hour. It found my criterion-2 bound letting wrong rain pass
  under a stale cache, two edges of the slot coverage rule, 15 of 26 mutants of the new lines surviving, and
  `gate_plants.py` counting plants caught by prefix. Fixed by Mike's ruling, except the slot edges (documented as
  limits in `gate.py`): criterion 2 judges every hour but the build's newest and fails on a stale cache; the two
  halves of criterion 3 carry their own messages; a case per surviving mutant; plants judged by what they add to the
  unplanted run. Self-test 0.5 s; 67 of 67 mutants killed.
- **The gate's results** (`gate-final.json` and `logs/*-final.log` in each gate folder). On both councils envlib equals
  its own raw sums (criterion 2), no wet and alive hour is missing (criterion 3), and 13 of 13 planted defects are
  caught with the documented limits holding. What still fails is tethys's own extractions, and Mike ruled these
  explained (2026-12-11), so go-live rests on criteria 1-3 and TDC's 5:
  - **TDC rain against tethys (criterion 4).** Tethys's TDC extraction tests `MeasurementName != 'rainfall'` in lower
    case, so it multiplies `Rainfall` (mm) by 0.001 as if it were stage, and every hour stores as 0, the 24H product
    too, since the product began (2025-11-12). The last wet hour, 2026-08-15, is one site serving rain 1000 times too
    large (Page Wetland Top Inflow).
  - **TDC flow and stage pass with three `--known` stations.** TDC re-rated Wangapeka at Walter Peak after tethys
    fetched (stage equal; tethys equals envlib in the 9 hours its runs reached since). Motueka at Norths Br (15-min) and
    at Tapawera Br (sporadic) differ by tethys's unweighted hourly mean.
  - **TRC flow, stage, and rain against tethys (criteria 4, 5).** Tethys's TRC extraction builds each run's start from
    a UTC clock and passes it to Hilltop, and Hilltop reads it as NZST. Every hourly "6 h" run therefore starts 18 h
    back at :45 and overwrites that hour with a partial mean. The daily 7-day run at 12:45 UTC repairs all but its own first
    hour (00:00 UTC). So the unequal block (2026-12-09T19 to 12-10T07) is as long as the number of runs since 12:45 UTC,
    and the 146 "other" and 160 "window edge" rain hours are the same partial hours. TRC's server serves the same data
    as before; my first reading ("another version") was wrong. Mangatete 2 at Saunders Rd's flow is `--known` (tethys's
    unweighted mean at 60-300 s spacing).
  - Neither tethys extraction is fixed: both are retired when their council joins the envlib→tethys feed (Mike).
- **Go-live (2026-12-13/14).** `create` by Mike. TDC's first failed: its member toml's `db_url` and `db_key` named
  different paths, so envlib's pre-register check read the db object at the wrong one and refused. The orphaned push
  was deleted (`planning/tdc-trc/delete_orphan.py`, run by Claude at Mike's request), and Mike set both to
  `envlib/tdc-env` and reran `create`. The first swarm run then failed with a UUID mismatch: the swarm secret still
  held the old toml. Mike recreated it, and the 20:30 UTC run updated all five datasets. TRC went through first
  time. Stacks `tdc-env-envlib` (cron :30) and `trc-env-envlib` (:29). History backfills by Claude at Mike's request,
  in parallel (`--stations all` from 2026-10-13, `--end` the first stamp plus one interval): all eleven exited 0
  with `kept_existing_differs` 0, about 5 min per council (`backfill-live.log` in each gate folder). Every dataset
  starts 2026-10-13 in the API. Next: each council's row in the envlib→tethys feed.

### TDC and TRC join the feed (2026-12-14)

No plan, by Mike's agreement: the feed needed no code change. The evidence and the rehearsal logs are in
`planning/feed-tdc-trc/README.md`.

- **The rows.** `tdc` (bucket `tasman-env`) and `trc` (`trc-env`) are each one group at version date 2022-07-01.
  Each feeds hourly flow, stage, and rain, and `last_value` from the 10-min flow (`step: PT1H`). Every fed station was already in
  tethys under envlib's name, and no stage reaches int16's limit, so no product has `known_unequal`.
- **Accepted by Mike:** the tethys stations envlib leaves out by the site rulings stop updating (`profile.log` names
  them), and so do the six 24H products. TDC's tethys rain stays 0 mm from 2025-11-12 to the first run's window, and
  TRC's older partial-hour means stay; no repair of history.
- **Rehearsals:** both PASS (clean run, 10 failure modes with the guard refusing each, kill and wait modes, and
  `compare.py --self-test`). A rehearsal startup flake was fixed: its wait for moto now retries on a read timeout.
- **Cutover (Mike, 2026-12-14).** Image `tethys-extraction-envlib:0.3` (all four services); secrets
  `tethys_feed_tdc` and `tethys_feed_trc`, built by `planning/feed-tdc-trc/make_secrets.py`; `tasman-env-raw` and
  `trc-env-raw` removed. Crons: `trc` at :39 and `tdc` at :40. The first runs (01:39 and 01:40 UTC) exited 0 with the
  guard passing, and `checks/compare.py --transfer tdc` and `--transfer trc` pass on live tethys: no envlib value in
  the window missing or different, and no station or row lost against the baselines (logs in
  `planning/feed-tdc-trc/README.md`). `gdc` and `gwrc` ran on 0.3 with exit 0.

## ES and WCRC (2026-12-15)

Environment Southland (ES) and West Coast Regional Council (WCRC) were surveyed together. ES is config-only and goes
first. WCRC serves flow and stage under sensor names (`Flow (bubbler 1)`, `Stage (radar)`), so it waits for the
toolkit item "Per-site measurement names" (Mike, 2026-12-15). The survey's scripts and their results are in
`planning/es-wcrc/README.md`; ES's survey, site decisions, and assessment are in `envlib-ingest-es/assessment/README.md`.

- **Rulings for ES (Mike, 2026-12-15).** Owner `es`. CC BY 4.0: most of ES's sites carry it as their Hilltop
  `DataLicense`, and LAWA states it for all the data it republishes. Sites approved on the map. Few are left out: NIWA's
  and AgResearch's rain gauges, Milford Sound, and an estuary and a lagoon from stage. Four rain gauges whose
  SiteInfo cites a NIWA site number are ES's: none is near an envlib ESNZ station. 10-min flow and stage; rain hourly
  as events with `max_gap` 3 h. Stage's encoding top 1000 m. ES's levels at 13 sites are elevations (each within 13 m
  of its SiteInfo `Altitude`; Mataura River at Gore names "MSL Bluff 1955"), so the stage dataset mixes those with
  local gauge datums, as ES serves them.
- **10-min rain waits for the toolkit.** Mike chose it, and ES's 5-min heartbeat supports it (the 10-min event sums add
  up to the hourly ones in all 58,994 complete hours of the cache). But toolkit 0.12.2 refuses an event-logged series
  feeding a subhourly dataset, so it is the tracker item "Subhourly sums of event-logged rain".
- **A `--local` run needs a member toml.** The runner reads `ENVLIB_MEMBER_TOML` for the Sentry DSN, and a local run then
  ignores the DSN. ES's gate used a stub with an empty `[member]` section (`~/data/es-gate-2026-12-15/stub-member.toml`),
  before Mike created `~/.envlib/es.toml`.
- **The gate** (`~/data/es-gate-2026-12-15/`; local build on 0.12.2 with a cache refreshed just before it, `create`
  first stamp 2026-12-07T21:00; logs in `logs/`, the first build's in `run1/`). Tethys holds ES's hourly flow and
  rain (bucket `es-hilltop`) but no stage, so the gate ran on a copy of the dump without stage (`dump-no-stage/`), and
  stage was checked against ES's raw readings instead.
  - **envlib against its own raw readings: passes.** Rain equals the sum of its raw readings in every hour (criterion
    2), and no hour wet in the raw record and alive is absent (criterion 3). Flow and stage equal an independent
    trapezoid mean of the raw readings (`planning/es-wcrc/raw_mean_check.py`) in all judged hours but one (8,013 of
    8,014 flow, 8,514 of 8,515 stage). The one is Oreti River at Three Kings at 2026-12-10T21:00, where a burst of
    readings seconds apart makes the toolkit's documented gap rule treat a stretch as a hole: `resample` gives
    envlib's value with its default rule and the check's with a fixed 1 h `max_gap`. Shifting every label by an hour
    makes the check fail at 8,006 flow hours.
  - **Flow against tethys: fails criterion 5.** 233 of 8,015 recent hours differ by more than one stored step, at a
    median relative difference of 0.05 %, during the 9-11 December flood (the Waiau at Clifden near 1,500 m³/s). Five
    stations are over their allowance. Tethys's own hourly mean (`planning/es-wcrc/tethys_mean_check.py`, restating
    `discrete_resample`) reproduces tethys better than envlib does, but not at every hour.
  - **Rain against tethys: fails criterion 4.** 63 "other" hours against a limit of 52, each with rain in envlib and
    0 mm in tethys; 29 are at Upper Waikaia at Hyde Rock. Tethys's own rain rule, run on today's raw readings, gives
    rain in all 63 (`planning/es-wcrc/rain_other_check.py`), so the readings were not on ES's server in that form when
    tethys last fetched those hours. Their quality codes are ES's usual ones (all 0). The mechanism is not named.
  - **Ruled (Mike, 2026-12-15):** go-live rests on envlib against ES's own raw readings. The differences against
    tethys are tethys's, and tethys's ES extraction is not repaired: the feed replaces it.
  - **Planted defects:** 11 of 11 caught on ES's data. `checks/gate_plants.py` then stopped at its flow-and-stage
    shift plant: that plant assumes a stage dataset.
- **Go-live (2026-12-15).** `create` by Mike (2026-12-14 21:36-21:38 UTC): five datasets, first stamp
  2026-12-07T21:00, and `check` then found all five stored ids matching config. The member toml's `db_url` ends in
  its `bucket`/`db_key` (`es-env`, `envlib/es-env`), checked before `create`. History backfills by Claude at Mike's
  request (`--stations all` from 2026-10-16, `--end` the first stamp plus one interval): 48, 51, and 41 hourly
  stations and 48 and 51 10-min stations, `kept_existing_differs` 0 and `qc_rejected` 0 in every one
  (`~/data/es-gate-2026-12-15/logs/backfill-live.log`).
- **The cron minute: :34** (Mike, 2026-12-15). Arrival snapshots every 5 min after 22:00 UTC on 2026-12-14
  (`planning/tdc-trc/arrival.py`, `~/data/es-gate-2026-12-15/arrival.jsonl`): flow and stage reached 98 % of active
  series by :17, and rain reached 98 % in a second batch between :22 and :27. No more arrived by :32.
- **Live (2026-12-14 23:34 UTC).** Stack `es-env-envlib` deployed by Mike (image `envlib-ingest-es:0.1`, secret
  `es_toml`, `DEEP_UTC_HOUR` 17). The first run (23:34:08-23:39:24 UTC, task `Complete`) merged and published all five
  datasets with `qc_rejected` 0 and `kept_existing_differs` 0; the hourly datasets then ended at 22:00 UTC, the last
  complete hour, and the 10-min ones at 23:10. The run took about 5 min on the swarm (60-218 s locally), mostly the rain
  fetch over 109 usable gauges, most of them inactive. Read-only checks on uswest11 (`docker service ps`, `docker
  service logs`).

## Toolkit 0.13.0, ES's 10-min rain and WCRC's draft (2026-12-15/16)

**The toolkit change** WCRC waited for was released as envlib-ingest-base 0.13.0 on 2026-12-15 (the published wheel
equals the reviewed tree). The plan, its two review rounds (`wcrc-names-plan-1`, `wcrc-names-code-1`: Fable and Sonnet
on `claude-api`), the rulings and every check are in `planning/wcrc-toolkit/README.md`. In short:

- **Several measurement names per series.** A series lists its names in order of preference; `site_measurements` pins
  exceptions; `assess` resolves each site, and `stations` records the choice in `stations.py` (`MEASUREMENTS`). A run
  follows the record and alarms on a change; an empty SiteList for a configured name is a config problem. The runbook
  for a name alarm: pin, `cache --sites`, `assess`, `stations`, `backfill`.
- **Event rain at a subhourly interval.** The dataset declares its own `max_gap`, no longer than the interval. An outage
  clause applies too: a positive reading that ends a silence longer than `max_gap` makes its interval missing, in every event
  dataset (Mike accepted its cost: the first hour after an outage when a genuine tip closes it).
- **`hilltop_council overlap`** replaces `planning/*/rain_overlap.py`; `--local` runs read no member toml.

**ES's 10-min rain** (Mike, 2026-12-15). Config and image `envlib-ingest-es:0.2` (toolkit 0.13.0); Mike created
`precipitation_10min` (first stamp 2026-12-08T08:00) and the history was backfilled from the cache (41 gauges,
`kept_existing_differs` 0; the live dataset equals a direct resample of the raw cache, 314,858 intervals and 9,387.0
mm; `~/data/es-10min-gate-2026-12-15/`). Since about 05:00 UTC on 2026-12-15, 9 of the 41 gauges deliver part of their
heartbeats hours late; the station fit alarm fires at them every run, and 10-min intervals fill when the readings
arrive (within the 6-h window by the hourly runs, else by the deep sweep). Tracked as "Sentry noise from late-delivered
heartbeats in a 10-min event rain dataset" (closed 2026-12-26: from toolkit 0.18.0 that alarm is raised on the daily run only).

**ES joins the feed (2026-12-17).** No plan: the feed needed no code change, as for TDC and TRC. The evidence, the
rehearsal, the recheck before the cutover and the logs are in `planning/feed-es/README.md`.

- **The row.** `es` (bucket `es-hilltop`), one group at version date 2022-04-01: hourly flow and rain, and
  `last_value` from the 10-min flow (`step: PT1H`). ES has no stage in tethys. No product has `known_unequal`.
- **What stops updating:** two tethys rain stations ES's site rule leaves out (NIWA's Waipounamu at Waipounamu Road
  and AgResearch's Wallacetown at Price Road), and the two 24H products. Older tethys values outside each run's
  window stay as the old extraction wrote them, including its 0 mm hours.
- **Cutover (Mike, about 19:09 UTC).** `es-env-raw` removed, and all five feed services on image
  `tethys-extraction-envlib:0.4`, cron `es` at :43. The first run (19:43 UTC) exited 0 with the guard passing, and
  `checks/compare.py --transfer es` passes on live tethys at 20:00 UTC: no envlib value in the window missing or
  different, and no station or row lost against the baseline.

### WCRC

The draft repo `envlib-ingest-wcrc` (`config.py`, `ingest.py`, `stations.py`, `assessment/`) holds Mike's rulings of
2026-12-15, recorded in its `assessment/README.md`: the sites on WCRC's own "DO NOT USE" list left out; the order
bubbler 1, radar, encoder, bubbler 2, plain, with pins at Karamea Rv @ Gorge WCRC (encoder), Arnold Rv @ Moana (stage,
radar) and Inangahua Rv @ Landing (bubbler 2); rain's `max_gap` 7 h with `LEAD_HOURS` 7; flow and stage at 15 min;
rain hourly only; CC BY 4.0; the deep sweep at 18 UTC. Built from a 60-day cache (2026-12-15 02:48 UTC): 20 flow, 37
stage, and 34 rain stations hourly, 18 and 31 at 15 min; `check --local` raises no refusal and no name alarm. The
proposed sites are in `assessment/sites-proposed.geojson` and `.md`.

The go-live steps, in order:

1. Mike reviews `assessment/sites-proposed.geojson`.
2. The clock: three radar sites stamped ahead of NZST (Little Wanganui Rv @ SH67, Kokatahi Rv @ Kaniere Kowhitirangi Br,
   Arnold Rv @ Moana; review `wcrc-names-plan-1`, finding 3). Two snapshots of `To − now` with zero allowance at every
   kept site; a site stamping ahead is left out or offset.
3. Reefton @ Township against ESNZ's Reefton (0.14 km; `hilltop_council overlap`): compare their values.
4. The local gate against tethys's `west-coast-env` (flow and rain; no stage there: ES's route).
5. A member toml and bucket; `create` (Mike); the history backfills (`--end` the first stamp plus one interval).
6. The Dockerfile, compose, and swarm files (as ES's); the cron minute from arrival snapshots; the image; the deploy.
7. Later, WCRC's tethys feed row.

A question for WCRC: Kokatahi Rv @ Middle Branch Rd's bubbler 1 runs up to 0.92 m below its radar in rises.

**Go-live (2026-12-16/17).** Steps 1-6 are done; step 7, WCRC's tethys feed row, waits for ES's cutover (Mike,
2026-12-17). The checks before go-live are in `planning/wcrc/README.md`: Reefton @ Township is its own gauge beside
ESNZ's (kept); tidal river levels are kept (Buller Rv @ SH67 Br joins stage); the gate passed with the two pinned flow
sites named and the five outage-clause rain hours accepted.

- **The clock (step 2) found five loggers on NZ local time**: Arnold Rv @ Moana, Grey Rv @ Cobden Cut, Saltwater Ck @
  SH6, Little Wanganui Rv @ SH67 and Styx Rv @ Bridge 1 stamp an hour ahead of the server's NZST in summer. The first
  datasets (created 2026-12-16) stored them an hour late and were retracted. WCRC will not change its loggers, so
  toolkit 0.14.0 reads each site on its own clock (`SITE_CLOCKS`), withholds a site with a reading in the future, and
  refuses to backfill one cached ahead. The plan, both reviews, the rulings and every check are in
  `planning/wcrc-clocks/README.md`; the evidence (snapshots, WCRC's dashboard, Cobden Cut's tide) in
  `planning/wcrc/README.md`, "The clock". The hour-long hole most WCRC loggers show at 02:00 on 2026-09-27 is lost
  readings, not a clock change; the snapshot test sees a lead only when it exceeds the telemetry delay.
- **Live (2026-12-17 04:32 UTC).** `create` by Mike, backfills by Claude (history from 2026-10-16; equal to the gated
  local build), stack `wcrc-env-envlib` by Mike (image `envlib-ingest-wcrc:0.1` on base 0.14.0, cron :32,
  `DEEP_UTC_HOUR` 18). The first five runs merged every station with no gap, QC rejection or alarm, and the live
  15-min stage at Little Wanganui and Styx matches WCRC's readings read as local time (32 of 32 intervals each).
- **Tracked:** "Check WCRC's loggers' clocks at each daylight-saving change" (next 2027-04-04) and "The clock alarm on a
  live server".

**WCRC joins the feed (2026-12-17/18).** No plan, as for ES; Mike ruled that WCRC's tethys data gets no special
handling. The evidence, the rehearsal and the logs are in `planning/feed-wcrc/README.md`.

- **The row.** `wcrc` (bucket `west-coast-env`), one group at version date 2024-01-30: hourly flow and rain, and
  `last_value` from the 15-min flow (`step: PT1H`). WCRC has no stage in tethys, and none of the five clock sites is
  in these tethys products. No product has `known_unequal`.
- **What changes in tethys (accepted by Mike):** three flow stations are new (Arnold Rv @ Moana, Maruia Rv @ Lower
  Maruia Br, Hokitika Rv @ Kaniere Br); three rain gauges the site rule leaves out stop updating (Butchers Ck @
  Butchers Gully, Pigeon Creek CWS, Young North Branch at the Dam); the two 24H products go stale; the pinned flow
  sites' older values stay bubbler 1's.
- **Cutover (Mike, about 00:02 UTC on 2026-12-18).** `wcrc-env-raw` removed, and all six feed services on image
  `tethys-extraction-envlib:0.5`, cron `wcrc` at :41. The first run (00:41 UTC) exited 0 with the guard passing, and
  `checks/compare.py --transfer wcrc` passes on live tethys at 01:01 UTC (its first try, at 01:00, failed a chunk
  download inside tethysts).

## BOPRC and ORC: not Hilltop (2026-12-21)

BOPRC and ORC publish Aquarius through 52North SOS servers, so they moved through their own OPEN_WORK item (Done), "BOPRC and
ORC through an SOS adapter". Its record is `planning/boprc-orc/README.md`: the probe, ThinSOS 0.2.0 and toolkit 0.15.0
(both released 2026-12-21; the SOS source behind this migration's council machinery), the plan and code reviews
(`sos-adapter-plan-1`, `sos-adapter-code-1`), and ORC's repo and gate (`envlib-ingest-orc`, gate PASS 2026-12-21). The
code review's fix to the cache's fetch times (`hilltop_council.cache_pull`) also reaches the Hilltop councils at their
next image rebuild. ORC has been live and feeding tethys since 2026-12-22. BOPRC has been live since 2026-12-25 and feeding
tethys since 2026-12-26 (`envlib-ingest-boprc/assessment/README.md`, `planning/feed-boprc/README.md`).

## TDC through the New Zealand exit (2026-12-22)

TDC's server stopped answering the swarm about 2026-12-20 21:30 UTC, while still answering New Zealand addresses (as
HRC's has since about 2026-12-10, and HBRC's always). From 2026-12-22 TDC's requests go through the swarm's New Zealand
exit: toolkit 0.16.0 (`ENVLIB_HILLTOP_VIA`), the repo `envlib-nz-exit`, and TDC's image 0.2. Its gap healed on the
first run, and feed row `tdc`'s compare passes. The OPEN_WORK item is "HBRC: send its Hilltop requests through a New
Zealand exit"; the record is `planning/nz-exit/README.md`.

## HRC assessed (2026-12-23)

HRC's own rain gauges are served as Hilltop's `Rain6` data type, which hilltop-py 2.4.1 dropped without a message, along
with other types it did not list. hilltop-py 2.5.0 and toolkit 0.17.0 fixed that the same day
(`planning/hilltop-types/README.md`), so HRC needed only configuration. It is live and feeding tethys since 2026-12-24 (NZ
time). The assessment, the gate and the go-live are in `planning/hrc/README.md`; the feed row is in `planning/feed-hrc/README.md`.

## The tracker item's detail (moved from OPEN_WORK 2026-12-03, verbatim)

These sub-bullets of the OPEN_WORK item "Move the Hilltop councils from tethys to envlib, and keep tethys fed until its last consumer moves" were moved here unchanged when the item passed the tracker's size limit. The item keeps a short version, its statuses and its close-check.

  - **Decisions so far (Mike, 2026-11-28):**
    - **Two products per council and variable.** An **hourly** dataset (mean for flow and stage, sum for rain) carries the whole record. A **subhourly** dataset at the council's current logging interval for that variable holds each station only from the start of its current interval. The interval is chosen per council and per variable, except that **flow and stage share one interval**, because flow is rated from stage. Sites log at different intervals even within one council and variable, so the dataset takes **the coarsest interval among its sites, leaving out the few very coarse sites** that would lower the resolution of nearly all the others (Mike, 2026-11-28). Every included site's interval must divide the dataset's interval. A left-out site is in the hourly dataset only.
    - **Each council's intervals are decided from an explicit site assessment, never computed at run time** (`frequency_interval` is hashed into `dataset_id`). The assessment shows, for each site and variable, the current interval, where that interval starts, the record length, whether the site is active, its owner and its importance, and a map of the sites. Its question is which sites each candidate interval would leave out. If an important site would be left out, the coarser interval is accepted instead (Mike, 2026-11-28). The chosen interval and the assessment are recorded in the council's config. The downstream service needs about one week of history. There are no daily datasets and no irregular-cadence datasets.
    - **Subhourly flow and stage use `statistic='mean'`** (Mike, 2026-12-01; this replaces `'point'` of 2026-11-28): an integrated value over the logged readings, like the rain sum. Tethys `last_value` becomes the 10-min mean from HH:00. Every value, hourly and subhourly, is computed by the toolkit from raw readings; Hilltop's server-side aggregation is never used, because it fills unmarked gaps (plan 2 review).
    - **Where the code lives.** The Hilltop adapter is a toolkit module (`envlib_ingest_base.hilltop`, an optional extra) over `hilltop-py`. Each council gets its **own private repo** (`envlib-ingest-<council>`, GDC first as `envlib-ingest-gdc`), holding its config, deployment and PROVENANCE (Mike, 2026-12-01; this replaces the one shared `envlib-ingest-hilltop` repo of 2026-11-28). The reasons are in `planning/hilltop-migration.md`, "Repo per council". **The repo is the council, not the data system:** councils change systems (Hilltop to KiWIS or Aquarius, say), and then only the adapter its config names changes. So the toolkit holds one adapter per system (`HilltopSource` first) and a system-agnostic runner over a small adapter interface, which keeps each council repo to config. If a new system's site ids differ from the old refs, the council's config maps them, so `station_ref` and each station's history continue. The envlib→tethys job lives in tethys-repos because it needs the legacy stack.
    - **The envlib→tethys job rewrites each tethys chunk from envlib on every run and never merges.** Then the item "tethys-utils overwrites a station's history when a catalogue fetch fails" cannot remove history.
    - **GDC goes first.** Councils move one at a time. GDC runs a week side by side in scratch first; if that week is clean, later councils may go straight to production (Mike, 2026-12-01). The old extraction is scaled to zero, not deleted.
  - **Prerequisite:** a missed-update alarm (the item "Nothing on the estate detects a pipeline that simply STOPPED"), because tethys's freshness will depend on two jobs in series. **Deferred (Mike, 2026-12-01):** plan 3 waits until every real-time source ingests into envlib. Runs fail far more often than they stop, and the failures are mostly B2/Cloudflare timeouts (the item "B2/Cloudflare timeouts are the main cause of ingest failures"). The design to use when it comes: Sentry Crons check-ins from the runner and ECan's engine, one monitor per cron job, so a failed run and a missing run each raise one incident, with per-dataset failures as detail rather than separate emails.
  - **Evidence:** the GDC measurements (2026-11-27 and 2026-11-28), the rain-resampling test, the checks before plan 1 and plan 1's own measurements are in `planning/hilltop-migration.md`. In short: the logging intervals vary by site, outages come back as gaps rather than zeros, the `HBRC …` sites on GDC's server are left out on licence, SiteID is a complete and unique `station_ref`, and GDC serves only the last 100 years. hilltop-py needed a release after all (2.4.1): 2.4.0 deletes non-ASCII text from every value and hides server errors.
  - **Plan 2 inherits three requirements from plan 1's review** (Mike, 2026-11-29): a per-station `slot` in config, a `fit_report` alarm on every subhourly update, and a cache refresh policy. They are listed in `planning/hilltop-migration.md`, "Requirements plan 2 inherits from plan 1's review".

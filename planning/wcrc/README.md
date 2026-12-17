# WCRC: the checks before go-live (2026-12-16)

West Coast Regional Council's go-live steps are in `planning/hilltop-migration.md`, "Toolkit 0.13.0, ES's 10-min rain
and WCRC's draft", part "WCRC". These scripts are the checks behind steps 2-4. Their outputs, the local builds and the
gate are in `~/data/wcrc-gate-2026-12-16/` (`run1/` holds the first build, before the site changes below; `logs/` the
second). The site decisions are in envlib-ingest-wcrc `assessment/README.md`.

| script | what it does | result |
|---|---|---|
| `clock_check.py` | each series' newest stamp against real time over the snapshots of `planning/tdc-trc/arrival.py snap` (`clock.jsonl`), with zero allowance | see "The clock" |
| `clock_regime.py`, `clock_history.py` | each kept series' stamps on the night daylight time began (with `--self-test`); one series' gaps and phase since September | see "The clock": the hole is lost readings |
| `tide_winter_fit.py`, `tide_clock_daily.py` (`tide-logs/`) | a tide model fitted on winter, and each later segment's time shift (a planted hour as control); the earlier daily version, fitted on a fortnight (too noisy) | Cobden Cut follows daylight time; Buller and Orowaiti one clock |
| `five_gaps.py` | every gap of an hour or more at the five since 2026-03-25 | each jumped on 2026-09-27 at the latest |
| `ahead_now.py`, `dashboard_stamps.py` | the newest server stamps at the ahead sites against now; the stamps behind WCRC's dashboard values | stamps up to 34 min in the future; the dashboard's times |
| `sh67_stage.py` | Little Wanganui Rv @ SH67's latest readings in three time conventions, for WCRC's dashboard; the M2 tide fitted to 7 days of stage at the SH67 sites | the tide explains 78 % and 83 % at Buller Rv @ SH67 Br and Orowaiti Rv @ SH67 Br, 4 % or less at the other SH67 sites, 0 % at Buller Rv @ Woolfs |
| `reefton_compare.py` | Reefton @ Township (1842) against ESNZ's Reefton (`reefton_nw`, 0.14 km) hour by hour, WCRC's hours by the runner's own rule | two gauges: r 0.994 over 314 hours, best at lag 0 (SSD 6.2, against 449-476 at ±1 h), 101.0 mm and 98.0 mm; the tips differ (0.5 mm at WCRC). Kept |
| `pinned_flow_check.py` | at the two flow sites pinned off bubbler 1, tethys's hourly flow against WCRC's bubbler 1 and against envlib | tethys equals bubbler 1 in all 167 recent hours at both, and envlib in 3 |
| `live_vs_local.py` | the five live datasets after `create` and the history backfills against the gate's local build, before create's first stamp | 0 values differ, the same stations (PASS); against the first build (`run1/`) it fails on stage's changed stations alone. Its value comparison has not yet failed on purpose |
| `raw_mean_check.py` | ES's check for WCRC: hourly flow and stage against an independent trapezoid mean of the raw readings, under each site's recorded name; `--shift-label` is its own failing test | 0 of 24,059 flow and 31,241 stage hours differ; shifted, 23,962 and 29,202 differ |

## The clock

**Five loggers keep NZ local time** (2026-12-17; the plan and review `wcrc-clocks-plan-1`; toolkit 0.14.0's
`SITE_CLOCKS`). Arnold Rv @ Moana (flow and stage), Grey Rv @ Cobden Cut, Saltwater Ck @ SH6, Little Wanganui Rv @ SH67
and Styx Rv @ Bridge 1 stamp an hour ahead of the server's NZST in summer:

- **Ahead now.** In the 19 snapshots (`~/data/wcrc-gate-2026-12-16/clock.jsonl`) each served readings stamped 39-44 min
  in the future when a batch arrived. A snapshot sees a lead only when it is larger than the telemetry delay, so the
  first ones read Arnold +2.1 min and Cobden Cut +5.2 min, and the 2026-12-14 survey had Arnold's flow +70.7 min old.
  The exact hour is shown at Little Wanganui and Styx by WCRC's dashboard (below).
- **Cobden Cut follows daylight time** (`tide_winter_fit.py`, `tide_winter_fit.log`): against a tide model fitted on
  winter, its tide reads +54 min from 2026-03-25 to 04-05, -16..+6 min over winter, and +38..+56 min in each segment
  since 2026-09-27; a planted hour in June reads +66, and Buller Rv @ SH67 Br stays within ±6 min throughout. Both
  review arms found the same. The other four have no usable tide, so local time is inferred for them.
- **Since 2026-09-27.** A forward hour leaves a 75-min gap at 15-min logging. The only hour-long gap at Arnold and Styx
  since 2026-03-25 is 2026-09-27; Saltwater's last is 2026-09-27; Little Wanganui starts 2026-09-29 with none
  (`five_gaps.py`, `five_gaps.log`). Cobden Cut's later 75-min gaps are lost readings (a jump each would put it four
  hours ahead). So every reading of the five in the raw cache is on local time.
- **The 2026-09-27 hole elsewhere is lost readings, not a clock change.** 21 stage, 9 flow and 10 rain series lack
  02:00-03:00 that night (`clock_regime.py`; its docstring's "local" verdict means "has the hole", no more). Buller and
  Orowaiti @ SH67 Br have it and keep one clock from March to December by their tides. Crooked Rv's 65-min gap on
  2026-10-10 is the same shape.
- **Not testable by snapshot:** stage 1124 and 2036 and rain 129, 898, 1859 and 1645 delivered nothing new, or too late,
  in the 86 min of snapshots. Ahaura's rain (1652) served one early heartbeat; its tips and stage are on NZST.

**Superseded (2026-12-16).** Two snapshots were planned; the arrival loop gave one every 5 min from 02:08 UTC. Two stage radars stamp an hour
ahead: at 02:19 UTC the server already held Little Wanganui Rv @ SH67's and Styx Rv @ Bridge 1's readings stamped
03:00 UTC, without a hole in their stamps over 4 days. WCRC's dashboard, which Mike read, shows NZDT. It shows Karamea
Rv @ SH67 Br and Ahaura Rv @ Gorge WCRC an hour after their server stamps and these two at the stamps themselves, value
for value. So the dashboard's times are right and the server's stamps at the two sites are an hour ahead (Little
Wanganui's record starts 2026-09-29, two days into daylight time). Both are left out of stage (`config.CLOCK_AHEAD`)
and WCRC is asked. Arnold Rv @ Moana stamps at least 2.1 min ahead at a fixed phase, and Grey Rv @ Cobden Cut at least
5.2 min, its phase drifting about 1.5 s later a day over the 60-day cache; both are kept with the leads documented
(Mike, 2026-12-16).

## The gate

Local builds from a cache refreshed just before each (create's first stamp 2026-12-09T02:00), checked against tethys's
`west-coast-env` hourly flow and rain (no stage there: ES's route, `dump-no-stage/`).

- **envlib against its own raw readings: passes.** Rain equals the sum of its raw readings in every hour, and flow and
  stage equal the independent mean (`raw_mean_check.py`).
- **Flow against tethys: passes with two stations named.** Inangahua Rv @ Landing (137, bubbler 2) and Karamea Rv @
  Gorge WCRC (1744, encoder) are pinned off bubbler 1, which tethys reads (`pinned_flow_check.py`); with both passed as
  `--known`, 2 of 1,981 recent hours are unequal. Four stations differ from tethys only in an unbroken stretch from the
  window's start (Butchers Ck @ L Kaniere Rd to 2026-12-03, Orikaka Rv @ Gorge to 10-26, Ahaura Rv @ Gorge WCRC and
  Buller Rv @ Woolfs to 10-23) and agree after it: the shape of WCRC edits made after tethys fetched those hours (not
  confirmed).
- **Rain, criterion 3: 5 hours accepted.** Each hour's first reading is a tip that ends a silence longer than `max_gap`
  (7 h): silences of 7.15, 8.2, 11.1, 30.5 and 50.0 h. That is toolkit 0.13.0's outage clause, which the gate predates
  (Mike, 2026-12-16: accepted, the gate unchanged).
- **Planted defects:** 11 of 11 caught; `gate_plants.py` then stops at its flow-and-stage shift plant, which assumes a
  stage dataset (as at ES).

## Go-live

- **The member toml** (`~/.envlib/wcrc.toml`, made by Mike): bucket `west-coast-env`, `db_key` `envlib/wcrc-env`, the
  `db_url` ending in both (TDC's pattern), its own Sentry DSN; the key lists the bucket, and the prefix was empty.
- **`create`** by Mike (2026-12-16 02:54-02:56 UTC): five datasets, first stamp 2026-12-09T02:00; `check` then found all
  five stored ids matching config.
- **History backfills** by Claude at Mike's request (02:59-03:05 UTC; `--stations all` from 2026-10-17, `--end` the first
  stamp plus one interval): 18, 32, and 31 hourly stations and 18 and 30 15-min stations, `kept_existing_differs` 0 and
  `qc_rejected` 0 in every one (`logs/backfill-live.log`). The live datasets equal the local build (`live_vs_local.py`).

## Rulings (Mike, 2026-12-16)

- Tidal river levels are kept: Buller Rv @ SH67 Br joins stage (WCRC's site by its SiteInfo).
- Little Wanganui Rv @ SH67 and Styx Rv @ Bridge 1 are left out of stage until WCRC corrects their clocks.
- Arnold Rv @ Moana and Grey Rv @ Cobden Cut are kept, their leads documented.
- The gate: the two pinned flow sites are named as known, and the 5 outage-clause rain hours are accepted.
- The site map is approved.

## Rulings (Mike, 2026-12-17)

- WCRC will not change its loggers, so the clocks are handled here (toolkit 0.14.0, `SITE_CLOCKS`): the five above on
  `Pacific/Auckland` from 2026-09-27, with their whole history. This replaces the 2026-12-16 rulings on Little Wanganui
  and Styx (left out) and on Arnold and Cobden Cut (kept with minute leads).
- WCRC's five datasets, created on 2026-12-16 with these sites an hour late, were retracted (`retract.py`, run by Mike;
  the catalogue, the API and the bucket prefix then empty). They are recreated on 0.14.0.

# Per-site logger clocks (toolkit 0.14.0, 2026-12-17)

WCRC's Hilltop server is NZST, but five of its loggers keep NZ local time, so their stamps run an hour ahead in summer
(the evidence: `planning/wcrc/README.md`, "The clock"). WCRC's first datasets stored them an hour late and were
retracted. 0.14.0 reads each site on its own clock: `config.SITE_CLOCKS`, one conversion on read
(`hilltop.site_times`), requests past now, and a site with a reading in the future withheld with a `clock:<series>`
alarm. The design and its rules are in the README, "Hilltop sources", "Per-site logger clocks".

The plan (draft 2, approved by Mike on 2026-12-17) and its review: round `wcrc-clocks-plan-1`
(`~/git/ai-review-harness/results/wcrc-clocks-plan-1/`, `synthesis.md`: Fable and Sonnet, every finding verified or
accepted; the rulings there). The local build and gate on 0.14.0: `~/data/wcrc-gate-2026-12-17/` (logs in `logs/`).

| script | what it does | result |
|---|---|---|
| `mutants.py` | 12 mutants of the change (boundary, the April hour, dropping before the first entry, trim order, request start, cache window, withholding, the zero exemption, the check's alarm and its upper bound, the config problem, the runner's drain), each on a copy with bytecode off, against `tests/test_clocks.py` | unmutated 22 passed; all 12 caught (`mutants.log`) |
| `dashboard_anchor.py` | the outside anchor: each value on WCRC's dashboard (NZDT) at its time minus 13 h in the corrected record; `--no-table` its failing test | 14 of 14 (Little Wanganui, Styx, Karamea Rv @ SH67 Br, Ahaura Rv @ Gorge WCRC); without the table 4 of 14, failing at Little Wanganui and Styx only |
| `live_check.sh` | each live council's `check --local` on its locked toolkit and on 0.14.0 | see "The live councils" |

`planning/wcrc/raw_mean_check.py` now reads through `adapter.record` (review finding 8); its `--raw-stamps` is the
second failing test. On the 0.14.0 build: 0 of 24,771 flow and 35,123 stage hours differ; shifted labels 24,673 and
32,716; raw stamps 3,943 stage hours, at the table's sites. Arnold Rv @ Moana, which stamps at :10:46, is never judged
by it (no readings on the hour), so no real-data check reaches Arnold's correction; the fetch/record tests cover its
kind (a 15-min logger at an odd phase is not among them: a documented gap).

## Results on WCRC (2026-12-17, local)

- `assess`/`stations`: Little Wanganui and Styx back in stage (34 hourly, 32 15-min stations); `HISTORY_START`
  2026-10-16 (the fresh 62-day pull).
- `check --local`: no refusal, no alarm. With Little Wanganui and Styx removed from the table, `clock:stage` at both
  (their last readings stamped 21:00 UTC at 20:37 UTC).
- The build: every backfill `kept_existing_differs` 0 and `qc_rejected` 0. The gate against tethys as on 2026-12-16:
  flow 3 of 2,014 recent hours unequal with the two pins named; rain equal to its raw readings in every hour; the same
  five outage-clause hours under criterion 3 (accepted, 2026-12-16); plants 11 of 11 caught.

## The live councils (2026-12-17)

`live_check.sh` then `live_check_0130.sh` (logs in `~/data/wcrc-clocks-live-check-2026-12-17/`), compared by
`live_check_compare.py` (`live_check_compare.log`): each of GDC, MDC, GWRC, TDC, TRC and ES gives the same datasets,
station counts, refusals and other alarms on 0.14.0 as on the released 0.13.0, and no clock alarm. Two things this
check found, both fixed:

- **The baseline.** The first comparison used each repo's own lock (GDC and MDC 0.12.0). MDC differed in one refusal,
  because MDC's server failed one MeasurementList request in the 0.14.0 run and 0.12.0 refuses such a site where
  0.12.2 leaves it unchecked. The baseline is now the released 0.13.0 (`live_check_0130.sh`).
- **A prediction missed.** 0.14.0 first raised `clock:stage` at ES's Waikaka Stream at Gore (3147), whose
  MeasurementList runs to 2050-01-01: a single stray reading stamped 2050-01-01 and none this week
  (`es.0140-before-bound.log`). No clock leads by days, so the check's alarm now covers leads up to `MAX_CLOCK_LEAD`
  (a day) and logs a `To` further ahead; a fetch never requests it. Its test and mutant are in `test_clocks.py` and
  `mutants.py` (12 of 12 caught).

## The code review (round `wcrc-clocks-code-1`, 2026-12-17)

Fable and Sonnet on `claude`; synthesis and Mike's rulings in `~/git/ai-review-harness/results/wcrc-clocks-code-1/
synthesis.md`. Both found the conversion correct (0 mismatches in 300 random windows over 11 cases; fetch = record = an
independent oracle in 1,800 real-cache windows, Arnold and Cobden Cut included) and the safety net weaker than
documented. The fixes, as ruled:

- The future rule is documented as best-effort detection (README, WCRC's `config.py`); the guard is the snapshot check
  at each daylight-saving change.
- `record` refuses a site cached ahead of its piece's fetch (`hilltop.cached_ahead`). On WCRC's cache (2026-12-17,
  `~/data/wcrc-gate-2026-12-17/logs/record_refusals.log`): no series refused with the table; without it, exactly
  1502, 1941 and 840, as Fable predicted.
- `config.EARLY_HEARTBEATS` names the sites whose future zeros are early heartbeats (WCRC: Ahaura, 1652); fetch,
  `record` and the check exempt only those.
- WCRC's `config.py` calls `hilltop.site_clocks(...)`, so 0.13.0 fails on import (verified) instead of ignoring the
  table; Cobden Cut's entry starts 2026-01-01.
- `site_clocks` refuses zoned and empty/None/NaT stamps.
- Tests for the wiring (`make_adapter`), the `cache` command's window, a future tip beside a future zero, the named
  heartbeats in the check (with a control) and in `record`. `mutants.py` now holds 20 mutants, all caught
  (`mutants.log`); two first survived because their tests were vacuous (the check's refused the series before its clock
  test; no test cached a named site's zeros), which a control in each test now rules out. The suite: 774 passed in
  29.5 s.
- A real fetch of every live council's sites on 0.13.0 and 0.14.0 over one window (`live_fetch.sh`, `live_fetch.py`,
  `live_fetch_compare.py`): see below.

**The live fetch** (2026-12-17; `~/data/wcrc-clocks-live-fetch-2026-12-17/`, `live_fetch_compare.log`): one real fetch
of every site of GDC, MDC, GWRC, TDC, TRC and ES over 2026-12-16T19:00..2026-12-17T01:00 UTC on 0.13.0 and on 0.14.0:
1,459 sites, every one with the same readings (count and sum) on both, no clock alarm, and the same one site failing at
MDC on both. Its failing test: WCRC's fetch over the same window with and without `SITE_CLOCKS` differs at exactly the
six listed series (Arnold's flow, and stage at 703, 840, 853, 1502 and 1941) and nowhere else
(`wcrc-table-control.log`).

**On the released 0.14.0** (2026-12-17; `gate_released.sh`, `~/data/wcrc-gate-2026-12-17b/`): PyPI's wheel equals the
tested tree module for module; the base image `envlib-ingest-base:0.14.0` installs it (pushed). WCRC on its own
environment (no override), from a fresh cache: `check` no alarm; every backfill `kept_existing_differs` 0 and
`qc_rejected` 0; the raw-reading check 0 of 24,890 flow and 35,292 stage hours (shifted labels fail; raw stamps now stop
at `record`'s refusal, `clock:flow 703`); the dashboard anchor 14 of 14; the gate as before (flow 2 of 2,027 recent
hours unequal with the pins named; the same five outage-clause rain hours). The script's first run passed the first
stamp with a trailing colon to `--since`, which the gate refused; fixed in the script and re-run.

**WCRC live (2026-12-17).** `create` by Mike (03:49-03:51 UTC; first stamp 2026-12-10T03:00); `check` then found the five
stored ids matching config. The history backfills (Claude, at Mike's request; `--end` the first stamp plus one interval;
`~/data/wcrc-gate-2026-12-17b/logs/backfill-live-2.log`): 18, 34 and 31 hourly and 18 and 32 15-min stations,
`kept_existing_differs` 0 and `qc_rejected` 0 in every one; the live datasets equal the gated local build over the whole
history (`live_vs_local.py`, PASS). The first attempt failed at all five before writing anything (`UUIDMismatchError`,
`backfill-live.log`): the working files of 2026-12-16's backfills, of the datasets since retracted, were still in the
temp directory under the same names. The toolkit deleted each after its failed merge, and the retry ran clean. Each
failure sent Sentry events. `live_vs_local.py` met the same in envlib's read cache (keyed by dataset id) and now reads
into a fresh directory.

**Deployed (2026-12-17).** Stack `wcrc-env-envlib` by Mike (image `envlib-ingest-wcrc:0.1` on base 0.14.0, secret
`wcrc_toml`, cron :32, `DEEP_UTC_HOUR` 18). The first run (04:32:32-04:36:24 UTC, task `Complete`) merged and published
all five datasets with every station, `gap_steps` 0 and `qc_rejected` 0, and no clock, name or other alarm; the
catalogue then ended the hourly datasets at 03:00 UTC and the 15-min ones at 04:00. Read-only checks on uswest11
(`docker service ps`, `docker service logs`).

**Five live runs (2026-12-17, 04:32-08:32 UTC)**, all `Complete`: 25 merges, every one with all its stations (rain 30
of 31 in two runs: a gauge with nothing in the window), `gap_steps` 0 and `qc_rejected` 0, and no warning or alarm. The
live timing (`live_spot_check.py`, `live_spot_check.log`): every stored 15-min stage interval since 00:00 UTC at Little
Wanganui and Styx (32 of 32 each) equals the mean of WCRC's readings read as NZ local time; read as NZST, 5 and 3 of 32
match (where the river was flat across the hour).

# Plan review — one tethys feed job writing two councils' products into one bucket

## Framing

I am the author of the plan below and I am reviewing my own plan. I want an independent technical critique before
writing any code. Be direct; if the reasoning is wrong, say so and show why.

Context. tethys is a legacy environmental time-series system (netCDF chunks in public S3 under JSON catalogues);
envlib is its successor. Three councils now ingest into envlib. A short-lived job, `tethys-extraction-envlib`, copies
envlib's values back into tethys's existing products with tethys's own writer library (tethys-utils 0.7.36), so
tethys readers keep working until tethys retires. It has fed one council (GDC) since 2026-12-05. The plan adds two
more, MDC and GWRC. Their tethys products share one bucket (`gwrc-env`) at two different version dates, and the job
must always copy after the envlib runs it reads. Ordinary data plumbing; nothing targets a third party.

The plan is `PLAN.md` in the scope. It is the only artefact being reviewed. The scope also holds:
- `tethys-extraction-envlib/` — the job as it runs today: `feed.py`, `transfers.yml`, `docker-swarm.yml`, the
  README, and `checks/` (`rehearse.py`, `compare.py`, and the unrelated pre-ingest gate files `gate*.py`,
  `local_dump.py`, `tethys_fetch.py`).
- `tethys-libs-installed/` — the installed copies of tethys-utils, tethysts, tethys-data-models and s3tethys from the
  job's environment (`VERSIONS.txt`). Treat these as the code under test.
- `tethys-extraction-base/` — the legacy base image's pins (`pip/requirements_*.txt`, `pyproject.toml`, `uv.lock`).
- `old-extractions/` — the two tethys extractions the plan replaces (`tethys-extraction-gwrc/env-raw`,
  `tethys-extraction-mdc/env-raw`). Their bucket keys and Sentry DSNs are redacted.
- `envlib-api/` — the EDR API the job reads, including its refresher (`envlib_api/refresher.py`,
  `envlib_api/mirror.py`) and the collection document (`envlib_api/api/edr.py`).
- `envlib-ingest-base/runner.py` — the envlib ingest runner whose runs the job must follow; `council-repos/` — each
  council's envlib config and swarm schedule.
- `forecasts/` — the two forecast models that read `gwrc-env` (`run_model.py`, `parameters.yml` with keys and DSNs
  redacted, swarm schedule).
- `data/` — evidence captured on 2026-12-09: the bucket's catalogue, the station comparison, the writers, and run
  times on the swarm (`data/README.md`).

User rulings the plan must respect (not up for review, but do say if one breaks something): the job writes with
tethys-utils' normal merge, not a custom rewrite; each run writes the last 7 days plus 2 hours; one cron service per
bucket in one stack; MDC's tethys data stays in `gwrc-env` and joins together with GWRC's; the stations each
council's envlib ingest leaves out (third parties, non-river stage sites, dead sites) are not in envlib.

## How I would like you to work

- **Check the claims, do not take them.** Re-derive anything a conclusion of yours depends on.
- **Execution means running the code under review.** A finding unsupported by a command you actually ran is weighted
  as reading. The job has a harness: `checks/rehearse.py` copies a council's live tethys objects from the public
  bucket into a local moto S3 server and runs `feed.py` against it through a proxy that serves the public reads,
  forwards the public envlib API (`https://api.envlib.xyz`), and can fail chosen reads. For example:

  ```sh
  cd /scratch/work/scope/tethys-extraction-envlib
  export UV_PROJECT_ENVIRONMENT=/opt/envs/feed
  uv sync
  uv run python checks/rehearse.py --transfer gdc --modes clean
  ```

  It writes its seed copy and logs under `~/data/tethys-feed-rehearsal/`. The plan's two-group run does not exist
  yet. The decisive experiments drive the real tethys-utils on a moto bucket seeded from `gwrc-env`'s live objects
  (the GWRC and MDC 1H and `last_value` datasets plus the bucket's `datasets.json`):
  - two `TimeSeries` objects in one process, one per version date, each through the write path `feed.py` uses,
    the second after the first has uploaded; then read back with tethysts;
  - a failed public read in the second group (of `datasets.json`, a stations file or a manifest), with and without
    a guard built as `feed.install_guard` is, but from a baseline read before the first group's write and from one
    read just before the second group's;
  - a stage value above 32.767 m written into an int16 product (`scale_factor` 0.001), to see what tethys-utils
    stores.

  Paste the commands and the output. If something will not build, say so and mark every number that depends on it
  as reasoning. Mutating a copy to see whether a guard fires is encouraged. A re-implementation of tethys-utils'
  logic in a script of your own is a model of your reading, not a test of the code.
- **Evidence for every experiment.** For each experiment a finding rests on, paste its command and raw output into
  your reply, whoever ran it.
- **Look for what I did not think to check.** The questions below are where I suspect I am weak, which is exactly
  the wrong place to stop.
- **Separate severity.** "Wrong, will corrupt or blank a tethys reader's data" is a different class from "I would
  design this differently".
- The public envlib API and the public tethys bucket (`https://b2.tethys-ts.xyz/file/gwrc-env/...`) are read-only
  and may be used sparingly. Never write to a real bucket. The job's production API address is on a private network
  and is not reachable.

## Reproduction notes

- The station comparison: `data/stations.py` (public API locations against tethys's stations files); its output is
  `data/stations.log` and `data/stations.json`.
- The bucket's catalogue: `data/bucket.py` → `data/bucket.json`.
- My readings that the plan rests on:
  - the API's mirror writes a changed catalogue entry only after refreshing that dataset's index
    (`envlib-api/envlib_api/mirror.py`, module docstring and the per-key step near line 456);
  - the runner publishes each dataset once per run, new hour and deep-sweep revisions together, with a second
    publish only when it heals an axis hole (`envlib-ingest-base/runner.py`, `update` and `_update_dataset`);
  - the runner never stores an interval that ends after a station's newest reading (`runner.py` module docstring);
  - the forecasts use data up to the run hour minus 2 h (`real_time` in each `run_model.py`).

## Questions I am least confident about

1. **The two groups.** Is a second `TimeSeries` on another version date, in the same process and bucket after the
   first group's upload, safe with tethys-utils 0.7.36? Does the first group's rewrite of `datasets.json` (or any
   other shared object) change what the second group reads or writes? Does the per-group baseline, read just before
   each group's write, give the guard what it needs, and what would a baseline read once for the whole row miss?
2. **The wait as the "always after" guarantee.** Is "every fed collection has published the interval ending at the
   top of the current hour" true only after this hour's envlib run has published that dataset? Check it against the
   runner (stations that report late, a deep run, a heal, a run that fails one dataset, `create`/`backfill` run by
   hand, and the API's mirror order). Is reading `envlib.time_end` and `envlib.frequency_interval` from
   `/collections/{id}` the right source, and does a satisfied wait guarantee that the `/area` read then sees the new
   data? What happens at an hour boundary, with clock skew between the swarm nodes, or when the wait's cap expires?
3. **The cap, timeout and schedule.** `WAIT_MINUTES` with `timeout WAIT_MINUTES + 15 m`, cron :47, `skip-running`,
   the next hour's runs, and the MDC forecast at :55 every 3 h. Any overlap that can make two writers, or a writer and
   a reader, collide in a way that matters?
4. **The int16 stage.** What does tethys-utils actually store for an out-of-range value, and is "`compare.py`
   expects envlib's value passed through the dataset's own encoding" a sound expectation or an escape route for real
   errors?
5. **The station comparison and the stop-updating list.** Are the counts in the plan's table right, is every forecast
   input station fed, and does anything a tethys reader relies on change for the shared stations (names, refs,
   altitude, a station's `time_range`, the catalogue's `time_range`)?
6. **The checks.** Do the planned rehearsal modes (each read of each group failed in turn; two wait modes) and the
   four mutants exercise the new code paths, or is any of them unable to fail? What else should fail on purpose?
7. **The cutover.** Removing both old stacks between :00 and :30 UTC, then deploying: is that order enough to keep two
   writers out of the same chunks, given the old extractions' run times in `data/swarm-timings.md`?

## Deliverable

A ranked list of findings, most serious first: what it is, why it matters, your confidence, what has to happen for
it to bite, and the evidence (the file and line, or the command and its actual output). For every finding you mark
verified, state **(a)** what you executed or derived, and **(b)** what it depends on that you did *not* check
(assumptions inherited from me, baselines taken on trust, alternatives not tried). Clause (b) is the one I need most.
Give the scope of each check as well: which stations, products, groups or modes it covered.

Do not report a version, a timing or an output you did not observe; "I reasoned this from the source" is a good
answer, and invented provenance is worse than none. Refuting one of my claims with evidence is a valuable outcome.
If part of the plan is sound, say what you checked to conclude that, not that it looks reasonable.

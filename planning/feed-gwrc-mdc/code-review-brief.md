# Code review — one tethys feed job writing two councils' products into one bucket

## Framing

I am the author of the code below and I am reviewing my own work. I want an independent technical critique before
it is deployed. Be direct; if something is wrong, say so and show why.

Context. tethys is a legacy environmental time-series system (netCDF chunks in public S3 under JSON catalogues);
envlib is its successor. A short-lived job, `tethys-extraction-envlib`, copies envlib's values back into tethys's
existing products with tethys's own writer library (tethys-utils 0.7.36), so tethys readers keep working until tethys
retires. It has fed one council (GDC) since 2026-12-05. The change adds two more, MDC and GWRC, whose tethys products
share one bucket (`gwrc-env`) at two version dates. Ordinary data plumbing; nothing targets a third party.

What changed (diff `tethys-extraction-envlib/` against `tethys-extraction-envlib-HEAD/`, the committed versions):
- `feed.py`: a row of `transfers.yml` now groups its products by tethys version date (`versions`); the groups are
  written one after another in one process, each with its own baseline and guard; a group is written once envlib has
  published the current hour for all of its collections (`envlib_behind`, read from the API's `/collections/{id}`),
  with one deadline (`WAIT_MINUTES`) from the start; a timeout's SIGTERM raises `FeedKilled`, a `BaseException`;
  `--now` and `--wait-minutes` for rehearsals.
- `transfers.yml`: GDC's row in the new shape; the new `gwrc-env` row; `known_unequal` per product.
- `docker-swarm.yml`: the new service; both services' timeout.
- `checks/compare.py` (the post-cutover check): the resolver; check c skips `known_unequal` stations; a new planted
  defect; the quiet window.
- `checks/rehearse.py` (the moto rehearsal): pass rules per group; one logical read failed per mode; pinned
  `/collections` answers; a kill mode; two wait modes.
- `checks/feed_mutants.py` (new): six mutants of `feed.py`, each run against the rehearsal.
- `README.md`.

The approved plan is `PLAN.md` (draft 2, after a plan review). The scope also holds:
- `tethys-libs-installed/`: the installed tethys-utils, tethysts, tethys-data-models and s3tethys, and sentry-sdk's
  excepthook (`VERSIONS.txt`). Treat these as the code the job drives.
- `tethys-extraction-base/`: the legacy base image's pins.
- `envlib-api/envlib_api/`: the EDR API the job reads, its refresher and mirror (`refresher.py`, `mirror.py`), and the
  collection document (`api/edr.py`).
- `envlib-ingest-base/runner.py`: the envlib ingest runner whose runs the job must follow.
- `data/`: the rehearsal logs of the change (`rehearse-gwrc-env.log`, `rehearse-gdc.log`, `feed-mutants.log`), the
  bucket's catalogue, the station comparison and swarm run times.

User rulings the code must respect (not up for review, but do say if one breaks something): tethys-utils' normal
merge, not a custom rewrite; each run writes the last 7 days plus 2 hours; one cron service per bucket; MDC's group
first; the three stations whose int16 stage wraps above 32.7675 m keep being written and are skipped by check c by
name; the stations envlib leaves out stop updating.

## How I would like you to work

- **Check the claims, do not take them.** Re-derive anything a conclusion of yours depends on.
- **Execution means running the code under review.** A finding unsupported by a command you actually ran is weighted
  as reading. The harness runs here:

  ```sh
  cd /scratch/work/scope/tethys-extraction-envlib
  export UV_PROJECT_ENVIRONMENT=/opt/envs/feed
  uv sync --frozen
  uv run --frozen python checks/rehearse.py --transfer gwrc-env --modes clean --compare
  uv run --frozen python checks/rehearse.py --transfer gwrc-env --only kill
  uv run --frozen python checks/rehearse.py --transfer gwrc-env --only wait
  uv run --frozen python checks/rehearse.py --transfer gdc --modes clean
  ```

  The first `gwrc-env` run copies the bucket's live objects (about 15 MB) from tethys's public bucket into
  `~/data/tethys-feed-rehearsal/`, and every run forwards envlib API reads to the public API
  (`https://api.envlib.xyz`), caching each answer. `--only TEXT` selects failure modes by label, for example
  `--only "group 2023-03-20: datasets.json read 7"`. `checks/feed_mutants.py` runs the mutants. Mutating a copy to see
  whether a check fires is encouraged; use `PYTHONDONTWRITEBYTECODE=1`.
- **Evidence for every experiment.** For each experiment a finding rests on, paste its command and raw output into
  your reply, whoever ran it.
- **Look for what I did not think to check.** The questions below are where I suspect I am weak, which is exactly
  the wrong place to stop.
- **Separate severity.** "Can damage or blank a tethys reader's data, or let a damaging run pass a check" is a
  different class from "I would write this differently".
- The public envlib API and tethys's public bucket are read-only and may be used sparingly. Never write to a real
  bucket. The job's production API address is on a private network and is not reachable.

## Questions I am least confident about

1. **`run`'s loop.** The ready/late selection, the removal of groups from `pending` while iterating a copy, a group
   whose `/collections` read fails, the deadline on `time.monotonic`, and the stale check from the fixed `now`. Can a
   group be written twice, skipped silently, or loop forever? Does any exception other than `FeedKilled` escape a
   group and stop the next one, and should it?
2. **The wait's target.** `collection_target` and `envlib_behind` against the runner (`runner.py`) and the API's
   mirror order (`mirror.py`): is "every collection has published the interval ending at the top of the hour" true
   only after this hour's envlib run? Edge cases: the `step` products, a collection with no regular interval, an
   hour boundary during the run, a stale API mirror.
3. **`FeedKilled`.** Does the kill stop the run at every point (the wait, a baseline read, tethys-utils' worker
   processes and threads, the upload), and does it still reach Sentry (`sentry_sdk` 1.10.1's excepthook)? What does a
   SIGKILL a minute later leave behind?
4. **The rehearsal as a judge.** Does each failure mode fail exactly the read it names (the retry-gap rule in
   `Proxy.public_get`), and could a mode pass for the wrong reason? Is the per-group pass rule complete (the failed
   group unchanged, refused or crashed before its upload; the other group written and equal to envlib)? Can the kill
   mode or either wait mode pass when the behaviour it targets is broken? Is the proxy's pinned collection end
   realistic, too generous or too strict?
5. **`compare.py`.** Is the `known_unequal` skip limited to the stations it names, and is any check blind to a
   failure that matters at `gwrc-env` (two groups, the orphan chunk, the chunkless station, stations envlib does not
   carry)? Does each planted defect target a row its check actually compares?
6. **GDC.** Does anything in the change alter what GDC's service does or writes?
7. **Config and deployment.** `check_row`'s refusals, the `--now` refusal, the timeout arithmetic in
   `docker-swarm.yml` against `WAIT_MINUTES`, and the new service block.

## Deliverable

A ranked list of findings, most serious first: what it is, why it matters, your confidence, what has to happen for
it to bite, and the evidence (the file and line, or the command and its actual output). For every finding you mark
verified, state **(a)** what you executed or derived, and **(b)** what it depends on that you did *not* check
(assumptions inherited from me, baselines taken on trust, alternatives not tried). Clause (b) is the one I need most.
Give the scope of each check as well: which groups, products, modes or mutants it covered.

Do not report a version, a timing or an output you did not observe; "I reasoned this from the source" is a good
answer, and invented provenance is worse than none. Refuting one of my claims with evidence is a valuable outcome.
If part of the code is sound, say what you checked to conclude that, not that it looks reasonable.

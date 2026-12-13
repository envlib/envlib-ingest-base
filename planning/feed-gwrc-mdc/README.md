# MDC and GWRC join the envlib→tethys feed: the plan's evidence (2026-12-09/10)

The plan: `~/.claude/plans/ticklish-frolicking-wolf-of-ceba2253-8206-473f-a32c-5da5bc9c7560.md`, draft 2. Its review,
round `tethys-feed-gwrc-mdc-plan-1`, is in `~/git/ai-review-harness/results/tethys-feed-gwrc-mdc-plan-1/` (both
reports, the synthesis, and Mike's rulings). The record is `planning/hilltop-migration.md`.

| file | what |
|---|---|
| `bucket.py`, `bucket.json` | every dataset in tethys's `gwrc-env` bucket (public catalogue, 2026-12-09), with its versions and encoding |
| `writers.py`, `writers.txt` | the active datasets and swarm schedule of each tethys config that names `gwrc-env` (secret lines skipped) |
| `stations.py`, `stations.json`, `stations.log` | per fed product, envlib's stations (public API) against tethys's stations file, and the forecast input stations (2026-12-09). This run's "name differs" counts are wrong: the script read `station_name`, while the API gives `label`. |
| `stations-fixed.json`, `stations-fixed.log` | the same comparison with the script fixed (2026-12-10): 0 names differ, and every count is as before |
| `swarm-timings.md` | run start and end times of the relevant swarm services (2026-12-09, read-only) |
| `stage_scope.py`, `sweep.py` | how the review scope was staged with secrets redacted, and the secret sweep (with its planted-secret check) |
| `review-brief.md` | the brief both review arms received |
| `stage_code_scope.py`, `value_sweep.py`, `code-review-brief.md` | the code review `tethys-feed-gwrc-mdc-code-1` (Fable alone): its scope, the value check of real key-shaped values (it catches a planted one), and its brief |

**The scope's secret sweep.** `sweep.py` checks patterns only. On 2026-12-10, after the round, the value check was
also run on the staged scope: 118 key-shaped values taken from 95 files (the tethys extractions' and forecasts'
`parameters.yml`, their `env_data.py` and `run_model.py`, and `~/.envlib/*`) were each searched with `grep -F`,
without printing them. There were 5 hits, all from two values: the public catalogue path `envlib-commons/catalogue`
(a `db_key`) and the code expression `run_date.strftime(`. No key or DSN was in the scope.

Run the scripts with `uv run --no-project --with requests --with zstandard python <script> <out>` (`writers.py`
needs `pyyaml`). Each reads only public endpoints, except `writers.py`, which reads the local tethys repos.

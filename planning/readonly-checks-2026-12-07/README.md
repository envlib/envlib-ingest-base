# Read-only checks, 2026-12-07

Scripts behind the OPEN_WORK updates of 2026-12-07. Each one only reads (HTTP GETs of public db objects, S3
listings, catalogue queries, saved logs). Credentials come from the named toml at run time.

| script | what it shows | how it was run |
|---|---|---|
| `dbobj.py` | each commons dataset's db object, split into manifest, metadata and index, with its key count, the index's bucket-table offset and its zstd-3 size | `uv run python dbobj.py gdc fenz ecan` (from an env with envlib, ebooklet, zstandard) |
| `versions.py` | how many versions B2 holds of one key, and their dates | `uv run --no-project --with boto3 python versions.py ~/.envlib/gdc.toml member envlib/gdc-env/gdc-streamflow` |
| `tversions.py` | the version history under GDC's `tethys/` prefix (could the 2026-11 overwrite be restored?) | `uv run --no-project --with boto3 python tversions.py` |
| `lifecycle.py` | a bucket's lifecycle rules (the ingest keys are not entitled to read them) | as `versions.py`, without the key argument |
| `fenz_ends.py` | the catalogue `time_end` of FENZ's 11 commons and 18 restricted datasets | `uv run python fenz_ends.py` (from `envlib-ingest-fenz`) |
| `holds.py` | an upper bound on each dataset's lock hold per run, from saved swarm logs (`docker service logs --timestamps --raw <service>`) | `python3 holds.py <service>.log …` |
| `repoint_control.py` | the endpoint half of envlib 0.3.0's re-point refusal, exactly: each of the 53 live entries' stored endpoint against its writer toml's, normalised; the key half only weakly (the key's suffix must appear in the writer's repo, not be computed per dataset; see its docstring). Result 2026-12-07: 53 of 53 match; a planted GDC endpoint mismatch flagged exactly GDC's 6 | `uv run python repoint_control.py` (from `envlib-ingest-fenz`) |

The logs `holds.py` read are in `~/data/lock-lease-20261206/` (not in git).

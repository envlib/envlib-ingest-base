"""envlib-ingest-base: shared toolkit for envlib data-ingest repos.

- ``resample``: source-agnostic time-series resampling (exact trapezoidal mean; accumulation sum; from 0.12.0 an
  event sum for tipping buckets that log each tip).
- ``tsortho``: build + idempotent commons-update of station (ts_ortho) datasets.
- ``tsforecast``: build + append of point-forecast (ts_forecast) datasets, one run at a time.
- ``stations``: station identity, altitude and text-field helpers shared by both builders.
- ``intervals``: evidence for a station's logging interval (subhourly interval and start choices).
- ``quality``: NEMS quality codes: the ancillary declaration, the ranking, the worst code per interval.
- ``runner``: a system-agnostic runner that keeps one source's station datasets up to date (update,
  create, supervised backfill), over a small adapter interface.
- ``hilltop``, ``hilltop_assess``, ``hilltop_survey``, ``hilltop_council``: a Hilltop source adapter (and the
  runner's ``HilltopAdapter``), its site assessment, a server survey, and (0.12.0) a council repo's datasets and
  commands; (0.12.1) GWRC's flow unit, per-series site exclusions, and a failed MeasurementList request that refuses
  one site rather than the whole check; (0.12.2) an empty MeasurementList counted as a failed request, and a cache
  estimate that samples only series in its window. Behind the ``[hilltop]`` extra and never imported here, so the
  core stays pandas-free.
- ``fenz``: the FENZ fire-weather adapter and a reader of tethys's FENZ history (0.11.0), and a reader of FENZ's own
  2021 archive (0.11.3), behind the ``[fenz]`` extra and never imported here.
- ``sos`` (0.15.0): a source for councils that publish Aquarius through a 52North SOS server (BOPRC, ORC), read with
  ThinSOS behind the Hilltop council machinery; behind the ``[sos]`` extra and never imported here.
"""

from envlib_ingest_base.resample import mark_missing_slots, resample
from envlib_ingest_base.tsforecast import build_and_push, merge_run, update_and_push
from envlib_ingest_base.tsforecast import build_local as build_forecast_local
from envlib_ingest_base.tsortho import (
    build_and_publish,
    build_local,
    compare_datasets,
    group_bytes_for,
    merge_dataset,
    rechunk_copy,
    update_and_publish,
)

__version__ = '0.16.0'
__all__ = [
    'build_and_publish',
    'build_and_push',
    'build_forecast_local',
    'build_local',
    'compare_datasets',
    'group_bytes_for',
    'mark_missing_slots',
    'merge_dataset',
    'merge_run',
    'rechunk_copy',
    'resample',
    'update_and_publish',
    'update_and_push',
]

# envlib-ingest-base

Shared, tested toolkit for the envlib data-ingest family — and the Docker base image that carries
the envlib stack pre-installed. Ingest repos depend on this package and build `FROM` its image, so
the tricky, reusable machinery is written and tested **once** instead of copied per repo.

Modules:

- **`resample`** — source-agnostic resampling of irregular / gappy station telemetry to a fixed cadence.
- **`tsortho`** — build + idempotent commons-update of station (`ts_ortho`) datasets.
- **`tsforecast`** — build + append of point-forecast (`ts_forecast`) datasets.
- **`intervals`** — evidence for a station's logging interval, for choosing a subhourly product's
  interval and each station's start (0.9.0).
- **`hilltop`**, **`hilltop_assess`**, **`hilltop_survey`** — a Hilltop source adapter, its site assessment
  and a survey of everything a server logs, behind the optional `[hilltop]` extra (0.9.0; the survey and
  `HilltopAdapter` 0.10.0; see "Hilltop sources" below).
- **`runner`** — a system-agnostic runner that keeps one source's station datasets up to date: the cron
  update, `create` and a supervised `backfill` (0.10.0; see "The runner" below).
- **`quality`** — NEMS quality codes: the ancillary declaration, the ranking and the worst code per
  interval (0.10.0).

The package is deliberately **pandas-free** (numpy + shapely + the envlib stack only). Data flows
through it as plain numpy arrays and dicts — the same shapes cfdb ingests — while pandas objects
still work as *inputs* by duck-typing (see below).

## Install / use from an ingest repo

```toml
# pyproject.toml
dependencies = ["envlib-ingest-base", ...]
# for local dev against a sibling checkout (drop once it's on PyPI):
[tool.uv.sources]
envlib-ingest-base = { path = "../envlib-ingest-base", editable = true }
```

```python
from envlib_ingest_base import (
    resample,                               # resampling (statistic keyed to envlib metadata)
    build_local, merge_dataset,             # ts_ortho (cfdb-level)
    build_and_publish, update_and_publish,  # ts_ortho + commons publish
)
```

---

## Resampling (`resample`)

Turn a single station's raw `(times, values)` into a fixed-cadence series, returned as a plain
**`(times, values)` tuple**: ascending `datetime64[us]` **interval-start** labels (envlib
convention; pass UTC in, get UTC out) + `float64` values. Unpack immediately —
`t, v = resample(...)` — and test emptiness as `t.size == 0` (never `len()`/truthiness on
the pair itself, which is always 2/truthy).

**Inputs** are anything convertible to `datetime64`: ISO-format strings, `datetime64` arrays of
any unit, python `datetime` objects, or pandas DatetimeIndex/Series (tz-aware converts to
UTC-naive) — no pandas required by the toolkit itself. Time is handled in **microseconds**
(python `datetime`'s native resolution; ±290k-year range, so overflow is a non-issue in
practice). `None`/`NaT`/`NaN` entries are dropped; non-numeric values raise rather than
coercing silently.

Two kinds, matching the two physical measurement types. Both are epoch-anchored (labels are
multiples of `freq` since 1970-01-01) — identical to pandas for any `freq` that divides 24 h.

### Missing data and aggregation rules

These rules are the core of the toolkit and deliberate (design rulings 2026-07-17/18); read
them before producing a dataset.

**The estimator spans beyond the aggregation interval and must be told where to stop
(`max_gap`); once stopped, each interval is judged by how much of it remains covered
(`min_coverage`).** These two rules are anchored to two different clocks and are NOT derivable
from each other; the third is the sum's own:

1. **The gap rule — the data's clock.** The mean treats the signal as piecewise-linear
   between consecutive readings, regardless of interval boundaries — so it needs a rule for
   when interpolation stops being honest. That rule is a property of the *source's sampling
   design*, never of the output frequency: by default, a segment longer than
   `gap_multiplier ×` the **local median native interval** is a *hole* that is never
   interpolated across. The median is local (a rolling window of segments), so a station
   that logged 30-min data twenty years ago and 5-min data today is judged by each era's own
   cadence — a global median would misclassify one era wholesale. A 5-min site therefore
   gets a ~15-min threshold and a 60-min site ~3 h, at any output freq.
2. **The coverage rule — the output's clock.** After holes are excluded, an interval covered
   below `min_coverage` is **absent** rather than summarized from too little data. The
   default `0.75` follows common climatological completeness practice and is deliberately
   conservative: telemetry missingness is not random — outages correlate with the extreme
   events you most want recorded. For the mean, coverage is the non-hole time fraction; for
   the **sum**, each reading covers its accumulation slot, capped at **one local native
   interval** — a reading after skipped slots covers only its own slot, so losses are never
   credited as measured. An hour holding 8 of its 12 five-minute rain slots is *missing*,
   never published as a silent undercount. **The interval holding a series' first stamp (a reading
   or a missing-slot marker) is never output** (0.9.0), whatever `min_coverage` is: the data
   before that stamp is unknown, and when the series is one fetch window the interval is cut by
   the window's start. Before 0.9.0 that partial total was published and overwrote the complete
   stored one on merge; overlapping fetch windows now cover each other's first interval instead.
   (A single-reading series is the same case.)
3. **The straddle rule — sums only, unconditional** (0.9.0). A reading's accumulation slot is
   the span it is credited with (back to the previous reading, capped at one local native
   interval). If an interval boundary lies *strictly inside* that slot, the reading's total
   belongs to more than one interval, so **every interval its slot touches is absent**. A 10-min
   gauge resampled to 5 min, daily manual reads resampled to 1 h, or 3-hourly totals resampled
   to 1 h therefore store nothing in those intervals instead of a misplaced total, and
   `min_coverage=0` does not lift it. Unrounded timestamp jitter straddles too, so a jittery
   feed must declare `round_to`. **Its limit is the slot estimate** (below).

Sums assume **per-slot totals** (each reading is the accumulation over its own reporting
slot). Feeds from totalizing gauges (since-last-report accumulations) must be differenced
upstream, and resampling accumulations *finer* than their native interval is refused by the
straddle rule.

**The slot estimate, and what it cannot see.** The stamps alone don't say how long a stretch each
total covers, so the sum takes a reading's slot to be the local median spacing (15 segments).
Three consequences:

- *A short coarse run is invisible.* Up to 7 coarser readings inside a finer era, or a few at a
  series edge, are credited one fine slot, do not straddle, and are stored whole: wrong values. A
  subhourly product's configured start keeps known coarse eras out, and `intervals.fit_report` is
  how an update notices a station that starts logging coarser.
- *Losses inflate the median.* Where many slots are left out, a reading after a lost slot is credited
  it: an interval holding fewer slots than its coverage claims is published, or a real total is
  refused (measured at ECan, 2026-11-28: 3 of 90 hourly rain gauges leave out enough hours to read
  as 2-hourly).
- *An accumulating logger* that puts a dropout's rain into its next reading looks like per-slot
  totals and cannot be detected.

**Missing-slot markers** (0.9.0) fix the second. A source that knows its slot calls
`mark_missing_slots(times, values, slot, start=..., round_to=...)`, which inserts a NaN at every
left-out slot. For the sum a NaN is a marker: the reading after it covers only its own slot, and the
marker itself adds no value or coverage and makes no interval. (For `mean` and `point`, NaN is
dropped as before.) **A marker is the source vouching for its slot: it switches the straddle rule
off for the reading after it**, so a reading whose true slot is longer would be stored whole in one
interval. So no marker is placed anywhere in the gap before a reading that is off the slot grid
after rounding, or that the caller `protect`s. `intervals.subhourly_series` protects the readings
that straddle in the unmarked series and those in a stretch whose *shortest* local spacing exceeds
the slot: a coarse era never has two readings one slot apart, while a gauge that only leaves slots
out does whenever it reports in a row. `start` is the fetch window's start, estimated never earlier than the true one:
slots are marked from there, so the first reading after a dry spell or an outage inside the
window keeps its interval (a gauge that sends only wet hours, such as ECan 217810, needs this).

Common parameters:

| param | default | meaning |
|---|---|---|
| `freq` | `'1h'` | output cadence: `'<n><unit>'` with unit in `h`, `min`, `s`, `D` (e.g. `'1h'`, `'15min'`), the envlib CV code `'day'`, or a `np.timedelta64` / `datetime.timedelta`. Anything else — including `'0min'`, negative/NaT/calendar timedeltas — raises. |
| `max_gap` | `None` | absolute hole threshold (same forms as `freq`, e.g. `'2h'`); `None` ⇒ adaptive (the local-median rule above). |
| `gap_multiplier` | `3.0` | adaptive threshold = `gap_multiplier × local median(native interval)`. |
| `min_coverage` | `0.75` | both kinds: an interval covered below this fraction is absent. `0` disables. Float comparison at the boundary — prefer binary-friendly fractions (0.75, 0.5). |
| `round_to` | `None` | the source's **true timestamp precision** (same forms as `freq`, e.g. `'1min'`). Timestamps are rounded to the nearest multiple before binning — a boundary reading jittered to `11:00:01` bins into the correct hour, and two jittery renderings of one reading collide and merge via the duplicate collapse instead of double-counting. |

### `resample(times, values, *, statistic='mean', freq='1h', max_gap=None, gap_multiplier=3.0, min_coverage=0.75, round_to=None)`

One entry point; `statistic` selects both the aggregation and the signal model behind it — pass
the dataset's envlib **`aggregation_statistic`** metadata value, so the declared identity and the
computation can never drift (the same single-source-of-truth pattern tsortho uses for
`frequency_interval`). Future statistics of the instantaneous signal (median/min/max share its
segment machinery, differing only in the final reduction) will slot in without an API change;
unknown values raise.

#### `statistic='mean'` — instantaneous signals

Exact **trapezoidal time-weighted mean** for an instantaneous signal (river stage, flow). The signal
is treated as piecewise-linear between observations and integrated over each interval — exact for any
spacing. For grid-aligned regular data this is the trapezoid-rule mean (interval endpoints carry
half-weight): it coincides with the plain arithmetic mean for linear ramps but is NOT pandas'
left-closed `.resample().mean()`.

```python
from envlib_ingest_base import resample

# irregular spacing: 10 @ 00:00, 20 @ 00:15, 100 @ 01:00
times = ['2024-06-01 00:00', '2024-06-01 00:15', '2024-06-01 01:00']
t, v = resample(times, [10.0, 20.0, 100.0])
# t -> ['2024-06-01T00:00']    (datetime64[us])
# v -> [48.75]                 # time-weighted (the 45-min stretch near 100 dominates),
#                              # NOT the equal-weight 37.5 a naive .resample().mean() gives
```

Gaps are dropped, never ramped across:

```python
times = ['2024-06-01 00:00', '2024-06-01 01:00', '2024-06-01 02:00',
         '2024-06-01 12:00', '2024-06-01 13:00']
t, v = resample(times, [0.0, 0.0, 0.0, 120.0, 120.0])
# t -> ['2024-06-01T00:00', '2024-06-01T01:00', '2024-06-01T12:00']
# v -> [0.0, 0.0, 120.0]    # hours 02:00–11:00 are ABSENT (outage), not contaminated by 120
```

#### `statistic='sum'` — accumulations

Right-closed interval **sum** for an accumulation signal (rainfall): an interval with **no**
reading is missing (absent from the output), never a fabricated `0`, while a genuinely reported
`0.0` is kept. A reading is attributed to the interval it *closes* (interval-start label).
Duplicate timestamps collapse by mean before summing (the same reading served twice must not
double-count).

```python
# hourly rain totals; note the 03:00–06:00 outage
times = ['2024-06-01 01:00', '2024-06-01 02:00', '2024-06-01 03:00', '2024-06-01 07:00']
t, v = resample(times, [0.2, 0.0, 0.5, 1.0], statistic='sum')
# t -> ['2024-06-01T01:00', '2024-06-01T02:00', '2024-06-01T06:00']
# v -> [0.0, 0.5, 1.0]    # reported 0.0 kept (a confirmed dry hour);
#                         # hours 03:00–05:00 ABSENT (no reading) — never fabricated as 0;
#                         # 00:00 ABSENT: the first reading's slot start is unknowable
```

A total that would land in more than one interval is refused, not misplaced:

```python
import numpy as np

# 10-min totals of 1.0 mm
times = np.arange(np.datetime64('2024-06-01T00:10'), np.datetime64('2024-06-01T02:10'), np.timedelta64(10, 'm'))
resample(times, np.ones(times.size), statistic='sum', freq='5min')   # -> empty: every slot straddles
resample(times, np.ones(times.size), statistic='sum', freq='30min')  # -> 00:30, 01:00, 01:30, each 3.0
```

#### `statistic='point'` — instantaneous samples published as-is

Identity **pass-through** for a dataset that publishes readings at their native cadence (a 15-min
flow record published as 15-min points). After rounding to `round_to`, a reading exactly on the
epoch-anchored `freq` grid is kept with its value untouched. An off-grid reading is absent, and an
absent stamp stays absent: nothing is interpolated. Two readings on one stamp **raise** instead of
merging, since averaging them would publish a value nobody measured. A producer that wants jittered
stamps snapped onto the grid passes `round_to=freq`. `max_gap`, `gap_multiplier` and
`min_coverage` are accepted and unused, because no interval is estimated.

```python
times = ['2024-06-01 00:00', '2024-06-01 00:07', '2024-06-01 00:15', '2024-06-01 00:45']
t, v = resample(times, [1.0, 2.0, 1000.0, 3.0], statistic='point', freq='15min')
# t -> ['2024-06-01T00:00', '2024-06-01T00:15', '2024-06-01T00:45']
# v -> [1.0, 1000.0, 3.0]   # values untouched; 00:07 is off-grid and absent; 00:30 stays absent
```

Not to be confused with `statistic='mean'` at the source's own cadence: that one returns interval
means (averages of neighbouring readings), as its declaration says.

`resample` returns `(times, values)` only. A producer carrying an ancillary per reading (such as a
quality code) re-joins it to the returned stamps by exact match.

Config-driven pipelines key both `statistic` and `freq` straight off the dataset's metadata:

```python
t, v = resample(times, values,
                statistic=cfg['metadata']['aggregation_statistic'],
                freq=cfg['metadata']['frequency_interval'])
```

---

## Station datasets (`tsortho`)

Build and update envlib `ts_ortho` datasets — an orthogonal `(point, time)` layout: a geometry
coordinate of shapely Points (one per station), a shared **dense fixed-step time axis at the
cadence declared by `meta.frequency_interval`**, one data variable named after `meta.variable`,
and per-station metadata as auxiliary `(point,)` variables — the established nomenclature for
station data in envlib ts_ortho datasets:

- `station_id` — envlib's deterministic *geometry* hash (`compute_station_id`); changes if the
  provider corrects a site's coordinates. Carries the CF `cf_role = "timeseries_id"` marking it as
  the timeseries instance identifier (cfdb writes the global `featureType = "timeSeries"`).
- `station_name` — the human-readable name.
- `station_ref` — the **source's native identifier** (the stations-dict key, e.g. an ECan site
  number): the stable join key back to the provider's own records.
- `station_alt_name`, `station_lawa_id`, `station_comment` — optional text (0.9.0): another name
  the source gives the station (a former name or an archive number), its Land, Air, Water Aotearoa
  site id, and the source's free-text notes (for example gauge-datum notes). Same rule as altitude:
  a variable is created only when a source supplies a value under the stations-dict key
  `alt_name`, `lawa_id` or `comment`; missing values (`None`, NaN, blank) are stored as missing;
  the text is stored exactly (UTF-8); a non-text value raises. A merge writes new stations' values,
  and warns when the dataset has no variable for a field the stations carry (rebuild to add it).
  A consumer that already passed these keys starts writing them at its next build.
- `station_altitude` — station elevation in metres (CF `standard_name = "altitude"`). **Optional**:
  created only when a source supplies a non-null `'altitude'` value in the stations dict (a source
  with none, e.g. ECan — or one whose altitude column is all-null — gets no such variable); NaN for
  any individual station lacking a value. Stored **as-reported** (unpacked float32, **no declared
  precision** — survey accuracy varies station-to-station and isn't characterised), and QC'd against
  a universal plausibility band (`valid_min = -500`, `valid_max = 9000` m, persisted as attrs);
  out-of-range values (incl `-9999`-type sentinels, ±inf) become missing with a warning, while a
  non-coercible value raises (that's an adapter bug, not a sentinel).

Each station var carries a CF `long_name` (and `station_id`/`station_ref` a `comment`); these
back-fill onto pre-existing datasets on the next update run. Station metadata is **written once**,
when a station first appears — it is not revised on later merges (correcting it needs a rebuild).
Version notes: `station_ref` exists in datasets built by toolkit >= 0.1.2 (merging *new stations*
into an older dataset raises — rebuild it — while revise-only merges keep working); the CF attrs
and `station_altitude` land from toolkit >= 0.1.4.

Station **geometry** is canonicalized through `envlib.canonical_station_point` before it is
stored, from toolkit >= 0.3.1 (which is why that release floors `envlib>=0.1.4`). Without it, a
source supplying more than 5 decimal places of longitude/latitude could write a point that cfdb
re-rounds on the way in, leaving a stored geometry that no longer derives the stored `station_id`
— a dataset that then fails `publish()` forever. Ids are unaffected, so this changed nothing for
stations already stored; datasets built by earlier toolkits need no rebuild. Two stations that
round to the same point (within ~1 m) are now rejected at build with both refs named, instead of
dying inside cfdb's coordinate-uniqueness check.

**The envlib metadata is the single source of truth for the cadence** — there is no `freq`
parameter. `frequency_interval` is a closed envlib vocabulary; only *fixed* codes work here
(`1min`…`30min`, `1h`…`12h`, `day` — `month`/`year`/`None` raise, a dense axis needs a fixed
duration). The time coordinate is stored in the cadence's **natural datetime64 unit** — a daily
dataset reads as `datetime64[D]`, hourly as `[h]`, 15-min as `[m]` — with an explicit step, so
the axis itself tells the reader the data's precision.

Two guards keep declared and actual cadence honest (both fail loud):

- *alignment* — every incoming timestamp must be an exact multiple of the declared step (the
  `resample_*` labels are, by construction, when resampled at the same freq the metadata declares);
- *phase* — a fixed cadence with a (reduced) `utc_offset` other than `+00:00` declares
  phase-anchored binning (e.g. local-midnight days) that the epoch-anchored resampler can't
  produce, and is rejected. Phase-anchored datasets are a planned follow-up (resampler `origin`).

Two documented limits: data resampled *coarser* than declared (daily labels are valid hour
multiples) builds a sparse-but-aligned axis the guards cannot detect; and string `.loc`/`truncate`
queries on a published dataset are truncated by numpy to the axis unit (`'…T06:00'` on a `[D]`
axis widens back to midnight — normal numpy semantics, worth knowing as a reader).

Two inputs recur:

- **`stations`** — a dict `{ref: {'lon': float, 'lat': float, 'name': str[, 'altitude': float,
  'alt_name': str, 'lawa_id': str, 'comment': str]}}`. From a pandas frame indexed by ref with those
  columns: `df.to_dict('index')`. The optional fields create their station variables
  automatically (above).
- **`series`** — a dict `{ref -> (times, values)}` of resampled tuples (the output of
  `resample_*` at the metadata's freq). Entries that are `None` or have `times.size == 0` are
  simply skipped.

```python
import envlib
from envlib_ingest_base import resample

stations = {
    'A': {'lon': 172.5, 'lat': -43.5, 'name': 'River A at X'},
    'B': {'lon': 171.9, 'lat': -43.1, 'name': 'River B at Y'},
}
series = {'A': resample(times_a, values_a), 'B': resample(times_b, values_b)}
meta = envlib.Metadata(
    feature='waterway', variable='streamflow', method='sensor_recording', product_code=None,
    processing_level='raw', owner='ecan', aggregation_statistic='mean', frequency_interval='1h',
    utc_offset='+00:00', spatial_resolution='point', version='1',
    license='CC-BY-4.0', attribution='Data licenced by Environment Canterbury (CC-BY-4.0).',
)
```

### `build_local(path, meta, stations, series, *, variable, units, precision, min_value, max_value, chunk_shape=None, standard_name=None, extra_var_attrs=None, ancillary=None, time_range=None, decoded_dtype='float32')`

Create a fresh local ts_ortho cfdb at the cadence of `meta.frequency_interval`. **Requires
cfdb >= 0.9.4** (older versions fabricate values when the packed encoder meets NaN or
out-of-range data — enforced at runtime). `min_value`/`max_value` are also the dataset's
**QC bounds** (values outside them, including ±inf, are stored as missing — pick physical
plausibility limits that cannot realistically be exceeded; persisted as `valid_min`/`valid_max`
attrs so merges apply the same filter). `precision` is
**decimal places** (cfdb picks the int packing width from `precision` + `min_value`/`max_value`);
pass `standard_name` to override envlib's auto-derived CF name. Returns the path.

**Chunks and write order.** The default `chunk_shape` is `(1, time_chunk)`: one station, and a time
chunk that is the first highly composite number of steps ≥ 2520 spanning whole days (2520 for hourly
data = 105 days; 10,080 for 15-minute data). It is not clipped to the build's length, because the
chunk shape is fixed for the dataset's life. The build writes **block by block** — every station's
chunk (and its ancillary planes) for one time block, then the next — because grouped remotes pack
chunks in write order: a block-major file keeps each time block in its own few groups, so the hourly
update re-uploads only the current block's groups. Peak memory is one block of one station.
Measured on 400 stations × 150,000 steps with the earlier row-at-a-time writer: ~11 MB peak, against
~480 MB for a single dense plane. The **dict** form of `series` still holds every station's arrays,
so the *caller* carries ~24 B per stored observation for the whole build (~784 MB on a 33 M-observation
source). For a large source, pass an iterable instead (below).

**One station at a time (`series` as an iterable).** `series` may be an iterable — typically a
generator — of `(ref, times, values, extras)`, so the build holds one station, never the dataset.
It then needs `time_range=(t0, t1)`, the axis extent, because an iterable cannot be read ahead (a
producer usually knows it from a cheap first pass). The guards the dict form applies to the whole
series run per station. The facts it reads off the whole series become checks: every station in
`stations` is yielded exactly once and has data, every stamp lies inside `time_range`, and the
stamps present span `time_range` exactly. Rows follow `stations`, whatever the yield order. Writes
go **station by station**, and a chunk where the station has neither a value nor an ancillary entry
is **not written at all** (it reads back as NaN), so a sparse station on a long axis costs only the
chunks it fills. The point chunk must be 1. The file is built at `<path>.partial` and renamed into
place only after every check passes, so a failed rebuild leaves a previous file intact.

```python
def stations_one_at_a_time():
    for ref in stations:
        t, v, codes = load_and_resample(ref)          # the producer's own per-station work
        yield ref, t, v, {'quality_code': codes}

build_local('flow.cfdb', meta, stations, stations_one_at_a_time(),
            time_range=(t_first, t_last), variable='streamflow', units='m^3/s',
            precision=4, min_value=0, max_value=100_000, ancillary=QC_SPEC)
```

Station-major order is right for per-key storage. Grouped storage packs chunks in write order, so
`build_and_publish` passes an iterator-built file through `rechunk_copy` (block-major) before a
grouped publish. `rechunk_copy` writes every chunk, so that path gives up the empty-chunk skip. A
station's stamps must be unique; duplicates raise.

**Decoded dtype.** Storage is a packed integer either way, and `decoded_dtype` is the float type
values pass through on the way in and out. `'float32'` (the default) holds about 7 significant
digits, so a value is rounded to float32 *before* it is packed: the last declared decimal is lost in
storage once `|value| × 10**precision` passes ~2²⁴, and decoding the file as float64 later cannot
recover it. For streamflow at precision 4 the error
grows with magnitude above ~1,000 m³/s, up to ~1.5e-3 near 16,000 m³/s (measured round trips,
2026-10-13). `'float64'` returns the declared precision exactly, at
twice the in-memory size when read.

**Interval label.** The `time` coordinate carries `time_label` (and `interval_minutes`) derived from
the metadata: `time_label='interval_start'` with the interval in minutes for any aggregated statistic,
and `time_label='instant'` for `aggregation_statistic='point'`. Readers can relabel without parsing
the description.

```python
from envlib_ingest_base import build_local

build_local('flow.cfdb', meta, stations, series,
            variable='streamflow', units='m^3/s',
            precision=4, min_value=0, max_value=100_000)   # -> uint32 packing, ~0.1 L/s resolution
```

The file validates against envlib directly:

```python
from envlib import Catalogue
Catalogue(remotes=[]).validate('flow.cfdb')   # {'metadata', 'dataset_version_id', 'state', ...}
```

#### Ancillary variables — per-timestep metadata *about* each value

`ancillary` declares companion `(point, time)` planes carrying information about each value rather
than more values — a per-observation quality grade on a quality-controlled product being the
motivating case. Their data rides along in each series entry as a third tuple slot:

```python
QC = {'quality_code': {'units': '1', 'precision': 0, 'min_value': 0, 'max_value': 1000,
                       'attrs': {'standard_name': 'quality_flag',
                                 'long_name': 'NEMS quality code'}}}

series = {'68801': (times, values, {'quality_code': codes})}   # extras paired 1:1 with values

build_local('flow.cfdb', meta, stations, series, variable='streamflow', units='m^3/s',
            precision=4, min_value=0, max_value=20_000, ancillary=QC)
```

The pairing is **positional and structural** — same length, same timestamps — so a value and its
grade cannot desynchronize; a ragged extras array raises before anything is written. The primary
variable gets a CF `ancillary_variables` attr naming the companions, and that attr is the roster
`merge_dataset` reads back: the stored dataset, never a caller argument, is the source of truth on
update. Incoming extras naming an undeclared variable **raise** — silently dropping per-timestep
quality data is unrecoverable without re-running the whole extraction.

Ancillaries are stored as **packed floats, not integers**: the entire merge/QC machinery is
NaN-based, and an integer plane cannot express "no incoming code" at all. `precision=0` with bounds
`0–1000` gives uint16 storage and a reserved fill that decodes to NaN. Their `valid_min`/`valid_max`
attrs are load-bearing rather than decorative — the encoder rejects below-min and non-finite values
but **passes above-max straight through**, so without them a merge falls back to the far wider
encodable range and a junk high code would persist silently.

### `merge_dataset(ds, stations, series, *, variable, allow_prepend=False, fill_only=False)`

Fold a recent window into an **open** ts_ortho dataset (cfdb `Dataset` or `EDataset`, opened `flag='w'`).
The cadence is read back from the dataset's own envlib attrs and cross-checked against the stored
axis (epoch-aligned origin, dense constant step — mismatches raise). Appends genuinely-new stations
and new steps, then read-modify-writes **one station at a time, each over its own window**, writing
incoming values **only where they are non-NaN** — so a station that is offline this window (or an
interval that resamples to NaN) is never clobbered. Idempotent for a fixed input window; a window
entirely before the axis start raises (no history prepending). Returns a small report dict.

Two options exist for a **supervised backfill**, never for a scheduled update (0.10.0).
`allow_prepend=True` extends the axis backwards to the earliest incoming step (cfdb's
`Coordinate.prepend`). No existing data chunk is rewritten: the history gets new chunks at negative
positions on the same chunk grid, so a grouped remote uploads only the history. In every merge, a slot whose
incoming value and ancillaries equal what is stored is not a change, and each station writes only the span
that changes, so re-supplying identical values rewrites no chunk (0.10.0). `fill_only=True`
writes a slot only where nothing is stored (the primary and every ancillary are NaN). The report
counts the declined incoming values (`kept_existing`), and those that would be stored differently
after the variable's own encoding (`kept_existing_differs`), plus `prepended_steps`.

A provider that corrects a continuing site's coordinates mints a new `station_id`, so the merge adds a
**second row with the same `station_ref`**. That is the intended behaviour (envlib stores both and
consumers decide continuity by `station_ref`), but it is logged as a warning naming the ref and both
ids, and counted in the report as `new_rows_for_existing_refs`.

**Memory is bounded by one station's window, not by the point dimension.** This previously read one
contiguous block spanning *every* station, sized from the global min/max incoming timestamp — so a
single station reporting one backdated value widened the read for all of them (measured: a routine
48-step merge went from 6 MB to 552 MB from one stale value). Per-station, a backdated value widens
only its own row. **Stations that supply nothing this run are not touched at all**, which also means
they are no longer rewritten — relevant to an `EDataset`, where a rewritten chunk is a pushed chunk.

⚠️ **The store is log-structured, so every merge grows the file** (each reporting station's tail
chunk is rewritten and the old block orphaned). A continuously-merged dataset needs `ds.prune()` to
reclaim it — cheap, local-only, and it preserves per-key timestamps so it cannot inflate the next
push. Prune after publishing.

```python
from cfdb import open_dataset
from envlib_ingest_base import merge_dataset

with open_dataset('flow.cfdb', flag='w') as ds:
    merge_dataset(ds, stations, series_recent, variable='streamflow')
    # -> {'new_stations': 0, 'new_steps': 24, 'written_block': 48, 'gap_steps': 0,
    #     'qc_rejected': 0, 'anc_qc_rejected': 0, 'dropped_before_axis': 0}
    # written_block: the WIDEST single station's window (the merge no longer has one global
    #            block). A large value now means one station genuinely carried a wide window,
    #            not that one stale timestamp stretched the block across every station.
    # gap_steps: steps left unfilled behind this window (pipeline downtime) — holes are NaN,
    #            so refetching a wider window and re-merging heals them
    # qc_rejected: values outside the encodable range set to NaN by the min/max QC
    # anc_qc_rejected: ancillary values outside their own declared bounds, set to NaN
```

When the dataset carries ancillary variables, the write is governed by a single **union mask**: a
slot counts as "supplied by this run" when the primary *or* any ancillary is non-NaN there, and
every plane is then taken from that run. So a stored (value, grade) pair always originates from one
run — a later run can never leave its value beside an earlier run's grade — and a grade whose whole
job is to explain an absence (NEMS 100, "missing record") is representable rather than dropped. A
value rejected by the primary QC bounds takes its grade with it.

Note the deliberate asymmetry: an all-NaN incoming slot leaves the stored pair untouched. That is
what protects an offline station's history, and it is also why this merge **cannot express a
retraction** — a source that revises a reading *to* missing has no way to say so. That needs an
explicit deletion path the toolkit does not currently have.

The primary and each ancillary are separate block writes, so an interruption between them can leave
new values beside old grades for one block. Re-running heals it, but only if a later window actually
covers the crashed block — the horizon guard forbids reaching arbitrarily far back, so a crash
outside every later window needs a supervised re-merge over that range.

### `build_and_publish(...)` / `update_and_publish(...)` — publish to the commons

Wrap the above with `envlib.Catalogue` + the ebooklet member/RCG connections.

```python
import ebooklet
from envlib import Catalogue
from envlib_ingest_base import build_and_publish, update_and_publish

member = ebooklet.S3Connection(access_key_id=..., access_key=..., bucket=..., endpoint_url=...,
                               db_key='datasets/ecan-streamflow',
                               db_url='https://b2.envlib.xyz/file/envlib/datasets/ecan-streamflow')
rcg = ebooklet.S3Connection(access_key_id=..., access_key=..., bucket=..., endpoint_url=...,
                            db_key='envlib-commons/catalogue')
cat = Catalogue(remotes=[rcg])

# FIRST run: build the full backfill locally, push data, then write the catalogue entry
build_and_publish(cat, 'flow.cfdb', member, rcg, meta, stations, series,
                  variable='streamflow', units='m^3/s',
                  precision=4, min_value=0, max_value=100_000)

# LATER runs: pull the remote, merge a recent window, push the diff, refresh the entry.
# The remote is pulled each call, so `path` can be an ephemeral cache (stateless containers OK).
update_and_publish(cat, 'flow.cfdb', member, rcg, stations, series_recent,
                   variable='streamflow')
```

**Remote storage layout** (the telemetry layout, decided 2026-10-08): by default
(`group_bytes='auto'`) `build_and_publish` publishes **grouped**, with `group_bytes_for(path,
variable)`: the largest power of two at most half a block (all stations × one time chunk), floored at
64 KiB. One block then spans at least two groups, so a single-station read stays exact, and an
hourly update uploads a few groups instead of one object per station. Pass an int to choose the size,
or `None` for per-key storage (one S3 object per chunk; e.g. a frozen dataset). Later pushes inherit
the mode and the recorded size. The measurements behind this are in ebooklet's
`planning/write-order-groups-evidence/telemetry-layout/RESULTS.md`; for chunk sizes on remotes in
general see cfdb's
[Chunk sizes for remote datasets](https://mullenkamp.github.io/cfdb/guide/s3-remote/#chunk-sizes-for-remote-datasets).

**Re-laying out an existing dataset**: `rechunk_copy(src, dst, time_chunk=...)` copies an open
ts_ortho dataset into an empty one with new time chunks, block by block, and `compare_datasets(a, b)`
lists every difference between two (attrs, CRS, coordinates, encodings and values; chunk shapes and
the time origin aside) as the gate before a republish.

`build_and_publish` takes the same keyword build args as `build_local`
(`variable`/`units`/`precision`/`min_value`/`max_value`/`standard_name`/…); `update_and_publish` only
needs `variable` (the dataset already exists). Both push the cfdb data **before** the catalogue entry,
and a crash between the two leaves the entry's advertised time-range safely *behind* the data (the next
run heals it).

**Lock leases** (0.8, ebooklet ≥ 0.12): both take `lock_lease=<seconds>`, a maximum hold on the
dataset's write lock for every session they open (`update_and_publish`: the merge, then the
publish).
- If a run dies or stalls while holding the lock, the next run that waits on it breaks the expired
  ticket instead of timing out until someone breaks it by hand.
- The stalled run's own commit is fenced and refused after its deadline.
- **The merge session's lock is checked before it closes (0.8.1).** That session never pushes, so
  ebooklet never checks it. If its lock was lost, `update_and_publish` raises `LockLostError`,
  deletes the working cache (`path` and its sidecars), and publishes nothing. Before 0.8.1, a
  merge that stalled past its lease could resume and publish its stale result over a newer
  commit, without an error.
- Declare a lease comfortably above the longest healthy session and well under the cron interval.
  For ECan's hourly runs that is `LOCK_LEASE` in `envlib-ingest-ecan-env/raw/config.py`.
- ebooklet refuses a lease for per-key storage (`group_bytes=None`).
- The commons catalogue's lock stays unleased: the catalogue is per-key (OPEN_WORK "Lease the
  commons catalogue").

---

## Hilltop sources (`hilltop`, `hilltop_assess`, `intervals`)

Most New Zealand councils serve their telemetry from Hilltop. The adapter reads one council's
server; the council's config, deployment and PROVENANCE live in the ingest repo that uses it.

```bash
pip install "envlib-ingest-base[hilltop]"   # brings hilltop-py >= 2.4.1 (and pandas)
```

```python
from envlib_ingest_base import hilltop
from envlib_ingest_base.intervals import subhourly_series, fit_report

src = hilltop.HilltopSource('http://hilltop.gdc.govt.nz/', 'data.hts', utc_offset='+12:00')
rows, no_coords = src.sites('Water Level')            # {SiteID: row}, one SiteList request
stations = hilltop.stations(rows)                     # station_ref = SiteID, name = SiteName
row = src.measurement(rows['423']['SiteName'], 'Flow', variable='streamflow', statistic='point')
t, v, q, n_conflicts = src.fetch(rows['423']['SiteName'], row, start, end)   # UTC, converted units
```

- **Station identity.** `station_ref` is the council's **SiteID** (text). Hilltop fetches by
  SiteName, which councils rename, so each run resolves SiteID → SiteName from one SiteList
  request; a missing or shared SiteID refuses. SiteName, Altitude (`7m` parses), FirstSynonym,
  LawaSiteID and Comment fill `station_name`, `station_altitude`, `station_alt_name`,
  `station_lawa_id` and `station_comment`. DataLicense and RecordingAuthority1 stay in the rows
  for the assessment and the config.
- **Measurement checks.** A measurement is read only from a `SimpleTimeSeries` datasource (not a
  check series) whose Interpolation fits the statistic (`Incremental` for a sum, `Instant` for a
  mean or a point) and whose Units are in `hilltop.UNITS`; otherwise the site is refused
  (`SiteRefused`). At GDC, `Flow` is the rated flow (`cumecs`), distinct from
  `Flow [Gauging Results]`.
- **Time.** The server's fixed local offset (NZST at the councils checked) converts both ways.
- **Errors.** Only GDC's exact wording `No data from <date time> to <date time>` (or an empty
  `<Hilltop>` reply) means "no data in this window"; every other server error, a nested `<Error>`,
  and a reply that is not a Hilltop document raise `FetchError`, because the texts for an unknown
  measurement vary between requests and a web server's error page must never be cached as empty. `fetch_many` reports failed sites and raises after
  `max_consecutive_failures` in a row (each dead request costs hilltop-py over a minute of retries).
- **The 100-year limit.** GDC serves only the last 100 years and silently clips a window that
  straddles the limit, so `reachable_start()` is computed, never read from an error.

**Subhourly products.** A subhourly dataset has one interval for all its stations (it is hashed
into the dataset id), and each station joins from a start a human decides. `intervals` gives the
evidence, measured by the resampler itself: `monthly_fit` counts, per month, the intervals the
station's record could fill and those `resample` actually stores, with the series fed exactly as
the build feeds it (`slot=`: marked at the station's interval, with the same guards), and
`propose_start` turns that into a proposed start (the trailing run of months with
`stored_frac >= threshold`, default 0.9; one month down to `floor`, default 0.5, is tolerated).
For a sum, left-out slots count against neither the expected nor the stored intervals, so only
readings that do not fit the interval lower the share. Nothing is decided at run time: the
confirmed start (and the station's `slot`) go in the ingest repo's config, and
`subhourly_series(..., start=, slot=, window_start=)` cuts each station's series there and marks
it. `fit_report` measures one fetch window the same way: **every subhourly update should call it
and raise an alarm when `straddled` is above zero or `stored_frac` falls**, because a station that
starts logging coarser than its slot is not otherwise noticed (a short coarse run is stored, see
"The slot estimate"). A station is never dropped by the toolkit.

**The record cache.** `cache_record(src, site_id, row, measurement_row, cache_dir)` fetches a
site's whole record in adaptive pieces (a month, doubling while small, halving while large) into
`<cache>/<server>/<measurement>/<SiteID>/` (`server` is `HilltopSource.server`: host, path and hts
file, so two councils serving `data.hts` never share a cache): one `.npz` per piece (UTC stamps,
values, quality codes) and a `manifest.json`, written atomically. It resumes: the leading,
contiguous run of pieces fetched at least 7 days after they ended is final and kept, and
everything after it is fetched again (a final piece is never revisited, so a council's late edits
to an old year need a deliberate refetch); a piece older than the 100-year limit is always kept,
since the server no longer serves it. Piece files are written first, under names no manifest uses,
and the manifest only once a span is complete, so a run that fails part-way keeps the record it had
and can leave no hole; a file a crashed run left unnamed is harmless and never read. Use one
`start` per site and one process at a time: a call with a later `start` or an earlier `end` drops
the recent (non-final) pieces outside its window, which the next full call fetches again, and two
processes on one site can overwrite each other's manifest. `read_record` returns
the whole record; `save_sites` keeps each SiteList result beside it. **The cache is not
disposable**: the 100-year limit moves forward daily, so a cached old year can become the only
copy.

**The site assessment** runs on a filled cache and makes no requests:

```bash
python -m envlib_ingest_base.hilltop_assess --cache ~/data/hilltop-cache --server hilltop.gdc.govt.nz_data.hts \
    --out assessment/ --important important_sites.txt --as-of 2026-12-01
```

For each candidate interval (1, 5, 10, 15, 30 min) it lists the sites left out and why (no
licence, no cached record, inactive, or the logging does not fit), per group of measurements that
share an interval (flow and stage; rain). Rain is measured marked at each station's current
interval, as its build will be. It writes `assessment.md`, `assessment.json` (the input to the
config) and `sites.geojson`.

**The survey** (0.10.0) answers, before a council's plan, which variables its server could give and at what
interval: every measurement, with its sites, licences, activity (a reading within 30 days), units and the
modal logging interval sampled at the most recently reporting sites. One SiteList, one MeasurementList per site
(stored as it goes, so an interrupted survey resumes) and a short sample per continuous measurement:

```bash
python -m envlib_ingest_base.hilltop_survey --base-url http://hilltop.gdc.govt.nz/ --hts data.hts --out survey/
```

It also counts each measurement's sites by `RecordingAuthority1`. On a server whose site list is mostly sites of
no interest (MDC's lists 4,491 sites, most of them water meters), `--measurement` limits the survey to the sites
serving the named measurements (repeatable, one SiteList each); other measurements at those sites are still
reported, counted only there:

```bash
python -m envlib_ingest_base.hilltop_survey --base-url http://hydro.marlborough.govt.nz/ --hts data.hts \
  --out survey/ --measurement Flow --measurement Stage --measurement Rainfall
```

**For the runner**, `hilltop.HilltopAdapter(source, series, usable=, cache_dir=)` implements `runner.Adapter`:
one SiteList per series per run, fetches by the configured measurement name and unit, the daily measurement
check through each site's MeasurementList, and `record` from the raw cache. `usable(site_id, row)` is the
council's site rule (default: `DataLicense` is `CC BY 4.0`); `hilltop_assess.assess(usable=)` takes the same
rule. `hilltop.server_key(base_url, hts)` is the cache key.

**Known limits:** a server reply with an HTTP 5xx status and an empty `<Hilltop>` body would be
cached as an empty, final piece, because hilltop-py does not check the status (no server has been
seen doing this). Hilltop marks some gaps with `<Gap/>`, and hilltop-py drops the marker. A `'mean'`
product then interpolates across a marked gap shorter than the gap rule's threshold, and a `'sum'`
can credit coverage across one.

---

## The runner (`runner`)

One council's (or source's) station datasets, kept up to date on the commons by one loop. The source repo
supplies only a config module and an adapter; the runner owns the windows, the guards and the publishing, so
a fix lands once for every source. It is ECan's `raw/ingest.py` engine generalised (ECan still runs its own
copy; moving it is a separate step).

```python
# the council repo's ingest.py
from envlib_ingest_base import hilltop, runner
import config

def make_adapter():
    src = hilltop.HilltopSource(config.BASE_URL, config.HTS, utc_offset=config.UTC_OFFSET)
    return hilltop.HilltopAdapter(src, config.SERIES, usable=config.usable, cache_dir=config.CACHE_DIR)

sys.exit(runner.main(config, make_adapter))   # python ingest.py [update|create|backfill|check]
```

- **Commands.** `update` is the cron. `create [--dataset NAME]` is the first publish, from the last
  `DEEP_DAYS`; without `--dataset` it creates every missing dataset from one fetch. `backfill --dataset NAME
  --stations A,B` (supervised) merges history from the adapter's record store into the live dataset.
  `check` is a dry run. `--local DIR` publishes to local cfdb files instead of the commons, and reports
  nothing to Sentry.
- **One fetch per series per run.** Each series' raw readings feed every dataset built from it (an hourly
  and a 10-min mean of the same flow). Every value is computed by the toolkit from raw readings; a server's
  own aggregates are never used (Hilltop's fill unmarked holes with zeros or straight lines).
- **Windows.** An update publishes the last `UPDATE_HOURS`; at `DEEP_UTC_HOUR` it publishes the last
  `DEEP_DAYS` and runs the adapter's measurement check. Each raw request starts `LEAD_HOURS` early and the
  outputs before the published range are discarded, so a partial first interval never replaces a complete one.
  On regular logging, a sequence of updates stores exactly what one build over the period stores
  (`tests/test_runner.py`). **A documented difference:** the newest end of a window has no later readings, so
  at a station that logs irregularly an update can store an interval that a single build would refuse, and
  later runs cannot remove it. The value is plausible. **A documented limit:** a reading the source deletes
  is not removed, because the merge never writes a gap over a stored value.
- **Values and quality codes.** `statistic` and `frequency_interval` come from each dataset's metadata. A sum
  is marked at the station's slot (`config.SLOTS`) through `intervals.subhourly_series`, for the hourly and
  subhourly products alike. With `quality_code`, each value carries the worst NEMS code of the readings it
  actually uses (`quality.interval_worst_code`, which follows the resampler's own rule per statistic: for a
  mean, both endpoints of every segment overlapping the interval that is not a hole). Updates treat an
  unranked code as missing and log it; a backfill raises on one.
- **The alarm.** Every station of a subhourly dataset is checked on every update: for a sum or a point,
  `intervals.fit_report` (a straddled interval, or a stored share below 0.9); for a mean, logging coarser than
  the dataset's interval. It is a log line and one Sentry warning per station, fingerprinted so repeats group.
- **The daily measurement check** refuses a site whose measurement row no longer matches config, for that run
  only, and reports it as a Sentry warning; the next run fetches it again. A check that fails (a timeout)
  is skipped, never the run. A station-table ref missing from the site list is logged as a warning.
- **Guards** (as ECan's): the zero-data guard, the horizon guard, healing a hole up to the deep window (deeper
  raises for a supervised backfill), the lock lease on update sessions, the local prune, one Sentry event per
  failed dataset, and a run of failed fetches ending the run. A missing remote raises: the cron never creates.
- **Backfill** uses `merge_dataset(allow_prepend=True, fill_only=True)`: history extends the axis backwards
  without rewriting a data chunk, and a slot is written only where nothing is stored, so live values are never
  replaced (`kept_existing_differs` counts the source's edits since). A subhourly station needs a confirmed
  `start` in its table, and no reading before it is used (updates honour it too). Dated batches
  (`--start`/`--end`) read a head start and a lag and store whole intervals only, so batches meet without a
  seam. A failed merge deletes the working cache, so a half-written backfill is never published later. The same command repairs a hole older than the deep window and gives a late-joining
  station its history.
- **A source that serves only its last hours** (0.11.0; FENZ serves 24). `config.SOURCE_REACH_HOURS` caps
  every window (update, the daily run, heal and `create`): the raw start is at most `reach − 1` hours before
  the hour, and the publish start moves with it, `LEAD_HOURS` later. Clamping the raw start alone would let the
  daily run store a partial first interval over a complete one. A hole older than the reach raises once as
  "unrecoverable from this source".
- **No interval ends after the station's last reading** (0.11.0, every source). A station that is late at fetch
  time no longer stores its still-filling newest interval (five of six readings pass the coverage rule). A point
  is never partial, so the newest point is kept. **A documented difference:** the last, partial interval before
  an outage longer than the window is never stored by updates (no run sees a reading after it), whereas a single
  build over the period stores it when its coverage passes.
- **The operator guard** (0.11.0). With `config.ACCEPTED_SUFFIXES` (a tuple), every ref a run writes
  (`create`, `update`, the heal pass and both backfills) must end in `_<suffix>` for one of them, or be listed in
  `config.ACCEPTED_REFS`. Any other ref is dropped before the write with a Sentry alarm, and the rest merge. A
  catalogue's licence policy judges a dataset's licence, never its stations, so a misfiled station needs this
  check. `merge_dataset` also refuses a ref that differs from the stored `station_ref` at the same location; the
  runner passes `on_clash='skip'`, so only that ref is refused (with an alarm) and the others merge.
- **Failures** (0.11.0). A dataset stops the run after `STOP_AFTER_FAILURES` (default 3, settable in config)
  distinct sites fail in a row within it; a dead site serving several series counts once. After a stop, only the
  datasets not yet run are reported failed with it. An adapter raises `runner.SeriesRefused` to skip one series at
  one site (a changed unit, say); it never counts, and each refused series raises one alarm per run naming its
  sites. `runner.SourceAccessDenied` (an HTTP 401, on the site list or any fetch) stops the run at once with its
  own alarm.
- **As-given history** (0.11.0). `backfill --as-given` (`runner.backfill_values`) merges values a record store
  already holds at the dataset's interval (a predecessor system's hourly product), from the adapter's
  `record_values(name, ref, start, end) -> (times, values, frequency)`. A frequency other than the dataset's
  refuses the batch; a station with stamps off the grid, duplicate stamps, a failed read, or no place in the
  dataset's station table is skipped and named. The merge fills only what is missing. An adapter's optional
  `retired_stations(key)` adds history-only stations to both backfills (a ref both retired and live is refused).
- **Every backfill names its `--end`** (0.11.1). Pass the first stamp the dataset held at create to backfill
  history only, or a later instant to repair a hole on purpose. 0.11.0 defaulted to the dataset's first stored
  stamp, which moved back with the first backfill, so later batches stored nothing and reported success. A station
  whose record cannot be read is skipped and named; the others merge.
- **envlib >= 0.2.0** is required (0.11.0) and asserted at start-up: older envlib never checks a catalogue's
  licence policy. `CommonsPublisher` works with a private member bucket: its member toml has no `db_url` and
  says `private = true` (a missing `db_url` without it is refused, so a public member cannot register entries no
  reader can open).
- **Another catalogue** (0.11.2). `config.CATALOGUE = {'env', 'toml', 'section', 'db_key'}` points a repo at a
  catalogue other than the commons (the restricted catalogue for non-open licences, say): the credentials come
  from the toml the environment variable `env` names (default `toml`), section `section`, and are refused unless
  their `db_key` is the pinned `db_key` (`runner.CataloguePinError`), before any fetch. Without it, the commons
  (`ENVLIB_COMMONS_TOML`, `[commons]`) as before. Every entry point builds its publisher with
  `runner.publisher(config, local=None)`, and `CommonsPublisher` checks the pin itself, so a repo script never
  reads a toml for the catalogue on its own.
- **Refusals before a write** (0.11.2): an update or a backfill into a dataset whose stamped `dataset_version_id`
  is not config's (two configs sharing a file or a working cache); and a publish when the catalogue already lists
  the dataset id at another bucket or `db_key` (envlib would re-point the entry silently, so a second writer with
  the same identity flips it between two datasets). A trailing slash on the member's `db_url` is ignored. A
  `--local DIR` that does not exist is created, and an empty `--local` is refused (it used to publish for real).
  **A known limit:** the stored-id check validates config against envlib's vocabularies, so an envlib release that
  drops a term a live config uses makes every update of that repo refuse until config is edited.
- **A repo's own guards** (0.11.2): `runner.main(config, make_adapter, preflight=fn)` calls `fn(args)` once Sentry is
  up and before any request, and reports its refusal to Sentry, so a refused scheduled run is never silent.
- **The config contract and the adapter interface** are in the `runner` module docstring and `runner.Adapter`.

## FENZ fire-weather stations (`fenz`)

The runner's adapter for FENZ's station API (0.11.0; install the `[fenz]` extra), and a reader of the
predecessor system's (tethys's) FENZ history. The module docstring has the details.

- **`FenzSource`** fetches the site list once and each site's last 24 hours (144 slots ending at the newest
  10-min slot) once per run: one request per site for every variable, a failure cached too, sequentially with a
  pause. A 401 raises `SourceAccessDenied`. Stamps are snapped to the 10-min grid within 60 s (the API serves
  late stamps), the same rule as the tethys reader.
- **`FenzAdapter(source, series, suffixes=, co_located=, retired=, extra_ids=, tethys=, datasets=,
  earlier_names=)`** serves one set of operators, chosen by id suffix (`OPERATORS`; unknown suffixes are denied,
  and `source_code` is not used). Co-located aliases map to the ref kept; an unconfigured collision is left out of
  the run and alarmed by `check`, which also alarms when an alias's values diverge from its kept ref, and when a
  kept ref leaves the list while its alias is served. A served unit that differs from config raises
  `SeriesRefused`. The identity tables are validated before any history is read: a ref both retired and live, or
  an extra id that is another station's own or listed twice, refuses.
- **`Tethys(cache_dir)`** reads the public tethys bucket over plain HTTP (no tethysts), caching objects on disk.
  Stamps are snapped to the 10-min grid within 60 s and conflicting duplicates dropped. A chunk must be written by
  the station itself (its ref, its pre-suffix name, a co-located alias, or a reviewed `earlier_names` entry), or
  the read refuses; so does a station whose decoded length differs from the station list (a manifest that omits a
  station is completed from a sibling dataset's chunk keys). `record` returns a station's tethys 10-min readings
  from the seam (its first whole hour, or the series' `from` cutoff when later); `record_values` returns tethys's
  hourly values from 2021-01-27 to the seam, with rain kept only for hours where the station reported: one of the
  series named by `mask_by` holds an hourly value for the hour and for both its neighbours (tethys stored 0.0 mm
  for outage hours, and its means bridge a 1-2 h gap). `mask_by` is one key, or (0.11.2) a list: with temperature,
  RH and wind, a dead temperature probe alone no longer counts as an outage (one station lost a third of its rain
  to a temperature-only mask).
  - **A missing 10-min record** (0.11.1): when an object of a station's 10-min record does not exist (HTTP 404),
    its hourly as-given values run to the end, and its 10-min backfill is refused by name. Any other error or
    refusal skips the station by name.
  - **Retries** (0.11.1): a 5xx, a 429 or a connection failure is retried with backoff (`retries`, `backoff`).
- **Units** (0.11.1): each series converts served values as `value x factor + offset`, and tethys's values with
  `tethys_factor` and `tethys_offset` (°C to K is factor 1, offset 273.15).
- **Dead sensors** (0.11.1): a dead sensor serves one value at exactly 00:00 UTC (13:00 NZDT, the fire-weather
  noon) and nothing else. For air temperature, RH and wind speed (`NOON_RULE_TYPES`), a reading at 00:00 UTC with
  no other reading within 60 min is dropped, live and from tethys's 10-min readings. Dead rain gauges, wind vanes
  and soil probes serve no such value, so those series are not judged. Other lone readings are kept: a general
  rule removed real readings at gappy loggers.
- **`FenzArchiveAdapter(archive_dir, series, ids=, stations=, retired=, files=)`** (0.11.3) reads FENZ's own archive
  (a 2021 dump: one CliDB product per station and variable, one JSON file each) as a history source for
  `runner.backfill`.
  - **No identity logic:** `ids` maps each ref to its CliDB id, `stations` and `retired` are returned as given, and
    `files` names each series' folder and measurement literally (the archive's names are irregular). An id for an
    unlisted ref, one id for two refs, a ref both live and retired, or a missing folder refuses at construction.
  - **The rules, in order:** keep only the ordinary flag (`dataFlags` 68, null `QAFlags`), convert (with
    `archive_factor`/`archive_offset` where the archive's unit differs: wind speed is m/s there), snap, drop
    conflicting duplicates, then the lone-00:00 rule on the whole record. The flag filter comes before deduplication,
    so a logger reading that shares 00:00 with a daily noon observation (`73`/`5`) survives.
  - **Missing data:** a missing file or an empty product is an empty record; a stamp not in UTC, or more than one
    product in a file, refuses. `counts` totals what each rule dropped.
  - **Rain slots:** pass no slot (no `SLOTS` entry) for the archive's hourly rain. A 10-min slot loses whole hours
    next to an era change and in 30-min eras (plan review fenz-archive-plan-1); with no slot each reading is judged by
    its own spacing, and no value differs either way.

---

## Develop

```bash
uv sync
uv run pytest                       # golden resample fixtures + numpy guardrails + ts_ortho idempotency
uv run ruff check . && uv run black --check .
```

Tests live in `envlib_ingest_base/tests/` and are excluded from the built wheel. pandas appears
only in the dev group — fixtures pin the promise that pandas objects keep working as inputs.

## Docker base image

```bash
# run AFTER this version is on PyPI (export so compose sees it)
export TOOLKIT_VERSION=$(sed -n "s/^__version__ = '\(.*\)'/\1/p" envlib_ingest_base/__init__.py)
docker compose build
docker compose push
```

The image installs the **released package from PyPI** (`TOOLKIT_VERSION` build arg) — the
package's own pyproject is the single source of truth for dependencies, so there are no
separately-maintained requirements files to drift out of sync (the cfdb floor in `pyproject.toml`
rides in via `requires_dist`). From 0.10.0 the image installs the `[hilltop]` extra, so it carries
hilltop-py and pandas for the Hilltop councils, although the toolkit's core stays pandas-free. Downstream
repos build `FROM` this image and install any other runtime deps they need.

## Scheduling on the swarm (swarm-cronjob)

The ingest repos run as Docker Swarm services with `replicas: 0`, started by the
[swarm-cronjob](https://github.com/crazy-max/swarm-cronjob) controller from each service's
`swarm.cronjob.schedule` label. Two facts about the production swarm (checked 2026-12-03):

- **Schedules are read in the controller's timezone, not UTC.** The controller runs with
  `TZ=Etc/GMT-12`, a fixed UTC+12 with no daylight saving, and its log is stamped `+12`. An hourly
  schedule is unaffected. So is one whose hours repeat every 12 h or less (`0,6,12,18`, `*/3`), because
  a 12 h shift maps the set onto itself: FENZ's `25 0,6,12,18` runs at 00:25, 06:25, 12:25 and 18:25 UTC.
  A daily schedule, or any hour set that a 12 h shift changes, fires 12 h away from the UTC hour written
  in it. The runner picks its daily deep run from its own UTC clock (`DEEP_UTC_HOUR`), so a run that
  never lands on that hour never runs the deep window. Moving the controller to a daylight-saving zone
  (`Pacific/Auckland`) would shift every run by an hour for half the year.
- **"Last run" in Swarmpit or `docker service ps` can be wrong after a redeploy.** Updating a service
  (`docker stack deploy` with a new image) drops the newest finished task from its task list, so the
  service looks hours staler than it is. Check instead:
  - the controller's log: `docker service logs --since 12h swarm-cronjob_swarm-cronjob | grep <service>`
    (one "Start job" line per run, stamped `+12`);
  - the catalogue entries' `modified_at`, which every successful publish advances.


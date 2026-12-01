"""merge_dataset(allow_prepend=, fill_only=): the supervised backfill's merge.

A backfill adds history in front of a live dataset and fills holes, without replacing anything an
update stored, and without rewriting the dataset's existing chunks (a grouped remote then uploads only
the history). Each property has a test that fails when it is broken.
"""

import booklet
import numpy as np
import pytest
from cfdb import open_dataset

from envlib_ingest_base.tests.test_tsortho import BASE, ENC, HOUR, make_meta, stations_dict
from envlib_ingest_base.tsortho import build_local, merge_dataset

QC = {'quality_code': {'units': '1', 'precision': 0, 'min_value': 0, 'max_value': 1000}}
STNS = stations_dict({'A': (172.5, -43.5, 'Alpha'), 'B': (171.9, -43.1, 'Bravo')})
N = 72  # three days of hours; chunk (1, 12)


def _values(n, k):
    return np.round(np.sin(np.arange(n) / 5.0) * 10 + 20 + k, 3)


def _full(n=N):
    t = BASE + HOUR * np.arange(n)
    return {'A': (t, _values(n, 0)), 'B': (t, _values(n, 1))}


def _slice(series, a, b):
    return {r: (t[a:b], v[a:b]) for r, (t, v) in series.items()}


def _build(path, series, *, ancillary=None):
    build_local(path, make_meta(), STNS, series, chunk_shape=(1, 12), ancillary=ancillary, **ENC)
    return path


def _read(path, var='streamflow'):
    with open_dataset(str(path)) as ds:
        return np.asarray(ds['time'].data), np.asarray(ds[var].data, dtype='float64')


def _chunk_state(path):
    """Every stored key's bytes and booklet timestamp: what a push's changelog compares."""
    with booklet.open(str(path)) as b:
        return {k: (b[k], b.get_timestamp(k)) for k in b.keys()}


# --- the default is unchanged: an update never grows history ------------------------------------------


def test_default_drops_values_before_the_axis_and_raises_on_a_window_wholly_before_it(tmp_path):
    full = _full()
    p = _build(tmp_path / 'd.cfdb', _slice(full, 36, N))
    with open_dataset(str(p), flag='w') as ds:
        r = merge_dataset(ds, STNS, _slice(full, 30, 40), variable='streamflow')
    assert r['dropped_before_axis'] == 12 and r['prepended_steps'] == 0
    t, _v = _read(p)
    assert t[0] == np.datetime64(BASE + 36 * HOUR, 'h')
    with open_dataset(str(p), flag='w') as ds, pytest.raises(ValueError, match='refusing to prepend history'):
        merge_dataset(ds, STNS, _slice(full, 0, 10), variable='streamflow')


# --- allow_prepend -----------------------------------------------------------------------------------------


def test_prepend_reproduces_a_single_build(tmp_path):
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 36, N))
    with open_dataset(str(live), flag='w') as ds:
        r = merge_dataset(ds, STNS, _slice(full, 0, 40), variable='streamflow', allow_prepend=True)
    assert r['prepended_steps'] == 36 and r['dropped_before_axis'] == 0
    single = _build(tmp_path / 'single.cfdb', full)
    t1, v1 = _read(live)
    t2, v2 = _read(single)
    assert np.array_equal(t1, t2)
    assert np.array_equal(v1, v2, equal_nan=True)


def test_prepend_leaves_every_existing_chunk_untouched(tmp_path):
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 36, N))
    before = _chunk_state(live)
    with open_dataset(str(live), flag='w') as ds:
        merge_dataset(ds, STNS, _slice(full, 0, 36), variable='streamflow', allow_prepend=True)
    after = _chunk_state(live)
    data = [k for k in before if k.startswith('streamflow!')]
    assert data
    assert [k for k in data if after.get(k) != before[k]] == []  # bytes AND timestamp: never re-pushed
    # cfdb rewrites the time coordinate's chunk with identical bytes, as every append-update does
    # (a coordinate chunk of a few hundred bytes)
    coord = [k for k in before if k.startswith('time!')]
    assert coord and all(after[k][0] == before[k][0] for k in coord)
    new = sorted(k for k in after if k not in before)
    assert new and all(k.split('!')[1].split('.')[-1].startswith('-') for k in new)  # history at negative positions


def test_prepend_onto_a_dataset_whose_axis_does_not_start_on_a_chunk_boundary(tmp_path):
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 41, N))  # 41 is not a multiple of the chunk (12)
    with open_dataset(str(live), flag='w') as ds:
        merge_dataset(ds, STNS, _slice(full, 5, 41), variable='streamflow', allow_prepend=True)
    single = _build(tmp_path / 'single.cfdb', _slice(full, 5, N))
    assert np.array_equal(_read(live)[1], _read(single)[1], equal_nan=True)


# --- fill_only -----------------------------------------------------------------------------------------------


def test_fill_only_fills_holes_and_never_replaces_a_stored_value(tmp_path):
    full = _full()
    live_series = _slice(full, 36, N)
    t, v = live_series['A']
    v = v.copy()
    v[5:9] = np.nan  # a hole in the live record
    live_series['A'] = (t, v)
    live = _build(tmp_path / 'live.cfdb', live_series)
    revised = {r: (tt, vv + 1.0) for r, (tt, vv) in full.items()}  # the source has since edited every value
    with open_dataset(str(live), flag='w') as ds:
        r = merge_dataset(ds, STNS, revised, variable='streamflow', allow_prepend=True, fill_only=True)
    _t, stored = _read(live)
    a = stored[0]
    assert np.allclose(a[36:41], full['A'][1][36:41], atol=5e-4)  # live values kept
    assert np.allclose(a[41:45], full['A'][1][41:45] + 1.0)  # the hole filled from the backfill
    assert np.allclose(a[:36], full['A'][1][:36] + 1.0)  # history added
    n_live = 2 * 36 - 4
    assert r['kept_existing'] == n_live
    assert r['kept_existing_differs'] == n_live


def test_fill_only_counts_no_difference_where_the_backfill_agrees(tmp_path):
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 36, N))
    with open_dataset(str(live), flag='w') as ds:
        r = merge_dataset(ds, STNS, full, variable='streamflow', allow_prepend=True, fill_only=True)
    assert r['kept_existing'] == 72 and r['kept_existing_differs'] == 0


def test_without_fill_only_the_backfill_would_replace_stored_values(tmp_path):
    # the control for the fill_only test: the default merge replaces them
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 36, N))
    revised = {r: (tt, vv + 1.0) for r, (tt, vv) in full.items()}
    with open_dataset(str(live), flag='w') as ds:
        merge_dataset(ds, STNS, revised, variable='streamflow', allow_prepend=True)
    assert np.allclose(_read(live)[1][0, 36:], full['A'][1][36:] + 1.0)


def test_fill_only_keeps_a_slot_that_holds_only_an_ancillary_code(tmp_path):
    t = BASE + HOUR * np.arange(36, N)
    v = _values(N - 36, 0)
    v[3] = np.nan  # the value is missing, but its code explains why
    qc = np.full(t.size, 500.0)
    qc[3] = 100.0
    live = _build(tmp_path / 'live.cfdb', {'A': (t, v, {'quality_code': qc})}, ancillary=QC)
    tf = BASE + HOUR * np.arange(N)
    # incoming: history, then the live values unchanged, and a value where live holds only a code
    vin = np.concatenate([_values(36, 0), np.where(np.isnan(v), 9.0, v)])
    with open_dataset(str(live), flag='w') as ds:
        r = merge_dataset(ds, {'A': STNS['A']}, {'A': (tf, vin, {'quality_code': np.full(N, 600.0)})},
                          variable='streamflow', allow_prepend=True, fill_only=True)  # fmt: skip
    # 36 live slots declined, the coded absence among them; no VALUE differs (the absence has none to compare)
    assert r['kept_existing'] == 36 and r['kept_existing_differs'] == 0
    _tt, stored = _read(live)
    _tt, codes = _read(live, 'quality_code')
    assert np.isnan(stored[0, 39]) and codes[0, 39] == 100.0  # the coded absence survives
    assert codes[0, 0] == 600.0  # history came with its code


def test_a_backfill_overlapping_the_live_record_rewrites_no_live_chunk(tmp_path):
    # the record overlaps the live period with the same values: fill_only declines them, and the live
    # chunks keep their bytes and timestamps (a rewrite with identical bytes would still be re-pushed)
    full = _full()
    live = _build(tmp_path / 'live.cfdb', _slice(full, 36, N))
    before = _chunk_state(live)
    with open_dataset(str(live), flag='w') as ds:
        r = merge_dataset(ds, STNS, full, variable='streamflow', allow_prepend=True, fill_only=True)
    assert r['kept_existing'] == 72
    after = _chunk_state(live)
    assert [k for k in before if k.startswith('streamflow!') and after[k] != before[k]] == []


def test_an_update_writing_one_new_value_rewrites_only_its_chunk(tmp_path):
    full = _full()
    p = _build(tmp_path / 'p.cfdb', full)
    before = _chunk_state(p)
    t, v = full['A']
    with open_dataset(str(p), flag='w') as ds:  # a window over three chunks, revising one value in the last
        merge_dataset(ds, STNS, {'A': (t[40:70], np.where(np.arange(30) == 25, v[40:70] + 1, np.nan))},
                      variable='streamflow')  # fmt: skip
    after = _chunk_state(p)
    changed = sorted(k for k in before if k.startswith('streamflow!') and after[k] != before[k])
    assert changed == ['streamflow!0.60']  # step 65 lies in the chunk starting at 60

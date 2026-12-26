"""The optional station text fields (station_alt_name, station_lawa_id), and the notes that are never one of them.

Same rule as station_altitude in both builders: a variable exists only when a source supplies a
value at build, a merge writes new stations' values, and a merge that brings a field the dataset
has no variable for warns. The text is stored exactly, macrons included.
"""

import logging

import numpy as np
import pytest
from cfdb import dtypes, open_dataset

from envlib_ingest_base import build_forecast_local, compare_datasets, merge_run, rechunk_copy
from envlib_ingest_base.stations import (
    STATION_ALT_NAME_VAR,
    STATION_LAWA_ID_VAR,
    _station_texts,
)
from envlib_ingest_base.tests import test_tsforecast as tf
from envlib_ingest_base.tests.test_tsortho import BASE, ENC, HOUR, make_meta
from envlib_ingest_base.tsortho import build_local, merge_dataset

TEXT_VARS = (STATION_ALT_NAME_VAR, STATION_LAWA_ID_VAR)
NOTES_VAR = 'station_comment'  # written by 0.9.0 to 0.18.0


def stations(*, with_texts=True):
    a = {'lon': 177.9, 'lat': -38.4, 'name': 'Waipaoa River at Kanakanaia'}
    b = {'lon': 178.1, 'lat': -38.2, 'name': 'Hikuwai River at Willowflat'}
    if with_texts:
        a |= {'alt_name': 'Waipaoa R – Ōtāne', 'lawa_id': 'GDC-00003'}
        b |= {'alt_name': '  ', 'lawa_id': float('nan')}  # with None below, all three missing forms
    return {'2889': a, '296': b}


def series(refs, start=BASE, n=4):
    t = start + HOUR * np.arange(n)
    return {r: (t, np.arange(n, dtype='float64') + 1) for r in refs}


def texts(path):
    with open_dataset(str(path)) as ds:
        return {v: (list(ds[v].data) if v in ds else None) for v in TEXT_VARS}, dict(
            ds[STATION_ALT_NAME_VAR].attrs if STATION_ALT_NAME_VAR in ds else {}
        )


def test_build_writes_texts_exactly_with_missing_as_none(tmp_path):
    p = tmp_path / 'a.cfdb'
    st = stations() | {'3001': {'lon': 178.3, 'lat': -38.0, 'name': 'Third', 'alt_name': None}}
    build_local(p, make_meta(), st, series(['2889', '296', '3001']), **ENC)
    got, attrs = texts(p)
    assert got[STATION_ALT_NAME_VAR] == ['Waipaoa R – Ōtāne', None, None]
    assert got[STATION_LAWA_ID_VAR] == ['GDC-00003', None, None]
    assert attrs['long_name'] == 'alternative station name'


def test_build_without_texts_creates_no_vars(tmp_path):
    p = tmp_path / 'a.cfdb'
    build_local(p, make_meta(), stations(with_texts=False), series(['2889', '296']), **ENC)
    got, _attrs = texts(p)
    assert got == dict.fromkeys(TEXT_VARS)


def test_non_text_value_raises_naming_the_station():
    with pytest.raises(ValueError, match="station '2889': lawa_id must be text, got int"):
        _station_texts({'2889': {'lawa_id': 100356}})


def test_merge_writes_new_stations_texts_and_keeps_existing_rows(tmp_path):
    p = tmp_path / 'a.cfdb'
    st = stations()
    build_local(p, make_meta(), {'2889': st['2889']}, series(['2889']), **ENC)
    third = {'lon': 178.3, 'lat': -38.0, 'name': 'Third', 'lawa_id': 'LAWA-1'}
    new = {'2889': st['2889'] | {'alt_name': 'revised text, never written'}, '3001': third}
    with open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, new, series(['2889', '3001'], start=BASE + 4 * HOUR), variable='streamflow')
    got, _attrs = texts(p)
    assert got[STATION_LAWA_ID_VAR] == ['GDC-00003', 'LAWA-1']
    assert got[STATION_ALT_NAME_VAR] == ['Waipaoa R – Ōtāne', None]  # write-once


def test_merge_warns_when_the_dataset_has_no_var(tmp_path, caplog):
    p = tmp_path / 'a.cfdb'
    build_local(p, make_meta(), stations(with_texts=False), series(['2889', '296']), **ENC)
    with caplog.at_level(logging.WARNING), open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, stations(), series(['2889'], start=BASE + 4 * HOUR), variable='streamflow')
    assert 'carry alt_name but the dataset has no station_alt_name var; rebuild to add it' in caplog.text
    got, _attrs = texts(p)
    assert got == dict.fromkeys(TEXT_VARS)  # not created on merge


def test_rechunk_copy_and_compare_carry_the_texts(tmp_path):
    src_p, dst_p = tmp_path / 'src.cfdb', tmp_path / 'dst.cfdb'
    build_local(src_p, make_meta(), stations(), series(['2889', '296']), **ENC)
    with open_dataset(str(src_p)) as src, open_dataset(str(dst_p), flag='n', dataset_type='ts_ortho') as dst:
        rechunk_copy(src, dst, time_chunk=720)
    with open_dataset(str(src_p)) as a, open_dataset(str(dst_p)) as b:
        assert compare_datasets(a, b) == []
        assert list(b[STATION_ALT_NAME_VAR].data) == ['Waipaoa R – Ōtāne', None]
        # and compare_datasets sees a text difference
    with open_dataset(str(dst_p), flag='w') as b:
        b[STATION_ALT_NAME_VAR][1:2] = np.array(['changed'], dtype=object)
    with open_dataset(str(src_p)) as a, open_dataset(str(dst_p)) as b:
        assert compare_datasets(a, b) != []


def test_forecast_builder_follows_the_same_rule(tmp_path, caplog):
    p = tmp_path / 'f.cfdb'
    st = {'315510': tf.PUDDING | {'alt_name': 'Pudding Hill – gauge'}, '316310': tf.SOMERS}
    build_forecast_local(str(p), tf.make_meta(), st, tf.make_run(), **tf.ENC, frt_step_hours=6, lead_units='h')
    with open_dataset(str(p)) as ds:
        assert list(ds[STATION_ALT_NAME_VAR].data) == ['Pudding Hill – gauge', None]
        assert STATION_LAWA_ID_VAR not in ds
    st2 = st | {'314412': tf.TURTONS | {'alt_name': 'Turtons', 'lawa_id': 'LAWA-9'}}
    run = tf.make_run(init=tf.INIT + np.timedelta64(6, 'h'), refs=('315510', '316310', '314412'))
    with caplog.at_level(logging.WARNING), open_dataset(str(p), flag='w') as ds:
        merge_run(ds, st2, run, variable='precipitation')
    with open_dataset(str(p)) as ds:
        assert list(ds[STATION_ALT_NAME_VAR].data) == ['Pudding Hill – gauge', None, 'Turtons']
    assert 'carry lawa_id but the dataset has no station_lawa_id var' in caplog.text


def test_a_bad_text_value_is_refused_before_any_data_is_written(tmp_path):
    # review hilltop-code-1 (Fable): tsortho.build_local checked the text only after a streamed
    # build had consumed the whole series
    st = stations()
    st['296']['alt_name'] = 7
    consumed = []

    def series_iter():
        for ref in st:
            consumed.append(ref)
            t = BASE + HOUR * np.arange(4)
            yield ref, t, np.arange(4, dtype='float64'), {}

    with pytest.raises(ValueError, match='alt_name must be text'):
        build_local(tmp_path / 'a.cfdb', make_meta(), st, series_iter(), time_range=(BASE, BASE + 3 * HOUR), **ENC)
    assert consumed == []
    assert not (tmp_path / 'a.cfdb').exists()


def test_merge_logs_a_changed_text_for_an_existing_station(tmp_path, caplog):
    p = tmp_path / 'a.cfdb'
    build_local(p, make_meta(), stations(), series(['2889', '296']), **ENC)
    revised = stations()
    revised['2889']['alt_name'] = 'Renamed'
    with caplog.at_level(logging.WARNING), open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, revised, series(['2889'], start=BASE + 4 * HOUR), variable='streamflow')
    assert "different alt_name for 1 existing station(s) ['2889']; stored text is not revised" in caplog.text
    got, _attrs = texts(p)
    assert got[STATION_ALT_NAME_VAR][0] == 'Waipaoa R – Ōtāne'
    caplog.clear()
    with caplog.at_level(logging.WARNING), open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, stations(), series(['2889'], start=BASE + 8 * HOUR), variable='streamflow')
    assert 'different' not in caplog.text  # unchanged text: no line


def test_forecast_merge_logs_a_changed_text_naming_the_station(tmp_path, caplog):
    p = tmp_path / 'f.cfdb'
    st = {'315510': tf.PUDDING | {'alt_name': 'Pudding Hill – gauge'}, '316310': tf.SOMERS}
    build_forecast_local(str(p), tf.make_meta(), st, tf.make_run(), **tf.ENC, frt_step_hours=6, lead_units='h')
    revised = st | {'315510': tf.PUDDING | {'alt_name': 'moved'}}
    with caplog.at_level(logging.WARNING), open_dataset(str(p), flag='w') as ds:
        merge_run(ds, revised, tf.make_run(init=tf.INIT + np.timedelta64(6, 'h')), variable='precipitation')
    assert "different alt_name for 1 existing station(s) ['315510']" in caplog.text


# --- free-text notes are never stored (0.19.0) -----------------------------------------------------

NOTE = {'comment': 'Ring the owner first', 'Comment': 'Ring the owner first'}


def _holds_note(path):
    with open_dataset(str(path)) as ds:
        found = [v for v in ds.data_var_names if ds[v].dtype.kind == 'T' and 'Ring the owner first' in list(ds[v].data)]
        return NOTES_VAR in ds or bool(found)


def test_a_note_is_not_stored_by_a_build_or_a_merge(tmp_path):
    p = tmp_path / 'a.cfdb'
    st = {r: d | NOTE for r, d in stations().items()}
    build_local(p, make_meta(), {'2889': st['2889']}, series(['2889']), **ENC)
    assert not _holds_note(p)
    with open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, st, series(['2889', '296'], start=BASE + 4 * HOUR), variable='streamflow')
    assert not _holds_note(p)


def test_a_note_is_not_stored_by_the_forecast_builder(tmp_path):
    p = tmp_path / 'f.cfdb'
    st = {'315510': tf.PUDDING | NOTE, '316310': tf.SOMERS}
    build_forecast_local(str(p), tf.make_meta(), st, tf.make_run(), **tf.ENC, frt_step_hours=6, lead_units='h')
    assert not _holds_note(p)


def test_a_dataset_that_still_has_the_notes_gains_none_at_a_merge(tmp_path):
    # a live dataset not yet cleared: its old notes stay until they are cleared, and a new station adds none
    p = tmp_path / 'a.cfdb'
    st = stations()
    build_local(p, make_meta(), {'2889': st['2889']}, series(['2889']), **ENC)
    with open_dataset(str(p), flag='w') as ds:
        dv = ds.create.data_var.generic(NOTES_VAR, ('point',), dtype=dtypes.dtype('str'))
        dv[:] = np.array(['old'], dtype=object)
    new = {r: d | NOTE for r, d in st.items()}
    with open_dataset(str(p), flag='w') as ds:
        merge_dataset(ds, new, series(['2889', '296'], start=BASE + 4 * HOUR), variable='streamflow')
    with open_dataset(str(p)) as ds:
        assert [x or None for x in ds[NOTES_VAR].data] == ['old', None]

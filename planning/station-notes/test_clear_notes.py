"""clear_notes.py against ebooklet's in-memory S3 store: the stored text goes, everything else stays.

    PYTHONDONTWRITEBYTECODE=1 uv run pytest -q planning/station-notes/test_clear_notes.py

The store is `~/git/ebooklet/ebooklet/tests/fake_s3.py`, over which the real push code runs."""
import importlib.util
import pathlib
import sys

import cfdb
import numpy as np
import pytest
from cfdb import dtypes
from envlib_ingest_base.tests.test_tsortho import BASE, ENC, HOUR, make_meta
from envlib_ingest_base.tsortho import build_local, merge_dataset

HERE = pathlib.Path(__file__).parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


fake_s3 = _load('fake_s3', pathlib.Path('~/git/ebooklet/ebooklet/tests/fake_s3.py').expanduser())
cn = _load('clear_notes', HERE / 'clear_notes.py')

NOTES = ['Ring the owner first, 0' + '21 000 111', None, 'gate code in the book']
ST = {str(i): {'lon': 177.0 + i / 10, 'lat': -39.0, 'name': f'Site {i}', 'alt_name': f'Alt {i}'} for i in range(3)}


def _series(start, n=60):
    t = start + HOUR * np.arange(n)
    return {r: (t, np.arange(n, dtype='float64') + 1) for r in ST}


@pytest.fixture
def world(tmp_path):
    """A pushed dataset with notes; the store, an opener, and the notes' stored bytes."""
    store, p = {}, tmp_path / 'src.cfdb'
    build_local(p, make_meta(), ST, _series(BASE), **ENC)
    with cfdb.open_dataset(str(p), flag='w') as ds:
        dv = ds.create.data_var.generic(cn.VAR, ('point',), dtype=dtypes.dtype('str'))
        dv[:] = np.array(NOTES, dtype=object)
    conn = lambda: fake_s3.FakeS3Connection(store, 'm/es-flow')
    with cfdb.open_edataset(conn(), str(p), flag='w', group_bytes=65536) as ds:
        res = ds.push()
        assert res.updated
        assert not res.failures
    n = [0]

    def opener(flag='w', fresh=True, path=None):
        n[0] += 1
        return cfdb.open_edataset(conn(), path or str(tmp_path / f'c{n[0]}.cfdb'), flag=flag)

    with opener('r') as ds:
        assert cn.notes(ds) == [NOTES[0], NOTES[2]]
        objects = cn.note_objects(ds)
    raw = [store[f'm/es-flow/{k}'][0][a : a + b] for k, spans in objects.items() for a, b in spans]
    assert raw and all(len(r) > 20 for r in raw)
    return store, opener, raw, objects, str(tmp_path / 'work.cfdb')


def _stored(store, raw):
    return any(r in data for data, _m in store.values() for r in raw)


def _publish(opener, work):
    def publish():
        with opener('w', path=work) as ds:
            res = ds.push()
            assert res.updated
            assert not res.failures
    return publish


def test_the_text_and_the_variable_go_and_the_rest_stays(world):
    store, opener, raw, objects, work = world
    with opener('r') as ds:
        before = cn.fingerprint(ds)
    assert _stored(store, raw)  # the control: the check sees the text while it is there
    res = cn.clear(lambda: opener('w', path=work), _publish(opener, work))
    assert res['notes'] == 2
    assert set(res['objects']) == set(objects)
    assert not _stored(store, raw)
    assert not any(f'm/es-flow/{k}' in store for k in objects)
    with opener('r') as ds:
        assert cn.VAR not in ds
        assert cn.fingerprint(ds) == before
        assert np.allclose(ds['streamflow'][0, :].data.ravel(), np.arange(60) + 1)


def test_a_plain_delete_leaves_the_text_in_the_store(world):
    # why there are two pushes: this is the mistake the script exists to avoid, and the check above must see it
    store, opener, raw, _objects, work = world
    with opener('w', path=work) as ds:
        del ds[cn.VAR]
    _publish(opener, work)()
    with opener('r') as ds:
        assert cn.VAR not in ds
    assert _stored(store, raw)


def test_a_rerun_after_the_first_push_finishes_and_a_third_does_nothing(world):
    store, opener, raw, _objects, work = world

    def broken():
        raise RuntimeError('network')

    with pytest.raises(RuntimeError):
        cn.clear(lambda: opener('w', path=work), broken)
    assert not _stored(store, raw)  # the text is gone already
    with opener('r') as ds:
        assert cn.VAR in ds
        assert cn.notes(ds) == []
    work2 = work + '2'  # a rerun starts from a fresh copy
    assert cn.clear(lambda: opener('w', path=work2), _publish(opener, work2))['notes'] == 0
    with opener('r') as ds:
        assert cn.VAR not in ds
    assert cn.clear(lambda: opener('w'), None)['done'] is True


def test_the_next_hourly_merge_works_and_brings_no_note_back(world):
    _store, opener, _raw, _objects, work = world
    cn.clear(lambda: opener('w', path=work), _publish(opener, work))
    w = work + 'm'
    with opener('w', path=w) as ds:
        merge_dataset(ds, {r: d | {'comment': 'Ring'} for r, d in ST.items()}, _series(BASE + 58 * HOUR, 6), variable='streamflow')
    _publish(opener, w)()
    with opener('r') as ds:
        assert cn.VAR not in ds
        assert ds['time'].shape == (64,)


@pytest.mark.parametrize('change', ['value', 'name', 'attr', 'axis'])
def test_the_fingerprint_sees_a_change(world, change):
    _store, opener, _raw, _objects, work = world
    with opener('w', path=work) as ds:
        before = cn.fingerprint(ds)
        if change == 'value':
            ds['streamflow'][1:2, 59:60] = np.array([[7.0]])
        elif change == 'name':
            ds['station_name'][1:2] = np.array(['x'], dtype=object)
        elif change == 'attr':
            ds.attrs['envlib_description'] = 'x'
        else:
            merge_dataset(ds, ST, _series(BASE + 58 * HOUR, 6), variable='streamflow')
        assert cn.fingerprint(ds) != before


def test_the_window_keeps_clear_of_the_hourly_updates():
    assert [m for m in range(60) if cn.in_window(m)] == [*range(25), *range(55, 60)]


def test_an_old_group_object_counts_as_a_leftover_and_a_write_probe_does_not(world):
    _store, _opener, _raw, objects, _work = world
    assert objects
    assert all(cn.GROUP_OBJECT.search(k) and cn.GROUP_OBJECT.search(f'm/es-flow/{k}') for k in objects)
    assert not cn.GROUP_OBJECT.search('m/es-flow/_writable_probe_987a2754b1059')

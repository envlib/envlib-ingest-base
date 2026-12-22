"""The council source protocol (0.15.0; ``hilltop.HilltopSource``'s docstring): what ``HilltopAdapter`` and
``hilltop_council`` use of a source, checked on both implementations against their fakes, so the two cannot drift
apart unseen (review sos-adapter-plan-1, finding H). Each source's full chain (cache, assess, stations, create,
backfill, update) is in its own tests: ``test_sos.py`` and, for Hilltop, ``test_names.py`` and ``test_runner.py``."""

import inspect
import types

import numpy as np
import pytest
import thinsos.core

from envlib_ingest_base import hilltop, hilltop_council
from envlib_ingest_base.tests.test_hilltop import fake  # noqa: F401 - fixture
from envlib_ingest_base.tests.test_names import RAD, SITES, STAGE, _mlist, wcrc  # noqa: F401 - fixture
from envlib_ingest_base.tests.test_sos import URL, FakeSOS

HILLTOP_CONFIG = {'BASE_URL': 'http://hilltop.example/', 'HTS': 'data.hts', 'UTC_OFFSET': '+12:00'}


@pytest.fixture
def sos_fake(monkeypatch):
    f = FakeSOS()
    monkeypatch.setattr(thinsos.core, 'session', lambda **_kw: f)
    return f


@pytest.fixture(params=['hilltop', 'sos'])
def case(request, tmp_path):
    """``(config, measurement name, variable, units, a usable SiteID, a window holding readings)`` per source."""
    if request.param == 'hilltop':
        f = request.getfixturevalue('wcrc')
        t = np.arange(np.datetime64('2026-01-01T12:00', 's'), np.datetime64('2026-01-02T12:00', 's'),
                      np.timedelta64(5, 'm'))  # fmt: skip
        f.series[(SITES['137'], RAD)] = (t, np.full(t.size, 1200.0), None)
        cfg = types.SimpleNamespace(**HILLTOP_CONFIG, SERIES={'stage': dict(STAGE, measurement=RAD)},
                                    usable=lambda _s, _r: True, CACHE_DIR=tmp_path)  # fmt: skip
        window = (np.datetime64('2026-01-01T00:00', 'us'), np.datetime64('2026-01-01T06:00', 'us'))
        return cfg, RAD, 'gage_height', 'mm', '137', window
    request.getfixturevalue('sos_fake')
    cfg = types.SimpleNamespace(SOURCE='sos', BASE_URL=URL, UTC_OFFSET='+00:00', usable=lambda _s, _r: True,
                                SERIES={'flow': {'measurement': 'Discharge.Master', 'variable': 'streamflow',
                                                 'statistic': 'mean', 'units': 'm^3/s'}},
                                CACHE_DIR=tmp_path)  # fmt: skip
    window = (np.datetime64('2026-11-28T00:00', 'us'), np.datetime64('2026-11-28T06:00', 'us'))
    return cfg, 'Discharge.Master', 'streamflow', 'm^3/s', 'EM462', window


def test_every_protocol_member_answers_in_the_shared_shape(case):
    cfg, name, variable, units, sid, (a, b) = case
    traffic = hilltop_council.Traffic()
    src = hilltop_council.source(cfg, hooks={'response': traffic.hook})  # the cache command's call
    for attr in ('server', 'utc_offset', '_offset', 'max_consecutive_failures'):
        assert getattr(src, attr) is not None, attr
    assert src._offset == hilltop._offset(src.utc_offset)
    assert hilltop_council.server_key(cfg) == src.server

    rows, no_coords, problems = src.site_rows(name)
    assert isinstance(rows, dict) and isinstance(no_coords, list) and isinstance(problems, list)
    row = rows[sid]
    assert {'SiteName', 'lat', 'lon'} <= set(row) and set(hilltop.SITE_PARAMETERS) - {'SiteID'} <= set(row)

    ml = src.measurement_list(row['SiteName'])
    m = src.measurement(row['SiteName'], name, variable=variable, statistic='mean', ml=ml)
    assert {'MeasurementName', 'From', 'To', 'Units'} <= set(m) and m['MeasurementName'] == name
    per_response = getattr(src, 'UNITS_PER_RESPONSE', False)
    assert (m['To'] is None) == per_response  # a source whose listing end is unreliable gives none
    assert (m['Units'] is None) == per_response  # a source without units declares it, and the cache adds them

    fetch_row = {'MeasurementName': name, 'factor': hilltop.UNITS[variable][units], 'units': units,
                 'variable': variable}  # HilltopAdapter._row's shape  # fmt: skip
    got = src.fetch(row['SiteName'], fetch_row, a, b)
    assert len(got) == 4
    t, v, q, nc = got
    assert t.dtype == np.dtype('datetime64[us]') and v.dtype == np.float64 and q.size == t.size and isinstance(nc, int)
    assert t.size > 0 and (t >= a).all() and (t <= b).all()
    pieces = list(src._pieces(row['SiteName'], fetch_row, a, b, now=b))
    assert pieces and all(len(p) == 6 for p in pieces)
    assert 'hooks' in inspect.signature(type(src)).parameters or type(src) is hilltop.HilltopSource


def test_the_adapter_built_for_each_source_reads_through_the_protocol(case):
    cfg, _name, _variable, _units, sid, (a, b) = case
    adapter = hilltop_council.make_adapter(cfg)
    key = next(iter(cfg.SERIES))
    st = adapter.stations(key)
    assert sid in st and {'lon', 'lat', 'name'} <= set(st[sid])
    t, v, q = adapter.fetch(key, sid, a, b)
    assert t.size > 0 and v.size == t.size == q.size


def test_the_cache_refuses_a_hilltop_site_served_in_another_unit(wcrc, tmp_path):  # noqa: F811 - the fixture
    # the comparison the SOS change skips for its own source only (review sos-adapter-plan-1, finding L: the suite
    # passed with it removed for every source)
    wcrc.measurement_lists = {SITES[s]: _mlist(s, units='m') for s in SITES}  # config says mm: factor 1 against 0.001
    cfg = types.SimpleNamespace(**HILLTOP_CONFIG, SERIES={'stage': dict(STAGE, measurement=RAD)},
                                usable=lambda _s, _r: True, CACHE_DIR=tmp_path)  # fmt: skip
    assert list(hilltop_council.cache_jobs(cfg, hilltop_council.make_adapter(cfg))) == []
    wcrc.measurement_lists = {SITES[s]: _mlist(s, units='mm') for s in SITES}
    assert len(list(hilltop_council.cache_jobs(cfg, hilltop_council.make_adapter(cfg)))) == 3

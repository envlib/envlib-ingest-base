"""SOS sources (0.15.0), against a fake 52North server.

The listing, the features and the readings are ORC's, as served on 2026-12-20 (``data/sos/make_fixtures.py``). The fake
replaces ThinSOS's urllib3 pool, so ThinSOS's own request and parsing code runs, and it answers as ORC does (checked
2026-12-20, ``planning/boprc-orc/orc_requests.md``): the time filter includes both ends, a window with one reading is
answered in the single-measurement shape (``phenomenonTime`` the reading, ``resultTime`` the answer time), and an empty
window with no observations.
"""

import json
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time
import types
import urllib.parse

import numpy as np
import pytest
import thinsos.core
from cfdb import open_dataset

from envlib_ingest_base import hilltop, hilltop_council, runner, sos
from envlib_ingest_base.resample import resample
from envlib_ingest_base.runner import SeriesRefused

DATA = pathlib.Path(__file__).parent / 'data' / 'sos'
URL = 'http://sos.example/service'
SERVER = 'sos.example_service'
FIELD_TIME = {'name': 'phenomenonTime', 'definition': 'http://www.opengis.net/def/property/OGC/0/PhenomenonTime',
              'type': 'time', 'uom': 'http://www.opengis.net/def/uom/ISO-8601/0/Gregorian'}  # fmt: skip
UOM = {'Discharge': 'm^3/s', 'Rainfall': 'mm'}
EM525, EM462, EM287 = 'Discharge.Master@EM525', 'Discharge.Master@EM462', 'Discharge.Hydrotel.NIWA@EM287'
GT187, EM759 = 'Rainfall.Master@GT187', 'Rainfall.Master@EM759'


def _load(name):
    return json.loads((DATA / name).read_text())


def _t(stamp):
    return np.datetime64(stamp.removesuffix('Z'), 'us')


class Resp:
    def __init__(self, body, status=200):
        self.status = status
        self.data = json.dumps(body).encode()

    def json(self):
        return json.loads(self.data.decode('utf-8'))


class FakeSOS:
    """A 52North server over the fixtures. ``uom[offering]`` overrides the unit served; ``split_uom[offering]`` serves
    the answer as two observation objects, the second in that unit; ``stamp_edit`` rewrites served stamps."""

    def __init__(self):
        self.availability = _load('availability.json')
        self.foi = _load('foi.json')
        self.series = _load('series.json')
        self.uom, self.split_uom = {}, {}
        self.stamp_edit = None
        self.queries = []

    def _feature(self, offering):
        sid = offering.split('@')[1]
        return next(f for f in self.foi['featureOfInterest'] if f['identifier'] == sid)

    def request(self, method, url, headers=None):  # noqa: ARG002 - urllib3's signature
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.queries.append(q)
        if q['request'] == 'GetDataAvailability':
            return Resp(self.availability)
        if q['request'] == 'GetFeatureOfInterest':
            return Resp(self.foi)
        off = q['offering']
        a, b = (_t(x) for x in q['temporalFilter'].split(',', 1)[1].split('/'))
        rows = [[s, v] for s, v in self.series.get(off, []) if a <= _t(s) <= b]  # both ends, as ORC serves
        if self.stamp_edit:
            rows = [[self.stamp_edit(s), v] for s, v in rows]
        if not rows:
            return Resp({'observations': []})
        param = off.split('.')[0]
        uom = self.uom.get(off, UOM[param])
        base = {'type': 'http://www.opengis.net/def/observationType/OGC-OM/2.0/OM_Measurement',
                'procedure': 'Environmental_Monitoring', 'observableProperty': param,
                'featureOfInterest': self._feature(off), 'resultTime': '2026-12-20T21:18:19.511Z'}  # fmt: skip
        if len(rows) == 1:
            return Resp({'observations': [dict(base, phenomenonTime=rows[0][0],
                                                result={'uom': uom, 'value': rows[0][1]})]})  # fmt: skip

        def bulk(part, unit):
            fields = [FIELD_TIME, {'name': param, 'definition': param, 'type': 'quantity', 'uom': unit}]
            return dict(base, phenomenonTime=[part[0][0], part[-1][0]], result={'fields': fields, 'values': part})

        if off in self.split_uom:
            h = len(rows) // 2
            return Resp({'observations': [bulk(rows[:h], uom), bulk(rows[h:], self.split_uom[off])]})
        return Resp({'observations': [bulk(rows, uom)]})

    def served(self, off):
        """The numeric readings served for an offering ('EMPTY' left out)."""
        rows = [(s, v) for s, v in self.series[off] if v != 'EMPTY']
        return np.array([_t(s) for s, _v in rows]), np.array([float(v) for _s, v in rows])


@pytest.fixture
def fake(monkeypatch):
    f = FakeSOS()
    monkeypatch.setattr(thinsos.core, 'session', lambda **_kw: f)
    return f


def _obs(fake):
    return [q for q in fake.queries if q['request'] == 'GetObservation']


FLOW = {'measurement': ['Discharge.Master', 'Discharge.Hydrotel.NIWA'], 'variable': 'streamflow', 'statistic': 'mean',
        'units': 'm^3/s'}  # fmt: skip
RAIN = {'measurement': 'Rainfall.Master', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
        'logging': 'events', 'max_gap': '90min'}  # fmt: skip


def council(tmp_path, **over):
    cfg = types.SimpleNamespace(
        SOURCE='sos', BASE_URL=URL, UTC_OFFSET='+00:00', CACHE_DIR=tmp_path / 'cache',
        SERIES={'flow': dict(FLOW), 'rain': dict(RAIN)}, usable=hilltop.site_rule(),
        DATASETS=hilltop_council.datasets(owner='orc', abbrev='ORC', council='Otago Regional Council', region='Otago',
                                          attribution='Otago Regional Council',
                                          variables=('streamflow', 'precipitation'), quality_codes=False),
        MEASUREMENTS={}, SLOTS={}, HISTORY_START=None,
        UPDATE_HOURS=6, DEEP_DAYS=1, DEEP_UTC_HOUR=12, LEAD_HOURS=2, HORIZON_MARGIN_HOURS=24, LOCK_LEASE=None,
    )  # fmt: skip
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


ROW = {'MeasurementName': 'Discharge.Master', 'factor': 1.0, 'units': 'm^3/s', 'variable': 'streamflow'}
A, B = np.datetime64('2026-11-28T00:00', 'us'), np.datetime64('2026-12-02T00:00', 'us')


# --- sites ------------------------------------------------------------------------------------------------------------


def test_site_rows_read_the_point_latitude_first_and_leave_out_a_zero_point(fake):  # noqa: ARG001
    src = sos.SosSource(URL)
    rows, no_coords, problems = src.site_rows('Rainfall.Master')
    assert sorted(rows) == ['EM759', 'GT187']
    assert (round(rows['GT187']['lat'], 5), round(rows['GT187']['lon'], 5)) == (-45.65863, 169.50882)
    assert rows['GT187']['SiteName'] == 'Minzion Burn at Avenel Station (GT187)'
    assert rows['GT187']['SiteID'] == 'GT187' and rows['GT187']['DataLicense'] is None
    assert no_coords == ['WM0419 (WM0419)'] and problems == []
    assert src.server == SERVER


@pytest.mark.parametrize('lat, lon', [(0, 0), (-95, 170), (-45, 190), (float('nan'), 170), ('x', 170), (None, 170)])
def test_an_unusable_point_is_none(lat, lon):
    assert sos.point(lat, lon) is None
    assert sos.point(-45.5, 170.2) == (-45.5, 170.2)


def test_stations_strip_only_the_identifier_bracket(fake, tmp_path):  # noqa: ARG001
    assert sos.strip_id('Rangitaiki at Kokomoka (Bore 1001247) (GC284749)', 'GC284749') == \
        'Rangitaiki at Kokomoka (Bore 1001247)'  # fmt: skip
    assert sos.strip_id('Kakanui at Clifton Falls Bridge', 'EM131') == 'Kakanui at Clifton Falls Bridge'
    st = hilltop_council.make_adapter(council(tmp_path)).stations('rain')
    assert {r: s['name'] for r, s in st.items()} == {'EM759': 'Dart at The Hillocks',
                                                     'GT187': 'Minzion Burn at Avenel Station'}


def test_a_shared_site_name_is_a_problem(fake):
    twin = dict(fake.foi['featureOfInterest'][0], identifier='ZZ9')  # EM287's name under another identifier
    fake.foi['featureOfInterest'].append(twin)
    entry = dict(fake.availability['dataAvailability'][2], offering='Discharge.Hydrotel.NIWA@ZZ9',
                 featureOfInterest='ZZ9')  # fmt: skip
    fake.availability['dataAvailability'].append(entry)
    rows, _nc, problems = sos.SosSource(URL).site_rows('Discharge.Hydrotel.NIWA')
    assert rows == {} and sorted(p['site_id'] for p in problems) == ['EM287', 'ZZ9']


# --- readings ------------------------------------------------------------------------------------------------------


def test_fetch_drops_empty_and_returns_every_other_reading(fake):
    src = sos.SosSource(URL)
    t, v, q, nc = src.fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    st, sv = fake.served(EM462)
    assert np.array_equal(t, st) and np.array_equal(v, sv)
    assert np.isnan(q).all() and nc == 0
    assert src.empty_dropped == 1


def test_a_one_reading_window_reads_the_reading_time_not_the_answer_time(fake):
    src = sos.SosSource(URL)
    t0 = np.datetime64('2026-11-28T00:00', 'us')
    t, v, _q, _nc = src.fetch('Waipahi at Waipahi (EM525)', ROW, t0, t0)
    assert list(t) == [t0] and v[0] == 2.03  # served at 00:00 as 2.03; resultTime is 2026-12-20T21:18
    assert len(_obs(fake)) == 1


def test_a_window_with_nothing_returns_nothing(fake):  # noqa: ARG001
    t0 = np.datetime64('2026-11-28T00:01', 'us')
    t, *_ = sos.SosSource(URL).fetch('Waipahi at Waipahi (EM525)', ROW, t0, t0 + np.timedelta64(2, 'm'))
    assert t.size == 0


def test_pieces_meet_without_a_repeat(fake, monkeypatch):
    monkeypatch.setattr(sos, 'PIECE_DAYS', 1)
    t, v, _q, _nc = sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    st, sv = fake.served(EM462)
    assert len(_obs(fake)) == 4
    assert np.array_equal(t, st) and np.array_equal(v, sv)  # each stamp once, though every piece serves both ends


def test_the_unit_is_checked_on_every_row(fake):
    src = sos.SosSource(URL)
    fake.uom[EM462] = 'l/s'
    with pytest.raises(SeriesRefused, match="served in 'l/s', config expects 'm\\^3/s'"):
        src.fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    fake.uom.clear()
    fake.split_uom[EM462] = 'l/s'  # the second of two observation objects in another unit
    with pytest.raises(SeriesRefused, match="'l/s'"):
        src.fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)


def test_a_unit_with_the_same_factor_is_accepted(fake):
    fake.uom[EM462] = 'm3/s'
    t, *_ = sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    assert t.size == 1140


def test_a_row_without_its_configured_unit_cannot_fetch(fake):  # noqa: ARG001
    with pytest.raises(ValueError, match='no configured unit'):
        sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', {'MeasurementName': 'Discharge.Master',
                                 'factor': 1.0}, A, B)  # fmt: skip


@pytest.mark.parametrize('edit, match', [
    (lambda s: s.removesuffix('Z'), 'without the UTC suffix Z'),
    (lambda s: s[:-1] + '+12:00', 'without the UTC suffix Z'),
])
def test_a_stamp_without_z_is_a_failed_request(fake, edit, match):
    fake.stamp_edit = edit
    with pytest.raises(hilltop.FetchError, match=match):
        sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)


def test_a_value_neither_number_nor_empty_is_a_failed_request(fake):
    fake.series[EM462][3][1] = 'NaN?'
    with pytest.raises(hilltop.FetchError, match="neither a number nor 'EMPTY'"):
        sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)


def test_the_measurement_row_comes_from_the_listing_without_its_end(fake):
    src = sos.SosSource(URL)
    m = src.measurement('Kauru at Kauru Hill Rd 700m Upstream (EM462)', 'Discharge.Master')
    assert m['To'] is None and m['Units'] is None and m['factor'] is None
    listed = next(e for e in fake.availability['dataAvailability'] if e['offering'] == EM462)['phenomenonTime']
    assert np.datetime64(m['From'].tz_localize(None), 'us') == _t(listed[0])
    with pytest.raises(hilltop.SiteRefused, match='no offering'):
        src.measurement('Kauru at Kauru Hill Rd 700m Upstream (EM462)', 'Rainfall.Master')


def test_window_ends_at_the_request_ahead_without_a_listed_end():
    now = np.datetime64('2026-12-02T00:00', 'us')
    m = {'From': np.datetime64('2020-01-01'), 'To': None}
    assert hilltop_council._window(m, np.timedelta64(0, 'us'), now, 7)[1] == now + hilltop.REQUEST_AHEAD
    m['To'] = np.datetime64('2026-11-30T00:00')  # a listed end is still taken when it is a time (Hilltop's)
    assert hilltop_council._window(m, np.timedelta64(0, 'us'), now, 7)[1] == np.datetime64('2026-11-30T00:00', 'us')


def test_the_check_makes_no_request_and_refuses_nothing(fake, tmp_path):
    config = council(tmp_path)
    config.SERIES['flow'] = dict(FLOW, measurement='Discharge.Master')  # one name: no recorded choice needed
    adapter = hilltop_council.make_adapter(config)
    refs = list(adapter.stations('flow'))
    assert refs == ['EM462', 'EM525']  # (with none, the check would pass vacuously)
    n = len(fake.queries)
    assert adapter.check('flow', refs) == {} and len(fake.queries) == n


def test_requests_are_counted_through_the_hooks(fake, tmp_path):  # noqa: ARG001
    traffic = hilltop_council.Traffic()
    adapter = hilltop_council.make_adapter(council(tmp_path), hooks={'response': traffic.hook})
    adapter.stations('rain')
    assert traffic.requests == 2 and traffic.bytes > 0  # the listing and the features


# --- the cache, the assessment and the runner, end to end -------------------------------------------------------------


def _cache(config, fake):  # noqa: ARG001
    adapter = hilltop_council.make_adapter(config)
    jobs = list(hilltop_council.cache_jobs(config, adapter, save=True))
    for _key, _s, sid, row, m in jobs:
        hilltop.cache_record(adapter.source, sid, row, m, config.CACHE_DIR, start=A, end=B, now='2026-12-02T00:00')
    return jobs


def test_the_cache_checks_every_piece_against_the_configured_unit(fake, tmp_path):
    config = council(tmp_path)
    jobs = _cache(config, fake)
    assert sorted((j[2], j[4]['MeasurementName']) for j in jobs) == [
        ('EM287', 'Discharge.Hydrotel.NIWA'), ('EM462', 'Discharge.Master'), ('EM525', 'Discharge.Master'),
        ('EM759', 'Rainfall.Master'), ('GT187', 'Rainfall.Master')]  # fmt: skip
    assert all(j[4]['units'] in ('m^3/s', 'mm') for j in jobs)
    t, v, _q = hilltop.read_record(config.CACHE_DIR, SERVER, 'Discharge.Master', 'EM462')
    assert np.array_equal(t, fake.served(EM462)[0]) and np.array_equal(v, fake.served(EM462)[1])
    # a series served in another unit is refused while caching, so no backfill can store it
    fake.uom[EM462] = 'l/s'
    config2 = council(tmp_path / 'b')
    adapter = hilltop_council.make_adapter(config2)
    job = next(j for j in hilltop_council.cache_jobs(config2, adapter) if j[2] == 'EM462')
    with pytest.raises(SeriesRefused):
        hilltop.cache_record(adapter.source, 'EM462', job[3], job[4], config2.CACHE_DIR, start=A, end=B,
                             now='2026-12-02T00:00')  # fmt: skip
    assert hilltop.read_record(config2.CACHE_DIR, SERVER, 'Discharge.Master', 'EM462')[0].size == 0


def test_the_cache_ends_at_the_request_ahead_without_an_end(fake, tmp_path):
    # cache_record's default end with no listed end (0.15.0): now + REQUEST_AHEAD, never the listing's snapshot
    config = council(tmp_path)
    adapter = hilltop_council.make_adapter(config)
    job = next(j for j in hilltop_council.cache_jobs(config, adapter) if j[2] == 'EM462')
    man = hilltop.cache_record(adapter.source, 'EM462', job[3], job[4], config.CACHE_DIR, start=A,
                               now='2026-12-01T12:00')  # fmt: skip
    assert man['pieces'][-1]['end'][:16] == '2026-12-01T14:00'
    t, _v, _q = hilltop.read_record(config.CACHE_DIR, SERVER, 'Discharge.Master', 'EM462')
    st = fake.served(EM462)[0]
    assert np.array_equal(t, st[st <= np.datetime64('2026-12-01T14:00', 'us')])


def test_the_estimate_counts_sos_requests(fake, tmp_path, capsys):  # noqa: ARG001
    config = council(tmp_path)
    traffic = hilltop_council.Traffic()
    adapter = hilltop_council.make_adapter(config, hooks={'response': traffic.hook})
    rows = hilltop_council.cache_estimate(config, adapter, traffic, None, 30, np.datetime64('2026-12-02T00:00', 'us'))
    assert {r[6] for r in rows} == {1}  # one request per 31 days
    out = capsys.readouterr().out
    assert 'GetObservation requests' in out and 'MeasurementList' not in out


def _stations_module(config):
    a = hilltop_council.assess(config, as_of='2026-12-02T00:00', candidates=('10min',))
    ns = {}
    exec(hilltop_council.stations_text(config, a), ns)  # noqa: S102 - the generated module
    return a, ns


def _read(pub, cfg):
    with open_dataset(pub.path(cfg)) as ds:
        refs = [str(x) for x in ds['station_ref'].data]
        names = [str(x) for x in ds['station_name'].data]
        t = np.asarray(ds['time'].data).astype('datetime64[us]')
        return refs, names, t, np.asarray(ds[cfg['variable']].data, 'float64'), 'quality_code' in ds


def test_cache_assess_stations_create_backfill_update(fake, tmp_path):
    config = council(tmp_path)
    _cache(config, fake)
    a, ns = _stations_module(config)
    assert a['resolved']['flow']['EM287']['name'] == 'Discharge.Hydrotel.NIWA'
    config.MEASUREMENTS, config.SLOTS, config.HISTORY_START = ns['MEASUREMENTS'], ns['SLOTS'], ns['HISTORY_START']
    assert config.HISTORY_START == '2026-11-28T00:00'
    adapter = hilltop_council.make_adapter(config)
    pub = runner.LocalPublisher(tmp_path / 'local')
    now = np.datetime64('2026-12-02T00:00', 'us')
    assert sorted(runner.create_all(config, adapter, pub, now=now)) == ['precipitation', 'streamflow']
    for name, cfg in config.DATASETS.items():
        first = pub.first_stamp(cfg)
        refs = list(adapter.stations(cfg['series']))
        out = runner.backfill(config, adapter, pub, name, refs, start=config.HISTORY_START, end=first)
        assert out['merged'] == len(refs) and not out['skipped'], (name, out)
    assert runner.update(config, adapter, pub, now=now + np.timedelta64(1, 'h')) == []

    refs, names, t, v, has_q = _read(pub, config.DATASETS['streamflow'])
    assert sorted(refs) == ['EM287', 'EM462', 'EM525'] and not has_q
    assert names[refs.index('EM287')] == 'Clutha at Balclutha'
    st, sv = fake.served(EM462)  # the stored hourly means are the resampler's own over the served readings
    lab, val = resample(st, sv, statistic='mean', freq='1h')
    row = v[refs.index('EM462')]
    stored = {tt: x for tt, x in zip(t, row, strict=True) if np.isfinite(x)}
    expect = {tt: x for tt, x in zip(lab, val, strict=True) if np.isfinite(x) and t[0] <= tt <= t[-1]}
    assert stored.keys() <= expect.keys() and len(stored) >= 90
    assert all(abs(stored[k] - expect[k]) < 1e-4 for k in stored)

    refs, _names, t, v, _q = _read(pub, config.DATASETS['precipitation'])
    assert sorted(refs) == ['EM759', 'GT187']  # WM0419, served at [0, 0], is left out
    gt = dict(zip(t, v[refs.index('GT187')], strict=True))
    # GT187 logs hourly heartbeats; ORC marked 06:00:01 'EMPTY', so 05:00:01 -> 07:00:01 is a 2-h silence: at a max_gap
    # of 90 min both hours stay missing (Mike, 2026-12-21), while the hours around them read their totals
    assert np.isnan(gt[np.datetime64('2026-11-30T05:00', 'us')])
    assert np.isnan(gt[np.datetime64('2026-11-30T06:00', 'us')])
    assert gt[np.datetime64('2026-11-30T03:00', 'us')] == 0.0 and gt[np.datetime64('2026-11-30T08:00', 'us')] == 0.0


def test_a_max_gap_of_two_hours_would_fill_the_marked_hours_with_zero(fake):
    # the control for the ruling above: the same series at 2 h reads ORC's marked gap as dry
    t, v = fake.served(GT187)
    lab, val = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='2h')
    got = dict(zip(lab, val, strict=True))
    assert got[np.datetime64('2026-11-30T05:00', 'us')] == 0.0 and got[np.datetime64('2026-11-30T06:00', 'us')] == 0.0
    lab, val = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='90min')
    assert np.datetime64('2026-11-30T05:00', 'us') not in set(lab[np.isfinite(val)])


def test_a_series_refused_for_its_unit_leaves_the_others_running(fake, tmp_path):
    config = council(tmp_path, DATASETS={k: v for k, v in council(tmp_path).DATASETS.items() if k == 'streamflow'})
    config.SERIES = {'flow': dict(FLOW, measurement='Discharge.Master')}
    adapter = hilltop_council.make_adapter(config)
    pub = runner.LocalPublisher(tmp_path / 'local')
    fake.uom[EM462] = 'l/s'
    runner.create_all(config, adapter, pub, now=np.datetime64('2026-12-02T00:00', 'us'))
    refs, *_ = _read(pub, config.DATASETS['streamflow'])
    assert refs == ['EM525']


def test_a_council_without_the_sos_extra_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(hilltop_council, 'sos', None)
    with pytest.raises(ModuleNotFoundError, match=r'\[sos\] extra'):
        hilltop_council.make_adapter(council(tmp_path))
    with pytest.raises(ValueError, match='not one of'):
        hilltop_council.source_kind(types.SimpleNamespace(SOURCE='sos2'))


# --- review sos-adapter-code-1's remedies -----------------------------------------------------------------------------


def test_an_old_thinsos_leaves_the_hilltop_councils_working(tmp_path):
    # finding A: ThinSOS 0.1.2 has no SOSError, so importing it raised ImportError past a ModuleNotFoundError guard and
    # every Hilltop council failed at import. A stub without SOSError stands in for 0.1.2 (a subprocess: a fresh import)
    stub = tmp_path / 'thinsos'
    stub.mkdir()
    (stub / '__init__.py').write_text('class SOSish:  # ThinSOS 0.1.2 has no SOSError\n    pass\n')
    code = ('import types\nfrom envlib_ingest_base import hilltop_council as h\nprint("sos", h.sos)\n'
            'try:\n    h.source_kind(types.SimpleNamespace(SOURCE="sos"))\nexcept ModuleNotFoundError as e:\n'
            '    print("refused", e)\n')  # fmt: skip
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), os.environ.get('PYTHONPATH', '')]))
    r = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=60,  # noqa: S603
                       check=False)  # fmt: skip
    assert r.returncode == 0, r.stderr[-500:]
    assert 'sos None' in r.stdout and "refused config.SOURCE is 'sos'" in r.stdout and 'SOSError' in r.stdout


def test_a_unit_with_another_factor_is_converted_on_every_path(fake, tmp_path):
    # finding B: every other test used a factor of 1; here config and server both say l/s (0.001)
    config = council(tmp_path)
    config.SERIES = {'flow': dict(FLOW, measurement='Discharge.Master', units='l/s')}
    fake.uom = {EM462: 'l/s', EM525: 'l/s'}
    adapter = hilltop_council.make_adapter(config)
    st, sv = fake.served(EM462)
    t, v, _q = adapter.fetch('flow', 'EM462', A, B)  # the runner's path
    assert np.array_equal(t, st) and np.allclose(v, sv * 0.001)
    job = next(j for j in hilltop_council.cache_jobs(config, adapter) if j[2] == 'EM462')
    assert job[4]['units'] == 'l/s' and job[4]['factor'] == 0.001
    hilltop.cache_record(adapter.source, 'EM462', job[3], job[4], config.CACHE_DIR, start=A, end=B,
                         now='2026-12-02T00:00')  # fmt: skip
    _t, cv, _q = hilltop.read_record(config.CACHE_DIR, SERVER, 'Discharge.Master', 'EM462')
    assert np.allclose(cv, sv * 0.001)
    _t, rv, _q = adapter.record('flow', 'EM462')  # what a backfill stores from
    assert np.allclose(rv, sv * 0.001)


def test_a_name_in_its_own_unit_is_cached_in_that_unit(fake, tmp_path):
    # finding B: a name listed with its own unit ({'name', 'units'}, 0.13.0) caches by that unit's factor
    config = council(tmp_path)
    config.SERIES = {'flow': dict(FLOW, measurement=['Discharge.Master',
                                                     {'name': 'Discharge.Hydrotel.NIWA', 'units': 'l/s'}])}  # fmt: skip
    fake.uom = {EM287: 'l/s'}
    adapter = hilltop_council.make_adapter(config)
    job = next(j for j in hilltop_council.cache_jobs(config, adapter) if j[2] == 'EM287')
    assert job[4]['units'] == 'l/s' and job[4]['factor'] == 0.001
    hilltop.cache_record(adapter.source, 'EM287', job[3], job[4], config.CACHE_DIR, start=A, end=B,
                         now='2026-12-02T00:00')  # fmt: skip
    _t, cv, _q = hilltop.read_record(config.CACHE_DIR, SERVER, 'Discharge.Hydrotel.NIWA', 'EM287')
    assert np.allclose(cv, fake.served(EM287)[1] * 0.001)


def test_a_stamp_served_twice_with_two_values_is_dropped_and_counted(fake):
    # finding B: ThinSOS's dedupe stays off (dedupe=False) and hilltop._dedupe drops both copies of a conflict
    fake.series[EM462].insert(5, [fake.series[EM462][4][0], 9.99])
    t, _v, _q, nc = sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    st, _sv = fake.served(EM462)
    clash = _t(fake.series[EM462][4][0])
    assert nc == 1 and clash not in set(t) and t.size == np.unique(st).size - 1


def test_an_infinite_value_is_dropped(fake):
    fake.series[EM462][7][1] = float('inf')  # served as JSON Infinity, which Python's json reads
    t, v, _q, _nc = sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)
    assert np.isfinite(v).all() and t.size == fake.served(EM462)[0].size - 1


def test_an_answer_of_empty_markers_alone_is_still_checked_for_its_unit(fake):
    fake.uom[EM462] = 'l/s'
    t0 = np.datetime64('2026-12-01T14:42:30', 'us')  # EM462's 'EMPTY', alone in this window
    with pytest.raises(SeriesRefused, match="'l/s'"):
        sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, t0, t0)


def test_a_site_name_shared_by_two_identifiers_is_not_a_request_key(fake):
    twin = dict(fake.foi['featureOfInterest'][1], identifier='ZZ8')  # EM462's name, another identifier
    fake.foi['featureOfInterest'].append(twin)
    with pytest.raises(hilltop.SiteRefused, match='2 feature'):
        sos.SosSource(URL).fetch('Kauru at Kauru Hill Rd 700m Upstream (EM462)', ROW, A, B)


def test_the_timeout_and_retries_reach_thinsos(monkeypatch):
    calls = []
    monkeypatch.setattr(thinsos.core, 'session', lambda **kw: calls.append(kw) or FakeSOS())
    sos.SosSource(URL).client()
    sos.SosSource(URL, timeout=7, retries=0).client()
    assert calls == [{'max_attempts': sos.RETRIES, 'timeout': sos.TIMEOUT}, {'max_attempts': 0, 'timeout': 7}]
    assert (sos.TIMEOUT, sos.RETRIES) == (60, 1)


def test_the_estimate_counts_one_request_per_31_days(fake, tmp_path, capsys):  # noqa: ARG001
    # 95 days: 4 SOS requests, where Hilltop's growing pieces would make 3 (so this tells the two counts apart)
    config = council(tmp_path)
    traffic = hilltop_council.Traffic()
    adapter = hilltop_council.make_adapter(config, hooks={'response': traffic.hook})
    rows = hilltop_council.cache_estimate(config, adapter, traffic, None, 95, np.datetime64('2026-12-02T00:00', 'us'))
    assert {r[6] for r in rows} == {4}
    assert hilltop_council._pieces(300.0, 95.0) == 3


def test_datasets_without_quality_codes_leave_out_the_nems_sentence():
    kw = {'owner': 'orc', 'abbrev': 'ORC', 'council': 'Otago Regional Council', 'region': 'Otago',
          'attribution': 'ORC'}  # fmt: skip
    without = hilltop_council.datasets(**kw, variables=('streamflow',), quality_codes=False)
    with_q = hilltop_council.datasets(**kw, variables=('streamflow',))
    assert 'NEMS' not in without['streamflow']['metadata']['description']
    assert not without['streamflow']['quality_code']
    assert 'NEMS' in with_q['streamflow']['metadata']['description'] and with_q['streamflow']['quality_code']


def test_a_hung_server_is_a_failed_request():
    # finding H: urllib3's MaxRetryError after the retries arrives as hilltop.FetchError (a local socket that never
    # answers; the real pool)
    srv = socket.socket()
    srv.bind(('127.0.0.1', 0))
    srv.listen(8)
    threading.Thread(target=lambda: [srv.accept() for _ in range(8)], daemon=True).start()
    t0 = time.monotonic()
    with pytest.raises(hilltop.FetchError, match='listing failed'):
        sos.SosSource(f'http://127.0.0.1:{srv.getsockname()[1]}/service', timeout=0.2, retries=1).listing()
    assert time.monotonic() - t0 < 3


def test_a_clock_table_is_refused_for_an_sos_council(fake, tmp_path):  # noqa: ARG001
    # finding G: a zone entry would re-read Z stamps as local time
    config = council(tmp_path, SITE_CLOCKS={'EM462': [('2020-01-01T00:00', 'Pacific/Auckland')]})
    with pytest.raises(ValueError, match='SITE_CLOCKS does not apply'):
        hilltop_council.make_adapter(config)


def test_a_feature_without_a_geometry_is_left_out_and_the_rest_runs(fake):
    # finding F: ThinSOS keeps it without a point; the site is "no coordinates", the others go on
    next(f for f in fake.foi['featureOfInterest'] if f['identifier'] == 'GT187').pop('geometry')
    rows, no_coords, _p = sos.SosSource(URL).site_rows('Rainfall.Master')
    assert sorted(rows) == ['EM759'] and 'Minzion Burn at Avenel Station (GT187)' in no_coords


def _pull(config, fake, monkeypatch, elapsed_s):  # noqa: ARG001
    """``cache_pull`` with the clock ``elapsed_s`` after the pull began when each site is requested."""
    calls = iter([0.0])
    monkeypatch.setattr(hilltop_council, 'time', types.SimpleNamespace(
        monotonic=lambda: next(calls, elapsed_s), sleep=lambda _s: None))  # fmt: skip
    adapter = hilltop_council.make_adapter(config, hooks={'response': hilltop_council.Traffic().hook})
    return adapter, hilltop_council.cache_pull(config, adapter, hilltop_council.Traffic(), {'EM462'}, 2,
                                               np.datetime64('2026-12-01T12:00', 'us'), 0)  # fmt: skip


def test_each_site_s_pieces_record_when_they_were_requested(fake, tmp_path, monkeypatch):
    # finding C: the pull began at 12:00 and reached EM462 150 min later; its readings up to 14:00 (the window's end,
    # now + 2 h) were all on the server then, so the record is not "ahead"
    config = council(tmp_path)
    config.SERIES = {'flow': dict(FLOW, measurement='Discharge.Master')}
    adapter, run = _pull(config, fake, monkeypatch, 150 * 60)
    assert [s['site_id'] for s in run['sites']] == ['EM462']
    man = json.loads((pathlib.Path(config.CACHE_DIR) / SERVER / 'discharge.master' / 'EM462' / 'manifest.json')
                     .read_text())  # fmt: skip
    assert {p['fetched_at'][:16] for p in man['pieces']} == {'2026-12-01T14:30'}
    t, _v, _q = adapter.record('flow', 'EM462')
    assert t[-1] == np.datetime64('2026-12-01T14:00', 'us')


def test_a_reading_ahead_of_its_own_request_is_still_refused(fake, tmp_path, monkeypatch):
    # the control: requested 30 min after 12:00, a reading at 14:00 was ahead of real time: the 0.14.0 guard holds
    config = council(tmp_path)
    config.SERIES = {'flow': dict(FLOW, measurement='Discharge.Master')}
    adapter, _run = _pull(config, fake, monkeypatch, 30 * 60)
    with pytest.raises(hilltop.SiteRefused, match='runs ahead of real time'):
        adapter.record('flow', 'EM462')


def test_a_unit_refusal_does_not_stop_the_cache_pull(fake, tmp_path):
    # finding E: three series refused in a row for their unit; the server answered, so the pull goes on to the rain
    config = council(tmp_path)
    fake.uom = {EM462: 'l/s', EM525: 'l/s', EM287: 'l/s'}
    adapter = hilltop_council.make_adapter(config)
    run = hilltop_council.cache_pull(config, adapter, hilltop_council.Traffic(), None, 2,
                                     np.datetime64('2026-12-02T00:00', 'us'), 0)  # fmt: skip
    assert sorted(f['site_id'] for f in run['failed']) == ['EM287', 'EM462', 'EM525']
    assert sorted(s['site_id'] for s in run['sites']) == ['EM759', 'GT187']

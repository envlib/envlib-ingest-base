"""fenz: the FENZ API adapter and the tethys history reader, against fake HTTP built the way each producer builds
its data (the API's JSON; tethys's zstd-compressed netCDF3 chunks with int16 packing and float-day stamps)."""

import json
import os
import tempfile

import numpy as np
import pytest
import zstandard
from scipy.io import netcdf_file

from envlib_ingest_base import fenz, runner

SITES = [
    {'id': 'cust_hv', 'name': 'Cust (HV)', 'latitude': '-43.3', 'longitude': '172.4', 'source_code': 'HV'},
    {'id': 'eltham_hv', 'name': 'Eltham (HV)', 'latitude': '-39.46', 'longitude': '174.31', 'source_code': 'ST'},
    {'id': 'ward_hv', 'name': 'Ward (HV)', 'latitude': '-41.83862', 'longitude': '174.07723', 'source_code': 'HV'},
    {'id': 'ward_b_hv', 'name': 'Ward B (HV)', 'latitude': '-41.83862', 'longitude': '174.07723', 'source_code': 'HV'},
    {'id': 'twin_hv', 'name': 'Twin (HV)', 'latitude': '-40.1', 'longitude': '175.1', 'source_code': 'HV'},
    {'id': 'twin_c_hv', 'name': 'Twin C (HV)', 'latitude': '-40.1', 'longitude': '175.1', 'source_code': None},
    {'id': 'lincoln_nw', 'name': 'Lincoln (NW)', 'latitude': '-43.6', 'longitude': '172.5', 'source_code': 'NW'},
    {'id': 'ngawi_aws_ms', 'name': 'Ngawi Aws (MS)', 'latitude': '-41.6', 'longitude': '175.2', 'source_code': 'MS'},
    {'id': 'matawai_gd', 'name': 'Matawai (GD)', 'latitude': '-38.4', 'longitude': '177.5', 'source_code': 'GD'},
    {'id': 'okahukura_cf', 'name': 'Okahukura (CF)', 'latitude': '-38.8', 'longitude': '175.2', 'source_code': 'CF'},
    {
        'id': 'west_coast__mobile_hvm',
        'name': 'West Coast - Mobile (HVM)',
        'latitude': '-42',
        'longitude': '171',
        'source_code': 'HV',
    },
    {'id': None, 'name': None, 'latitude': '-41.0', 'longitude': '175.9', 'source_code': 'OD'},
]
TYPES = {'air_temperature': '°C', 'relative_humidity': '%', 'wind_speed': 'kph', 'wind_from_direction': '°',
         'precipitation_amount': 'mm', 'soil_temperature': '°C', 'soil_moisture': 'mm'}  # fmt: skip
SERIES = {
    'temp': {'type': 'air_temperature', 'unit': '°C', 'factor': 1.0,
             'tethys': {'hourly': 'temperature|atmosphere|mean|1H',
                        'ten_min': 'temperature|atmosphere|instantaneous|10min'}},
    'wind': {'type': 'wind_speed', 'unit': 'kph', 'factor': 1 / 3.6, 'tethys': {}},
    'rain': {'type': 'precipitation_amount', 'unit': 'mm', 'factor': 1.0,
             'tethys': {'hourly': 'precipitation|atmosphere|cumulative|1H',
                        'ten_min': 'precipitation|atmosphere|cumulative|10min',
                        'mask_by': 'temperature|atmosphere|mean|1H'}},
}  # fmt: skip


def _obs(ref, n=144, end='2026-12-01T04:00'):
    t = np.datetime64(end) - np.arange(n)[::-1] * np.timedelta64(10, 'm')
    data = []
    for typ, unit in TYPES.items():
        vals = [str(round(10 + i * 0.1 + len(ref), 2)) for i in range(n)]
        data.append(
            {
                'type': typ,
                'unit': unit,
                'observations': [{'date': str(x) + ':00Z', 'value': v} for x, v in zip(t, vals, strict=True)],
            }
        )
    return {'data': data}


class Resp:
    def __init__(self, status, payload):
        self.status = status
        self.data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


class FakeHTTP:
    def __init__(self, routes):
        self.routes = routes  # url -> Resp or callable
        self.calls = []

    def request(self, method, url, headers=None, retries=None):  # noqa: ARG002
        self.calls.append(url)
        r = self.routes.get(url)
        if r is None:
            return Resp(404, b'not found')
        return r() if callable(r) else r


def _api(**over):
    routes = {fenz.API: Resp(200, {'data': SITES})}
    for s in SITES:
        if s['id']:
            routes[f"{fenz.API}/{s['id']}/observedweather"] = Resp(200, _obs(s['id']))
    routes.update(over)
    return FakeHTTP(routes)


def _adapter(http=None, suffixes=('hv',), **kw):
    src = fenz.FenzSource(http=http or _api(), pause=0, retries=1)
    return fenz.FenzAdapter(src, SERIES, suffixes=suffixes, co_located={'ward_b_hv': 'ward_hv'}, **kw)


# --- operators --------------------------------------------------------------------------------------------------


def test_the_operator_sets_are_disjoint_and_unknown_suffixes_are_denied():
    fz = set(_adapter().stations('temp'))
    rs = set(_adapter(suffixes=('nw', 'ms')).stations('temp'))
    assert fz == {'cust_hv', 'eltham_hv', 'ward_hv'}  # twin_* collide unconfigured: left out
    assert rs == {'lincoln_nw', 'ngawi_aws_ms'}
    assert not fz & rs
    for bad in (('cf',), ('st',), ('hvm',), ('xx',)):
        with pytest.raises(ValueError, match='not a known fixed-station operator'):
            _adapter(suffixes=bad)


def test_the_suffix_decides_not_source_code():
    assert 'eltham_hv' in _adapter().stations('temp')  # source_code ST: FENZ's, mislabelled


def test_names_lose_the_operator_tag():
    assert _adapter().stations('temp')['cust_hv']['name'] == 'Cust'


def test_an_unconfigured_collision_is_left_out_and_alarmed(monkeypatch):
    alarms = []
    monkeypatch.setattr(fenz, '_alarm', lambda n, r, _m: alarms.append((n, r)))
    a = _adapter()
    assert 'twin_hv' not in a.stations('temp')
    a.check('temp', [])
    a.check('rain', [])  # once per run
    assert [x for x in alarms if x[0] == 'fenz:collision'] == [('fenz:collision', 'twin_c_hv,twin_hv')]


def test_a_diverging_alias_is_alarmed(monkeypatch):
    alarms = []
    monkeypatch.setattr(fenz, '_alarm', lambda n, r, _m: alarms.append((n, r)))
    _adapter().check('temp', [])
    assert ('fenz:alias', 'ward_b_hv') in alarms  # the fake bakes each ref's name length into its values
    http = _api(**{f'{fenz.API}/ward_b_hv/observedweather': Resp(200, _obs('ward_hv'))})
    alarms.clear()
    _adapter(http).check('temp', [])
    assert ('fenz:alias', 'ward_b_hv') not in alarms


# --- fetch ------------------------------------------------------------------------------------------------------


def test_fetch_converts_units_and_keeps_the_window():
    a = _adapter()
    t, v, q = a.fetch('wind', 'cust_hv', np.datetime64('2026-12-01T00:00'), np.datetime64('2026-12-01T04:00'))
    assert t[0] == np.datetime64('2026-12-01T00:00') and t[-1] == np.datetime64('2026-12-01T04:00') and t.size == 25
    assert v[-1] == pytest.approx((10 + 143 * 0.1 + 7) / 3.6, abs=1e-6)
    assert np.isnan(q).all()


def test_a_changed_unit_refuses_the_series():
    obs = _obs('cust_hv')
    for d in obs['data']:
        if d['type'] == 'wind_speed':
            d['unit'] = 'km/h'
    a = _adapter(_api(**{f'{fenz.API}/cust_hv/observedweather': Resp(200, obs)}))
    with pytest.raises(runner.SeriesRefused, match='km/h'):
        a.fetch('wind', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))
    assert a.fetch('temp', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))[0].size == 144


def test_one_request_per_site_for_every_series_and_a_failure_is_cached():
    http = _api(**{f'{fenz.API}/eltham_hv/observedweather': Resp(500, b'oops')})
    a = _adapter(http)
    for key in SERIES:
        a.fetch(key, 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))
    for key in SERIES:
        with pytest.raises(RuntimeError, match='HTTP 500'):
            a.fetch(key, 'eltham_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))
    assert http.calls.count(f'{fenz.API}/cust_hv/observedweather') == 1
    assert http.calls.count(f'{fenz.API}/eltham_hv/observedweather') == 1


def test_a_401_is_access_denied():
    a = _adapter(_api(**{f'{fenz.API}/cust_hv/observedweather': Resp(401, b'FailedToResolveAPIKey')}))
    with pytest.raises(runner.SourceAccessDenied, match='401'):
        a.fetch('temp', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))


def test_a_series_the_site_does_not_serve_is_empty_and_a_mobile_unit_never_listed():
    obs = _obs('cust_hv')
    obs['data'] = [d for d in obs['data'] if d['type'] != 'wind_speed']
    a = _adapter(_api(**{f'{fenz.API}/cust_hv/observedweather': Resp(200, obs)}))
    assert a.fetch('wind', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))[0].size == 0
    assert not any('mobile' in r for r in a.stations('temp'))


def test_conflicting_duplicate_stamps_are_dropped():
    obs = _obs('cust_hv', n=3)
    for d in obs['data']:
        d['observations'].append({'date': d['observations'][1]['date'], 'value': '99'})  # conflicting
        d['observations'].append(dict(d['observations'][2]))  # exact duplicate
    a = _adapter(_api(**{f'{fenz.API}/cust_hv/observedweather': Resp(200, obs)}))
    t, v, _ = a.fetch('temp', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))
    assert t.size == 2 and 99 not in v


# --- tethys -----------------------------------------------------------------------------------------------------

Z = zstandard.ZstdCompressor()
TETHYS_DS = {
    'temperature|atmosphere|mean|1H': ('dsT1', 'temperature', 0.1, 'mean', '1H'),
    'precipitation|atmosphere|cumulative|1H': ('dsP1', 'precipitation', 0.1, 'cumulative', '1H'),
    'relative_humidity|atmosphere|mean|1H': ('dsR1', 'relative_humidity', 0.1, 'mean', '1H'),
    'temperature|atmosphere|instantaneous|10min': ('dsT10', 'temperature', 0.1, 'instantaneous', '10min'),
    'precipitation|atmosphere|cumulative|10min': ('dsP10', 'precipitation', 0.1, 'cumulative', '10min'),
}


def _chunk(param, ref, times_s, values, scale):
    """A tethys results chunk: netCDF3, time as float64 days since 1970, int16 packed, then zstd."""
    days = np.asarray(times_s, 'float64') / 86400.0
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'c.nc')
        f = netcdf_file(p, 'w')
        f.createDimension('time', days.size)
        f.createDimension('geometry', 1)
        f.createDimension('height', 1)
        f.createDimension('string11', 11)
        tv = f.createVariable('time', 'd', ('time',))
        tv[:] = days
        tv._FillValue = np.float64(-99999999.0)
        packed = np.where(np.isnan(values), -9999, np.round(np.asarray(values) / scale)).astype('int16')
        vv = f.createVariable(param, 'h', ('time', 'geometry', 'height'))
        vv[:] = packed.reshape(-1, 1, 1)
        vv.scale_factor = np.float64(scale)
        vv._FillValue = np.int16(-9999)
        rv = f.createVariable('ref', 'c', ('geometry', 'string11'))
        rv[0, :] = np.array(list(ref.ljust(11, '\x00')), 'S1')
        f.close()
        with open(p, 'rb') as fh:
            return Z.compress(fh.read())


def _epoch_s(iso):
    return float(np.datetime64(iso, 's').astype('int64'))


def _tethys(records, *, drop_from_manifest=(), list_len=None):
    """``records``: {(param_key, station_id): (ref, times_s, values)} -> a FakeHTTP serving a tethys bucket."""
    base = fenz.TETHYS_URL
    j = lambda o: Resp(200, Z.compress(json.dumps(o).encode()))  # noqa: E731
    dsets = [{'dataset_id': i, 'parameter': p, 'feature': 'atmosphere', 'aggregation_statistic': s,
              'frequency_interval': fq} for _k, (i, p, _sc, s, fq) in TETHYS_DS.items()]  # fmt: skip
    routes = {base + 'tethys/v4.datasets.json.zst': j(dsets)}
    for key, (dsid, param, scale, _s, _f) in TETHYS_DS.items():
        routes[base + f'tethys/v4/{dsid}.versions.json.zst'] = j([{'version_date': '2022-03-23T00:00:00'}])
        stations, manifest = [], []
        for (pk, sid), (ref, ts, vs) in records.items():
            if pk != key:
                continue
            n = len(ts) if list_len is None else list_len
            stations.append({'station_id': sid, 'ref': ref, 'dimensions': {'time': n}})
            ck = f'tethys/v4/{dsid}/20220323T000000Z/{sid}/c0.results.nc.zst'
            routes[base + ck] = Resp(200, _chunk(param, ref, ts, np.asarray(vs, 'float64'), scale))
            if sid not in drop_from_manifest:
                manifest.append({'station_id': sid, 'key': ck})
        routes[base + f'tethys/v4/{dsid}/20220323T000000Z.stations.json.zst'] = j(stations)
        routes[base + f'tethys/v4/{dsid}/20220323T000000Z.results_chunks.json.zst'] = j(manifest)
    return FakeHTTP(routes)


SID = fenz.Tethys.station_id(172.4, -43.3)  # cust_hv's live location


def _tethys_reader(http, tmp_path):
    return fenz.Tethys(tmp_path / 'tcache', http=http)


def test_tethys_stamps_are_snapped_and_conflicts_dropped(tmp_path):
    base = _epoch_s('2025-07-01T00:00')
    ts = [base + 600 * i for i in range(6)]
    ts[1] += 2.56e-7  # float-day jitter
    ts[2] += 27  # a late stamp
    ts[4] += 75  # too far off the grid: dropped
    ts.append(base + 600 * 5 + 24)  # snaps onto slot 5 with a different value: both dropped
    vs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 9.9]
    http = _tethys({('temperature|atmosphere|instantaneous|10min', SID): ('cust_hv', ts, vs)})
    t, v = _tethys_reader(http, tmp_path).series('temperature|atmosphere|instantaneous|10min', [SID],
                                                 accept=lambda r: r.endswith('_hv'))  # fmt: skip
    got = {str(x)[11:16]: y for x, y in zip(t, v, strict=True)}
    assert got == {'00:00': 1.0, '00:10': 2.0, '00:20': 3.0, '00:30': 4.0}


def test_tethys_refuses_a_chunk_written_by_another_operator(tmp_path):
    http = _tethys({('temperature|atmosphere|mean|1H', SID): ('lincoln_nw', [_epoch_s('2022-01-01')], [5.0])})
    with pytest.raises(RuntimeError, match='not an accepted operator'):
        _tethys_reader(http, tmp_path).series('temperature|atmosphere|mean|1H', [SID],
                                              accept=lambda r: r.endswith('_hv'))  # fmt: skip


def test_tethys_refuses_a_record_shorter_than_its_station_list(tmp_path):
    http = _tethys({('temperature|atmosphere|mean|1H', SID): ('cust_hv', [_epoch_s('2022-01-01')], [5.0])}, list_len=5)
    with pytest.raises(RuntimeError, match='read 1 stamps, the station list says 5'):
        _tethys_reader(http, tmp_path).series('temperature|atmosphere|mean|1H', [SID], accept=lambda _r: True)


def test_a_station_the_manifest_omits_is_found_under_a_sibling_key(tmp_path):
    ts = [_epoch_s('2022-01-01T00:00') + 3600 * i for i in range(3)]
    recs = {('relative_humidity|atmosphere|mean|1H', SID): ('cust_hv', ts, [70.0, 71.0, 72.0]),
            ('temperature|atmosphere|mean|1H', SID): ('cust_hv', ts, [5.0, 6.0, 7.0])}  # fmt: skip
    http = _tethys(recs, drop_from_manifest=(SID,))
    # neither manifest lists it: the RH chunk exists under the temperature chunk's key with the RH dataset id
    http.routes[fenz.TETHYS_URL + 'tethys/v4/dsT1/20220323T000000Z.results_chunks.json.zst'] = Resp(
        200,
        Z.compress(
            json.dumps(
                [{'station_id': SID, 'key': f'tethys/v4/dsT1/20220323T000000Z/{SID}/c0.results.nc.zst'}]
            ).encode()
        ),
    )
    _t, v = _tethys_reader(http, tmp_path).series('relative_humidity|atmosphere|mean|1H', [SID], accept=lambda _r: True)
    assert list(v) == [70.0, 71.0, 72.0]


def _history(tmp_path):
    h0 = _epoch_s('2020-12-31T00:00')
    hours = [h0 + 3600 * i for i in range(24 * 60)]  # 2020-12-31 -> 2021-02-28
    temp_h = [10.0 + (i % 24) / 10 for i in range(len(hours))]
    temp_h[24 * 30 + 5] = np.nan  # an outage hour: tethys has no temperature mean for it ...
    rain_h = [0.2 if i % 7 == 0 else 0.0 for i in range(len(hours))]  # ... but a rain "total" of 0.0
    t10 = [_epoch_s('2021-02-20T03:10') + 600 * i for i in range(300)]  # the 10-min era starts mid-hour
    recs = {('temperature|atmosphere|mean|1H', SID): ('cust_hv', hours, temp_h),
            ('precipitation|atmosphere|cumulative|1H', SID): ('cust_hv', hours, rain_h),
            ('temperature|atmosphere|instantaneous|10min', SID): ('cust_hv', t10, [8.0] * len(t10)),
            ('precipitation|atmosphere|cumulative|10min', SID): ('cust_hv', t10, [0.2] * len(t10))}  # fmt: skip
    tet = _tethys_reader(_tethys(recs), tmp_path)
    return _adapter(tethys=tet, datasets={'temp-1h': 'temp', 'rain-1h': 'rain'})


def test_as_given_hourly_runs_from_history_start_to_the_seam_with_rain_masked(tmp_path):
    a = _history(tmp_path)
    t, _v, freq = a.record_values('temp-1h', 'cust_hv')
    assert freq == '1h'
    assert t[0] == fenz.HISTORY_FROM  # nothing before 2021-01-27
    assert t[-1] == np.datetime64('2021-02-20T03:00')  # the last hour before the seam (04:00)
    tr, _vr, _f = a.record_values('rain-1h', 'cust_hv')
    outage = np.datetime64('2021-01-30T05:00')
    hour = np.timedelta64(1, 'h')
    for h in (outage - hour, outage, outage + hour):  # the hour and both neighbours: the mask is strict
        assert h not in tr
    assert outage - 2 * hour in tr and outage + 2 * hour in tr
    assert outage not in t


def test_the_raw_record_starts_at_the_seam(tmp_path):
    a = _history(tmp_path)
    t, v, q = a.record('temp', 'cust_hv')
    assert t[0] == np.datetime64('2021-02-20T04:00')  # readings before the first whole hour are not used
    assert v[0] == 8.0 and np.isnan(q).all()


def test_the_seam_leaves_no_hole_and_no_double_in_the_hourly_product(tmp_path):
    a = _history(tmp_path)
    given, _, _ = a.record_values('temp-1h', 'cust_hv')
    t, v, q = a.record('temp', 'cust_hv')
    cfg = {'metadata': {'aggregation_statistic': 'mean', 'frequency_interval': '1h'}, 'series': 'temp'}
    hourly = runner.dataset_values(None, cfg, 'cust_hv', t, v, q)
    assert hourly[0][0] == given[-1] + np.timedelta64(1, 'h')


def test_a_from_cutoff_moves_the_record_start(tmp_path):
    a = _history(tmp_path)
    a.series = {**a.series, 'temp': {**a.series['temp'], 'tethys': {**a.series['temp']['tethys'],
                                                                      'from': '2021-02-21T00:00'}}}  # fmt: skip
    a._tseries.clear()
    assert a.record('temp', 'cust_hv')[0][0] == np.datetime64('2021-02-21T00:00')
    given, _, _ = a.record_values('temp-1h', 'cust_hv')
    assert given[-1] == np.datetime64('2021-02-20T23:00')  # the as-given values run to the cutoff: no hole


def test_retired_stations_and_extra_ids():
    old = fenz.Tethys.station_id(172.40001, -43.30002)  # a coordinate correction under 1 km
    a = _adapter(retired={'balmoral_hv': {'lon': 172.7, 'lat': -42.8, 'name': 'Balmoral'}},
                 extra_ids={'cust_hv': [old]}, earlier_names={'eltham_hv': ['eltham_st']})  # fmt: skip
    assert a.retired_stations('temp') == {'balmoral_hv': {'lon': 172.7, 'lat': -42.8, 'name': 'Balmoral'}}
    assert a._station_ids('cust_hv') == [SID, old]
    with pytest.raises(KeyError, match='not a live or retired station'):  # an _nw station is never read here
        a._station_ids('lincoln_nw')


def test_a_chunk_must_be_written_by_this_station():
    a = _adapter(earlier_names={'eltham_hv': ['eltham_st']})
    assert a._accept('cust_hv', 'cust_hv')
    assert a._accept('kaiwhata', 'kaiwhata_hv')  # its name before the suffixes
    assert a._accept('eltham_st', 'eltham_hv')  # a reviewed earlier name
    assert a._accept('ward_b_hv', 'ward_hv')  # its co-located alias
    for other in ('eltham_hv', 'lincoln_nw', 'lincoln', 'kaiwhata', 'eltham_st'):
        assert not a._accept(other, 'cust_hv'), other  # another station, whatever its operator


def test_the_identity_tables_are_validated_before_any_history_is_read():
    with pytest.raises(ValueError, match='both retired and live'):
        _adapter(retired={'cust_hv': {'lon': 172.9, 'lat': -43.3, 'name': 'old'}}).retired_stations('temp')
    eltham = fenz.Tethys.station_id(174.31, -39.46)
    with pytest.raises(ValueError, match="eltham_hv's own location"):
        _adapter(extra_ids={'cust_hv': [eltham]})._station_ids('cust_hv')
    old = fenz.Tethys.station_id(171.0, -44.0)
    with pytest.raises(ValueError, match='listed under both'):
        _adapter(extra_ids={'cust_hv': [old], 'eltham_hv': [old]})._station_ids('cust_hv')


def test_a_kept_ref_leaving_the_list_while_its_alias_stays_is_alarmed(monkeypatch):
    alarms = []
    monkeypatch.setattr(fenz, '_alarm', lambda n, r, _m: alarms.append((n, r)))
    http = _api(**{fenz.API: Resp(200, {'data': [s for s in SITES if s['id'] != 'ward_hv']})})
    a = _adapter(http)
    assert 'ward_hv' not in a.stations('temp') and 'ward_b_hv' not in a.stations('temp')
    a.check('temp', [])
    assert ('fenz:kept-ref-gone', 'ward_hv') in alarms


def test_live_stamps_are_snapped_like_tethys_stamps():
    obs = _obs('cust_hv', n=4)
    for d in obs['data']:
        d['observations'][1]['date'] = d['observations'][1]['date'].replace(':00Z', ':27Z')  # late, kept
        d['observations'][2]['date'] = (
            d['observations'][2]['date']
            .replace(':00Z', ':00Z')
            .replace(d['observations'][2]['date'][14:16], d['observations'][2]['date'][14:15] + '1')
        )  # +1 min 0 s: kept
        d['observations'][3]['date'] = d['observations'][3]['date'][:17] + '00Z'
    a = _adapter(_api(**{f'{fenz.API}/cust_hv/observedweather': Resp(200, obs)}))
    t, _v, _q = a.fetch('temp', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-02'))
    assert (t.astype('int64') % 600_000_000 == 0).all()
    assert np.datetime64('2026-12-01T03:40') in t  # the 03:40:27 reading, snapped


def test_fetch_honours_the_end_and_record_honours_start_and_end(tmp_path):
    a = _adapter()
    t, _v, _q = a.fetch('temp', 'cust_hv', np.datetime64('2026-11-30'), np.datetime64('2026-12-01T02:00'))
    assert t[-1] == np.datetime64('2026-12-01T02:00')
    h = _history(tmp_path)
    t, _v, _q = h.record('temp', 'cust_hv', start='2021-02-20T10:00', end='2021-02-20T12:00')
    assert t[0] == np.datetime64('2021-02-20T10:00') and t[-1] == np.datetime64('2021-02-20T12:00')


def test_tethys_factor_is_applied(tmp_path):
    h = _history(tmp_path)
    h.series = {**h.series, 'temp': {**h.series['temp'], 'tethys_factor': 2.0}}
    _t, v, _q = h.record('temp', 'cust_hv')
    _tv, vv, _f = h.record_values('temp-1h', 'cust_hv')
    assert v[0] == 16.0 and vv[0] == pytest.approx(2 * 10.0)


def test_tethys_time_fill_values_are_dropped(tmp_path):
    ts = [_epoch_s('2022-01-01T00:00'), -99999999.0 * 86400, _epoch_s('2022-01-01T01:00')]
    http = _tethys({('temperature|atmosphere|mean|1H', SID): ('cust_hv', ts, [5.0, 6.0, 7.0])}, list_len=2)
    t, v = _tethys_reader(http, tmp_path).series('temperature|atmosphere|mean|1H', [SID], accept=lambda _r: True)
    assert v.tolist() == [5.0, 7.0] and t.size == 2


def test_decoded_values_are_the_packing_decimals(tmp_path):
    # int16 3 * 0.1 is 0.30000000000000004 in float64; the reader returns 0.3
    ts = [_epoch_s('2022-01-01T00:00') + 3600 * i for i in range(2)]
    http = _tethys({('precipitation|atmosphere|cumulative|1H', SID): ('cust_hv', ts, [0.3, 0.7])})
    _t, v = _tethys_reader(http, tmp_path).series('precipitation|atmosphere|cumulative|1H', [SID],
                                                  accept=lambda _r: True)  # fmt: skip
    assert v.tolist() == [0.3, 0.7]

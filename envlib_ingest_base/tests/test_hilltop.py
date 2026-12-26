"""The Hilltop adapter, against a fake server.

SiteList and MeasurementList answers are real GDC responses recorded on 2026-11-28 and trimmed to
two CC BY 4.0 sites (``data/hilltop/``). GetData answers come from a synthetic series the fake
serves the way GDC does: local NZST stamps, ``TimeInterval`` inclusive at both ends, and the
server's error texts (four different ones have been seen for an unknown measurement).
"""

import json
import pathlib
import urllib.parse
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from hilltoppy import mountain_top, web_service

from envlib_ingest_base import hilltop
from envlib_ingest_base.hilltop import FetchError, HilltopSource, SiteRefused

DATA = pathlib.Path(__file__).parent / 'data' / 'hilltop'
KAN = 'Waipaoa River at Kanakanaia'
SERVER = 'hilltop.example_data.hts'  # HilltopSource.server for the fake's base URL
NZST = np.timedelta64(12, 'h')

UNKNOWN_MEASUREMENT_TEXTS = (
    'No data source for Bogus.',
    'No data for Water Level [Water Level : 0] at Adventure Playground at Awapuni Road GPA003',
    'No data for site 64602',
    'Quality codes for Water Quality data must be read with the standard series data.',
)


def _fixture(name):
    return (DATA / name).read_text(encoding='utf-8')


def _getdata_xml(site, item, local_times, values, quality=None):
    rows = []
    for i, (t, v) in enumerate(zip(local_times, values, strict=True)):
        q = '' if quality is None else f'<Q{item}>{int(quality[i])}</Q{item}>'
        rows.append(f'<E><T>{np.datetime64(t, "s")!s}</T><I{item}>{v}</I{item}>{q}</E>')
    return (
        '<?xml version="1.0" ?><Hilltop><Agency>Test</Agency>'
        f'<Measurement SiteName="{site}"><DataSource Name="Water Level" NumItems="2">'
        '<TSType>StdSeries</TSType><DataType>SimpleTimeSeries</DataType><Interpolation>Instant</Interpolation>'
        f'</DataSource><Data DateFormat="Calendar" NumItems="2">{"".join(rows)}</Data></Measurement></Hilltop>'
    )


def _gdc_date(t):
    d = np.datetime64(t, 's').astype(object)
    return f'{d.day:>2}-{d:%b-%Y %H:%M:%S}'


class FakeHilltop:
    """Serves the recorded SiteList/MeasurementList and a synthetic GetData series."""

    def __init__(self):
        self.series = {}  # (site, measurement) -> (local datetime64[s] stamps, values, quality or None)
        self.errors = {}  # (site, measurement) -> server error text for every GetData
        self.sitelist = _fixture('sitelist_water_level.xml')
        self.measurement_list = _fixture('measurementlist_kanakanaia.xml')
        self.sitelists = {}  # measurement -> SiteList XML, where it differs from `sitelist` (0.13.0)
        self.measurement_lists = {}  # site -> MeasurementList XML, where it differs from `measurement_list`
        self.requests = []

    def __call__(self, url, timeout=60, **kwargs):  # noqa: ARG002 - hilltop-py's signature
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        self.requests.append(q)
        req = q['Request']
        if req == 'SiteList':
            return ET.fromstring(self.sitelists.get(q.get('Measurement'), self.sitelist).encode('utf-8'))
        if req == 'MeasurementList':
            return ET.fromstring(self.measurement_lists.get(q.get('Site'), self.measurement_list).encode('utf-8'))
        key = (q['Site'], q['Measurement'])
        if key in self.errors:
            return ET.fromstring(f'<HilltopServer><Error>{self.errors[key]}</Error></HilltopServer>')
        a, b = (np.datetime64(x, 's') for x in q['TimeInterval'].split('/'))
        t, v, qual = self.series.get(key, (np.empty(0, 'datetime64[s]'), np.empty(0), None))
        sel = (t >= a) & (t <= b)  # inclusive at both ends, as GDC serves
        if not sel.any():  # GDC's own wording: 'No data from  1-Jan-2030 00:00:00 to  2-Jan-2030 00:00:00'
            return ET.fromstring(
                f'<HilltopServer><Error>No data from {_gdc_date(a)} to {_gdc_date(b)}</Error></HilltopServer>'
            )
        # Item 1 for both: at Kanakanaia the rated Flow is a virtual item 1 of the Water Level datasource
        return ET.fromstring(_getdata_xml(q['Site'], 1, t[sel], v[sel], None if qual is None else qual[sel]).encode())


@pytest.fixture
def fake(monkeypatch):
    f = FakeHilltop()
    monkeypatch.setattr(web_service, 'get_hilltop_xml', f)
    monkeypatch.setattr(mountain_top, 'get_hilltop_xml', f)
    return f


@pytest.fixture
def src(fake):  # noqa: ARG001 - the fake must be installed first
    return HilltopSource('http://hilltop.example/', 'data.hts')


def five_min_local(a, b):
    return np.arange(np.datetime64(a, 's'), np.datetime64(b, 's') + np.timedelta64(1, 's'), np.timedelta64(5, 'm'))


# --- discovery -------------------------------------------------------------------------------------


def test_sites_are_keyed_by_siteid_with_raw_text(src, fake):
    rows, no_coords = src.sites('Water Level')
    assert no_coords == []
    assert set(rows) == {'423', '128'}
    kan = rows['423']
    assert kan['SiteName'] == KAN
    assert kan['lat'] == pytest.approx(-38.46156491)
    assert kan['FirstSynonym'] == 'Waipaoa River at Kanakanaia Bridge'
    assert kan['LawaSiteID'] == 'GDC-00027'
    assert kan['DataLicense'] == 'CC BY 4.0'
    assert isinstance(rows['128']['FirstSynonym'], (str, type(None)))  # text stays text
    # the council's notes on a site can name people: never asked for, and never kept when the server sends them anyway
    # (this SiteList does)
    assert 'Comment' in fake.sitelist
    assert 'Comment' not in kan
    assert 'Comment' not in rows['128']
    q = [r for r in fake.requests if r['Request'] == 'SiteList'][-1]
    assert q['Measurement'] == 'Water Level'
    assert 'SiteID' in q['SiteParameters']
    assert 'Comment' not in q['SiteParameters']


def _sitelist(*sites):
    body = ''.join(
        f'<Site Name="{n}">' + (f'<Latitude>{lat}</Latitude><Longitude>177.9</Longitude>' if lat else '')
        + (f'<SiteID>{sid}</SiteID>' if sid is not None else '') + '</Site>'
        for n, sid, lat in sites
    )  # fmt: skip
    return f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>'


def test_sites_refuse_a_missing_or_shared_siteid(src, fake):
    fake.sitelist = _sitelist(('A', '1', -38.1), ('B', None, -38.2))
    with pytest.raises(ValueError, match="site 'B' has no SiteID"):
        src.sites('Water Level')
    fake.sitelist = _sitelist(('A', '1', -38.1), ('B', '1', -38.2))
    with pytest.raises(ValueError, match="SiteID '1' is shared by 'A' and 'B'"):
        src.sites('Water Level')
    fake.sitelist = _sitelist(('A', '01', -38.1), ('B', '2', None))
    rows, no_coords = src.sites('Water Level')
    assert list(rows) == ['01']  # a leading zero survives
    assert no_coords == ['B']


def test_stations_from_rows(src):
    rows, _ = src.sites('Water Level')
    rows['128']['Altitude'] = '7m'
    rows['423']['LawaSiteID'] = None
    st = hilltop.stations(rows)
    assert st['423'] == {'lon': pytest.approx(177.8766788), 'lat': pytest.approx(-38.46156491), 'name': KAN,
                         'altitude': 35.0, 'alt_name': 'Waipaoa River at Kanakanaia Bridge', 'lawa_id': None}  # fmt: skip
    assert st['128']['altitude'] == 7.0


@pytest.mark.parametrize(('raw', 'metres'), [('35', 35.0), ('15.62', 15.62), ('7m', 7.0), (' 7 m ', 7.0),
                                             ('abc', None), ('', None), (None, None),
                                             (float('nan'), None)])  # fmt: skip
def test_parse_altitude(raw, metres):
    assert hilltop.parse_altitude(raw) == metres


# --- measurement checks ---------------------------------------------------------------------------


def test_flow_resolves_to_the_rated_time_series(src):
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    assert row['DataSourceName'] == 'Water Level'
    assert row['Units'] == 'cumecs'
    assert row['factor'] == 1.0
    row = src.measurement(KAN, 'Water Level', variable='gage_height', statistic='mean')
    assert row['Units'] == 'm'


@pytest.mark.parametrize(
    ('name', 'variable', 'statistic', 'match'),
    [
        ('Flow [Gauging Results]', 'streamflow', 'point', 'not a standard time series'),
        ('External S.G.', 'gage_height', 'point', 'not a standard time series'),
        ('Flow', 'streamflow', 'sum', "Interpolation 'Instant'; 'sum' needs 'Incremental'"),
        ('Sediment Concentration', 'streamflow', 'point', "unknown units 'g/m3'"),
        ('Bogus', 'streamflow', 'point', "no measurement 'Bogus'"),
    ],
)
def test_measurement_refusals(src, name, variable, statistic, match):
    with pytest.raises(SiteRefused, match=match):
        src.measurement(KAN, name, variable=variable, statistic=statistic)


def _one_series(name, units, interpolation, tstype='StdSeries', datatype='SimpleTimeSeries'):
    return (
        f'<HilltopServer><DataSource Name="ds" Site="x"><NumItems>1</NumItems><TSType>{tstype}</TSType>'
        f'<DataType>{datatype}</DataType><Interpolation>{interpolation}</Interpolation><From>2020-01-01T00:00:00</From>'
        f'<To>2026-12-23T00:00:00</To><Measurement Name="{name}"><Item>1</Item><RequestAs>{name}</RequestAs>'
        f'<Units>{units}</Units></Measurement></DataSource></HilltopServer>'
    )


def test_rain6_is_rain_and_nothing_else(src, fake):
    # HRC serves its own rain as Rain6 (planning/hrc/README.md); no other variable may come from it
    fake.measurement_list = _one_series('Rainfall', 'mm', 'Incremental', datatype='Rain6')
    row = src.measurement(KAN, 'Rainfall', variable='precipitation', statistic='sum')
    assert (row['DataType'], row['factor']) == ('Rain6', 1.0)
    for name, units, variable in (('Flow', 'cumecs', 'streamflow'), ('Stage', 'mm', 'gage_height')):
        fake.measurement_list = _one_series(name, units, 'Instant', datatype='Rain6')
        with pytest.raises(SiteRefused, match='Rain6/StdSeries, not a standard time series'):
            src.measurement(KAN, name, variable=variable, statistic='point')
    fake.measurement_list = _one_series('Rainfall', 'mm', 'Incremental', datatype='WindDirection')
    with pytest.raises(SiteRefused, match='WindDirection/StdSeries, not a standard time series'):
        src.measurement(KAN, 'Rainfall', variable='precipitation', statistic='sum')


@pytest.mark.parametrize('tstype', ['CheckSeries', 'CheckQualSeries', 'StdQualSeries', 'Not Seen Yet'])
def test_only_a_standard_series_is_data(src, fake, tstype):
    # the only Flow of its site, so nothing but the series type can refuse it
    fake.measurement_list = _one_series('Flow', 'cumecs', 'Instant', tstype=tstype)
    with pytest.raises(SiteRefused, match=f'SimpleTimeSeries/{tstype}, not a standard time series'):
        src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')


# --- fetch ------------------------------------------------------------------------------------------


def test_fetch_converts_nzst_to_utc_and_applies_the_factor(src, fake):
    t = five_min_local('2026-11-20T12:00', '2026-11-20T13:00')
    fake.series[(KAN, 'Flow')] = (t, np.arange(t.size) * 1.5, np.full(t.size, 600.0))
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point') | {'factor': 0.001}
    tt, vv, qq, nc = src.fetch(KAN, row, np.datetime64('2026-11-20T00:00'), np.datetime64('2026-11-20T01:00'))
    assert tt[0] == np.datetime64('2026-11-20T00:00', 'us')  # 12:00 NZST
    assert tt.size == 13
    np.testing.assert_allclose(vv, np.arange(13) * 1.5 * 0.001)
    np.testing.assert_allclose(qq, 600.0)
    assert nc == 0
    q = [r for r in fake.requests if r['Request'] == 'GetData'][-1]
    assert q['TimeInterval'] == '2026-11-20T12:00:00/2026-11-20T13:00:00'  # local time on the wire
    assert q['ShowQuality'] == 'Yes'


def test_fetch_reads_the_recorded_getdata(src, fake, monkeypatch):
    # the real GetData reply for 2026-11-20 00:00-02:00 NZST: 25 readings at 5 min
    rec = ET.fromstring(_fixture('getdata_kanakanaia_water_level.xml').encode())
    monkeypatch.setattr(mountain_top, 'get_hilltop_xml', lambda url, **_k: rec if 'GetData' in url else fake(url))
    row = src.measurement(KAN, 'Water Level', variable='gage_height', statistic='point')
    tt, vv, qq, _nc = src.fetch_piece(KAN, row, np.datetime64('2026-11-19T12:00'), np.datetime64('2026-11-19T14:00'))
    assert tt[0] == np.datetime64('2026-11-19T12:00', 'us')
    assert tt.size == 25
    assert vv[0] == pytest.approx(2.2367873)
    assert np.isnan(qq).all()  # this reply carried no quality codes


def test_no_data_window_is_empty_and_other_errors_raise(src, fake):
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    tt, _vv, _qq, _nc = src.fetch_piece(KAN, row, np.datetime64('2030-01-01'), np.datetime64('2030-01-02'))
    assert tt.size == 0  # the fake answers 'No data from ...'
    for text in (*UNKNOWN_MEASUREMENT_TEXTS, 'The server is set to only send data 100 years back from today'):
        fake.errors[(KAN, 'Flow')] = text
        with pytest.raises(FetchError, match=text.split(' [')[0][:20]):
            src.fetch_piece(KAN, row, np.datetime64('2026-01-01'), np.datetime64('2026-01-02'))


def test_empty_hilltop_reply_is_empty(src, fake, monkeypatch):
    empty = ET.fromstring(_fixture('getdata_empty_1927.xml').encode())
    monkeypatch.setattr(mountain_top, 'get_hilltop_xml', lambda url, **_k: empty if 'GetData' in url else fake(url))
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    tt, *_ = src.fetch_piece(KAN, row, np.datetime64('1927-01-01'), np.datetime64('1927-01-02'))
    assert tt.size == 0


def test_conflicting_duplicates_are_dropped_and_exact_ones_collapse():
    t = np.array(['2026-01-01T00:00', '2026-01-01T00:05', '2026-01-01T00:05', '2026-01-01T00:10',
                  '2026-01-01T00:10', '2026-01-01T00:10', '2026-01-01T00:15'], dtype='datetime64[us]')  # fmt: skip
    v = np.array([1.0, 2.0, 2.0, 3.0, 3.5, 3.0, 4.0])
    tt, vv, _qq, nc = hilltop._dedupe(t, v, np.full(t.size, np.nan))
    assert nc == 1
    assert tt.astype('datetime64[m]').astype(str).tolist() == [
        '2026-01-01T00:00',
        '2026-01-01T00:05',
        '2026-01-01T00:15',
    ]
    np.testing.assert_allclose(vv, [1.0, 2.0, 4.0])


def test_pieces_tile_the_window_without_gaps_or_repeats(src, fake, monkeypatch):
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', 2)
    monkeypatch.setattr(hilltop, 'PIECE_GROW_BELOW', 700)  # 5-min data: 576 a day
    monkeypatch.setattr(hilltop, 'PIECE_SHRINK_ABOVE', 1000)
    t = five_min_local('2026-01-01T12:00', '2026-01-21T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.arange(t.size, dtype='float64'), None)
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    pieces = list(src._pieces(KAN, row, np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-21T00:00')))
    sizes = [int((b - a) / np.timedelta64(1, 'D')) for a, b, *_ in pieces]
    assert sizes[:3] == [2, 4, 2]  # 5-min data is 288 a day: 2 days (577) grows; 4 days (1153) shrinks
    tt = np.concatenate([p[2] for p in pieces])
    assert np.array_equal(tt, (t - NZST).astype('datetime64[us]'))  # every reading exactly once


def test_reachable_start_and_clipping(src, fake):
    assert hilltop.reachable_start('2026-11-28T05:00') == np.datetime64('1926-11-29', 'us')
    assert hilltop.reachable_start('2028-02-29T00:00') == np.datetime64('1928-03-01', 'us')  # 1928 is a leap year
    assert hilltop.reachable_start('2000-02-29T00:00') == np.datetime64('1900-03-01', 'us')  # 1900 is not
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    list(src._pieces(KAN, row, np.datetime64('1900-01-01'), np.datetime64('1926-12-31'), now='2026-11-28'))
    first = next(r for r in fake.requests if r['Request'] == 'GetData')
    assert first['TimeInterval'].startswith('1926-11-29T12:00:00/')  # never asks before the limit


def test_fetch_many_reports_failures_and_stops_after_three_in_a_row(src, fake):
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    t = five_min_local('2026-01-01T12:00', '2026-01-01T13:00')
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    bad = dict(row, MeasurementName='Bogus')
    win = (np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-01T01:00'))
    out = list(src.fetch_many([(KAN, bad), (KAN, bad), (KAN, row), (KAN, bad)], *win))
    assert [e is None for _job, _res, e in out] == [False, False, True, False]
    assert out[2][1][0].size == 13
    with pytest.raises(FetchError, match='3 sites failed in a row'):
        list(src.fetch_many([(KAN, bad)] * 4, *win))


# --- the cache ----------------------------------------------------------------------------------------


def test_cache_record_round_trip_and_resume(src, fake, tmp_path, monkeypatch):
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', 5)
    t = five_min_local('2026-01-01T12:00', '2026-01-31T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.arange(t.size, dtype='float64'), np.full(t.size, 400.0))
    rows, _ = src.sites('Water Level')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    a, b = np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-31T00:00')
    m = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=a, end=b, now='2026-01-31T01:00')
    assert m['site_name'] == KAN
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    assert sorted(p.name for p in d.iterdir()) == sorted([*(p['file'] for p in m['pieces']), 'manifest.json'])
    tt, vv, qq = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    assert np.array_equal(tt, (t - NZST).astype('datetime64[us]'))
    np.testing.assert_allclose(vv, np.arange(t.size))
    np.testing.assert_allclose(qq, 400.0)
    assert json.loads((d / 'manifest.json').read_text())['pieces'] == m['pieces']

    # pieces 01-01..01-06 and 01-06..01-16 were fetched more than 7 days after they ended: final.
    # The last (01-16..01-31) was not. Ten days later, with the series revised, only it is refetched.
    assert [p['end'][:10] for p in m['pieces']] == ['2026-01-06', '2026-01-16', '2026-01-31']
    fake.series[(KAN, 'Flow')] = (t, np.arange(t.size, dtype='float64') + 0.5, np.full(t.size, 400.0))
    n_before = len([r for r in fake.requests if r['Request'] == 'GetData'])
    m2 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=a, end=b, now='2026-02-10T00:00')
    n_new = len([r for r in fake.requests if r['Request'] == 'GetData']) - n_before
    assert m2['pieces'][:2] == m['pieces'][:2]  # kept as they were
    assert all(p['fetched_at'].startswith('2026-02-10') for p in m2['pieces'][2:])
    assert n_new == len(m2['pieces']) - 2  # one request per refetched piece, none for kept ones
    assert not list(d.glob('*.tmp')) and not list(d.glob('.*'))
    assert sorted(p.name for p in d.iterdir()) == sorted([*(p['file'] for p in m2['pieces']), 'manifest.json'])
    tt, vv, _qq = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    assert np.array_equal(tt, (t - NZST).astype('datetime64[us]'))
    cut = tt < np.datetime64('2026-01-16T00:00')
    np.testing.assert_allclose(vv[cut], np.arange(cut.sum()))  # the kept pieces' values
    np.testing.assert_allclose(vv[~cut], np.arange(cut.sum(), t.size) + 0.5)  # refetched, revised


def test_cache_default_window_uses_from_to_in_local_time(src, fake, tmp_path):
    t = five_min_local('2026-11-28T14:00', '2026-11-28T15:30')
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    rows, _ = src.sites('Water Level')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    row = dict(row, From=np.datetime64('2026-11-28T14:00'), To=np.datetime64('2026-11-28T15:30'))
    m = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, now='2026-11-28T05:00')
    assert m['pieces'][0]['start'] == '2026-11-28T02:00:00.000000'  # 14:00 NZST
    tt, _vv, _qq = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    assert tt.size == 19


def test_save_sites_writes_json(src, tmp_path):
    rows, _ = src.sites('Water Level')
    p = hilltop.save_sites(rows, tmp_path, SERVER, 'Water Level', now='2026-11-28T05:00:00')
    assert p.name == 'sites-2026-11-28T050000.json'
    assert json.loads(p.read_text(encoding='utf-8'))['423']['SiteName'] == KAN


def test_a_run_that_fails_part_way_keeps_the_record_it_had(src, fake, tmp_path, monkeypatch):
    # review hilltop-code-1 (Fable): a failed run used to delete its non-final pieces first, so the
    # cache lost data it already held. Now the previous manifest and its files stand until the
    # refetched span is complete.
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', 3)
    monkeypatch.setattr(hilltop, 'PIECE_GROW_BELOW', 0)
    t = five_min_local('2026-01-01T12:00', '2026-01-11T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    rows, _ = src.sites('Water Level')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    a, b = np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-11T00:00')
    m1 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=a, end=b, now='2026-01-11T01:00')
    before = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    calls = {'n': 0}
    real = src.fetch_piece

    def flaky(*args, **kwargs):
        calls['n'] += 1
        if calls['n'] == 2:
            msg = 'simulated server failure'
            raise FetchError(msg)
        return real(*args, **kwargs)

    monkeypatch.setattr(src, 'fetch_piece', flaky)
    with pytest.raises(FetchError):
        hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=a, end=b, now='2026-01-11T02:00')
    after = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    assert np.array_equal(after, before)  # nothing it held was lost
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    m2 = json.loads((d / 'manifest.json').read_text())
    assert m2['pieces'] == m1['pieces']


def test_an_interrupted_prefix_fetch_leaves_no_hole(src, fake, tmp_path, monkeypatch):
    # review hilltop-code-1 (both arms): a failure part-way through the opening-span fetch recorded
    # prefix + kept with a gap between, and no later call ever fetched the gap
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', 31)
    monkeypatch.setattr(hilltop, 'PIECE_GROW_BELOW', 0)
    t = five_min_local('2025-01-01T12:00', '2025-09-01T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    rows, _ = src.sites('Water Level')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    end = np.datetime64('2025-09-01T00:00')
    kw = {'end': end, 'now': '2026-03-01'}
    hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-07-01'), **kw)
    calls = {'n': 0}
    real = src.fetch_piece

    def flaky(*args, **kwargs):
        calls['n'] += 1
        if calls['n'] == 2:
            msg = 'simulated server failure'
            raise FetchError(msg)
        return real(*args, **kwargs)

    monkeypatch.setattr(src, 'fetch_piece', flaky)
    with pytest.raises(FetchError):
        hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), **kw)
    monkeypatch.setattr(src, 'fetch_piece', real)
    m = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), **kw)
    ends = [p['end'] for p in m['pieces']][:-1]
    starts = [p['start'] for p in m['pieces']][1:]
    assert ends == starts  # contiguous
    tt = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    expected = (t - NZST).astype('datetime64[us]')
    assert np.array_equal(tt, expected[(expected >= np.datetime64('2025-01-01')) & (expected <= end)])
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    assert all((d / p['file']).exists() for p in m['pieces'])  # the manifest names only files that exist


def test_cache_fetches_years_before_an_earlier_partial_cache(src, fake, tmp_path):
    # a first call cached only from 01-11; a later call asking from 01-01 must fetch 01-01..01-11
    # too, not resume after the kept pieces and leave the opening days missing without a word
    t = five_min_local('2026-01-01T12:00', '2026-01-31T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.arange(t.size, dtype='float64'), None)
    rows, _ = src.sites('Water Level')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    b = np.datetime64('2026-01-31T00:00')
    hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2026-01-11'), end=b,
                         now='2026-03-01T00:00')  # fmt: skip
    m = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2026-01-01'), end=b,
                             now='2026-03-01T00:00')  # fmt: skip
    assert m['pieces'][0]['start'].startswith('2026-01-01')
    starts = [np.datetime64(p['start']) for p in m['pieces']]
    assert starts == sorted(starts)
    tt, _vv, _qq = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    assert np.array_equal(tt, (t - NZST).astype('datetime64[us]'))


def test_only_the_exact_no_data_wording_means_empty(src, fake):
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    a, b = np.datetime64('2026-01-01'), np.datetime64('2026-01-02')
    for text in ('No data from  1-Jan-2030 00:00:00 to  2-Jan-2030 00:00:00',
                 'No data from 21-Nov-2026 05:00:00 to 28-Nov-2026 05:00:00'):  # fmt: skip
        fake.errors[(KAN, 'Flow')] = text
        assert src.fetch_piece(KAN, row, a, b)[0].size == 0
    for text in (
        'No data from the database: connection lost',
        'No data from  1-Jan-2030',
        'no data from  1-Jan-2030 00:00:00 to  2-Jan-2030 00:00:00',
    ):
        fake.errors[(KAN, 'Flow')] = text
        with pytest.raises(FetchError):
            src.fetch_piece(KAN, row, a, b)


def test_a_sub_second_window_serves_no_stamp_twice(src, fake, monkeypatch):
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', 31)
    monkeypatch.setattr(hilltop, 'PIECE_GROW_BELOW', 0)
    t = five_min_local('2026-01-01T12:00', '2026-03-10T12:00')
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    start = np.datetime64('2026-01-05T00:00:00.400000')
    tt, *_ = src.fetch(KAN, row, start, np.datetime64('2026-03-01T00:00:00.700000'))
    assert np.unique(tt).size == tt.size
    assert tt[0] >= np.datetime64('2026-01-05T00:00', 'us')


def test_two_councils_serving_data_hts_never_share_a_cache(fake):  # noqa: ARG001 - the fake must be installed
    a = HilltopSource('http://hilltop.gdc.govt.nz/', 'data.hts')
    b = HilltopSource('https://hilltop.gw.govt.nz/', 'data.hts')
    assert a.server == 'hilltop.gdc.govt.nz_data.hts'
    assert a.server != b.server
    assert hilltop.site_dir('/c', a.server, 'Flow', '1') != hilltop.site_dir('/c', b.server, 'Flow', '1')


def _cache_setup(src, fake, monkeypatch, days, a='2025-01-01T12:00', b='2025-09-01T12:00'):
    monkeypatch.setattr(hilltop, 'PIECE_START_DAYS', days)
    monkeypatch.setattr(hilltop, 'PIECE_GROW_BELOW', 0)
    t = five_min_local(a, b)
    fake.series[(KAN, 'Flow')] = (t, np.ones(t.size), None)
    rows, _ = src.sites('Water Level')
    return t, rows, src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')


def test_a_failed_refetch_after_a_complete_prefix_keeps_the_old_tail(src, fake, tmp_path, monkeypatch):
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    end = np.datetime64('2025-09-01T00:00')
    # cached from 07-01 on 08-15: the 08-01.. piece is not final yet
    hilltop.cache_record(
        src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-07-01'), end=end, now='2025-09-01T01:00'
    )
    before = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    calls = {'n': 0}
    real = src.fetch_piece

    def fail_in_tail(site_name, r, a, b, **kw):
        calls['n'] += 1
        if a >= np.datetime64('2025-07-01'):  # the prefix (01-01..07-01) succeeds; the tail refetch fails
            msg = 'simulated server failure'
            raise FetchError(msg)
        return real(site_name, r, a, b, **kw)

    monkeypatch.setattr(src, 'fetch_piece', fail_in_tail)
    with pytest.raises(FetchError):
        hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), end=end,
                             now='2025-09-01T02:00')  # fmt: skip
    after = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    assert np.isin(before, after).all()  # the old tail is still there


def test_a_stray_piece_file_is_left_alone_and_never_read(src, fake, tmp_path, monkeypatch):
    # a crashed call can leave a piece file no manifest names; it is harmless and never swept
    # (round hilltop-code-2: sweeping deleted another process's pieces, and every piece when the
    # manifest was missing)
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    end = np.datetime64('2025-03-01T00:00')
    kw = {'start': np.datetime64('2025-01-01'), 'end': end, 'now': '2026-01-01'}
    hilltop.cache_record(src, '423', rows['423'], row, tmp_path, **kw)
    before = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    stray = d / '2025-01-05T000000_2025-01-09T000000.npz'
    np.savez(stray, t=np.zeros(1, 'int64'), v=np.full(1, 99.0), q=np.ones(1))
    hilltop.cache_record(src, '423', rows['423'], row, tmp_path, **kw)
    after = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')
    assert stray.exists()
    assert np.array_equal(after[0], before[0]) and 99.0 not in after[1]


def test_pieces_older_than_the_100_year_limit_are_always_kept(src, fake, tmp_path, monkeypatch):
    # round hilltop-code-2 (finding 3b): a kept run broken by a hole was refetched from the hole on,
    # and the days that had passed the 100-year limit were lost; the cache holds their only copy
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31, a='1927-01-01T12:00', b='1927-06-01T12:00')
    kw = {'start': np.datetime64('1927-01-01'), 'end': np.datetime64('1927-06-01')}
    m = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, now='2026-12-01', **kw)
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    hole = m['pieces'].pop(1)  # a hole between final pieces
    (d / hole['file']).unlink()
    (d / 'manifest.json').write_text(json.dumps(m))
    held = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    later = '2027-05-01'  # by now everything before 1927-05-02 is past the limit
    hilltop.cache_record(src, '423', rows['423'], row, tmp_path, now=later, **kw)
    after = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    assert np.isin(held, after).all()  # nothing the cache held is lost


def test_a_fresh_piece_never_overwrites_a_named_file(src, fake, tmp_path, monkeypatch):
    # round hilltop-code-2 (finding 3f): a refetched piece with a stale piece's name replaced it before
    # the manifest moved, so a failure after it lost a reading
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    kw = {'start': np.datetime64('2025-01-01'), 'end': np.datetime64('2025-03-01T00:00'), 'now': '2025-03-01T01:00'}
    m1 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, **kw)
    m2 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, **kw)
    refetched = [p for p in m2['pieces'] if p not in m1['pieces']]
    assert refetched  # the non-final piece was fetched again
    assert not {p['file'] for p in refetched} & {p['file'] for p in m1['pieces']}


def test_a_hole_in_an_old_manifest_is_fetched_again(src, fake, tmp_path, monkeypatch):
    # a manifest written by 0.9.0-rc could record a hole between final pieces
    t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    end = np.datetime64('2025-06-01T00:00')
    m = hilltop.cache_record(
        src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), end=end, now='2026-01-01'
    )
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    hole = m['pieces'].pop(1)
    (d / hole['file']).unlink()
    (d / 'manifest.json').write_text(json.dumps(m))
    hilltop.cache_record(
        src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), end=end, now='2026-01-01'
    )
    tt = hilltop.read_record(tmp_path, SERVER, 'Flow', '423')[0]
    expected = (t - NZST).astype('datetime64[us]')
    assert np.array_equal(tt, expected[(expected >= np.datetime64('2025-01-01')) & (expected <= end)])


def test_no_data_wording_with_trailing_text_raises(src, fake):
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    fake.errors[(KAN, 'Flow')] = 'No data from  1-Jan-2030 00:00:00 to  2-Jan-2030 00:00:00; database offline'
    with pytest.raises(FetchError):
        src.fetch_piece(KAN, row, np.datetime64('2026-01-01'), np.datetime64('2026-01-02'))


def test_a_call_with_nothing_to_fetch_keeps_every_piece(src, fake, tmp_path, monkeypatch):
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    end = np.datetime64('2025-03-01T00:00')
    m1 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'), end=end,
                              now='2025-03-05')  # fmt: skip
    m2 = hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'),
                              end=np.datetime64('2025-01-15'), now='2025-03-05')  # fmt: skip
    assert m2['pieces'] == m1['pieces']  # the non-final tail is still named


def test_a_failed_piece_write_leaves_no_partial_file(src, fake, tmp_path, monkeypatch):
    _t, rows, row = _cache_setup(src, fake, monkeypatch, 31)
    real = np.savez

    def savez_then_fail(f, **arrays):
        real(f, **arrays)
        msg = 'disk full'
        raise OSError(msg)

    monkeypatch.setattr(hilltop.np, 'savez', savez_then_fail)
    with pytest.raises(OSError, match='disk full'):
        hilltop.cache_record(src, '423', rows['423'], row, tmp_path, start=np.datetime64('2025-01-01'),
                             end=np.datetime64('2025-03-01'), now='2026-01-01')  # fmt: skip
    d = hilltop.site_dir(tmp_path, SERVER, 'Flow', '423')
    assert not list(d.glob('*.npz'))  # the write went to a temporary file, removed on failure


# --- the runner's adapter ----------------------------------------------------------------------------------

SERIES = {
    'flow': {'measurement': 'Flow', 'variable': 'streamflow', 'statistic': 'point', 'units': 'cumecs'},
    'stage': {'measurement': 'Water Level', 'variable': 'gage_height', 'statistic': 'point', 'units': 'm'},
}


def test_adapter_publishes_only_usable_sites(src):
    adapter = hilltop.HilltopAdapter(src, SERIES, usable=lambda sid, _row: sid == '423')
    assert sorted(adapter.stations('stage')) == ['423']
    default = hilltop.HilltopAdapter(src, SERIES)  # default rule: DataLicense 'CC BY 4.0' (both fixture sites)
    assert sorted(default.stations('stage')) == ['128', '423']


def test_adapter_refuses_an_unknown_configured_unit(src):
    with pytest.raises(ValueError, match=r'not in hilltop\.UNITS'):
        hilltop.HilltopAdapter(src, {'flow': dict(SERIES['flow'], units='furlongs')})


def test_adapter_check_refuses_a_site_whose_unit_no_longer_matches(src, fake):
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    assert adapter.check('flow', ['423']) == {}
    fake.measurement_list = fake.measurement_list.replace('<Units>cumecs</Units>', '<Units>l/s</Units>')
    refused = adapter.check('flow', ['423'])
    assert list(refused) == ['423'] and "units 'l/s', config expects 'cumecs'" in refused['423']


def test_adapter_fetches_in_the_configured_unit(src, fake):
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    t_local = five_min_local('2026-01-01T12:00', '2026-01-01T12:30')
    fake.series[(KAN, 'Flow')] = (t_local, np.arange(t_local.size, dtype=float), None)
    t, v, _q = adapter.fetch('flow', '423', t_local[0] - NZST, t_local[-1] - NZST)
    assert t.size == t_local.size and t[0] == (t_local[0] - NZST).astype('datetime64[us]')
    assert v.tolist() == list(range(t_local.size))


def test_adapter_skips_a_bad_siteid_at_an_unusable_site_and_raises_at_a_usable_one(src, fake):
    fake.sitelist = _sitelist(('A', '1', -38.1), ('B', None, -38.2), ('C', '7', -38.3), ('D', '7', -38.4))
    adapter = hilltop.HilltopAdapter(src, SERIES, usable=lambda sid, _row: sid == '1')
    assert sorted(adapter.stations('stage')) == ['1']  # B (no SiteID) and C/D (shared 7) are not usable: skipped
    adapter = hilltop.HilltopAdapter(src, SERIES, usable=lambda sid, _row: sid in ('1', '7'))
    with pytest.raises(ValueError, match="SiteID '7' is shared by 'C' and 'D' \\(a usable site\\)"):
        adapter.stations('stage')
    adapter = hilltop.HilltopAdapter(src, SERIES, usable=lambda _sid, _row: True)
    with pytest.raises(ValueError, match="site 'B' has no SiteID"):
        adapter.stations('stage')


def test_adapter_record_reads_the_cache_clipped(src, fake, tmp_path):
    rows, _ = src.sites('Water Level')
    m = src.measurement(KAN, 'Water Level', variable='gage_height', statistic='point')
    t_local = five_min_local('2026-01-01T00:00', '2026-01-02T00:00')
    fake.series[(KAN, 'Water Level')] = (t_local, np.ones(t_local.size), None)
    hilltop.cache_record(src, '423', rows['423'], m, tmp_path, start=t_local[0] - NZST, end=t_local[-1] - NZST,
                         now='2026-02-01T00:00')  # fmt: skip
    adapter = hilltop.HilltopAdapter(src, SERIES, cache_dir=tmp_path)
    t, _v, _q = adapter.record('stage', '423', start='2025-12-31T18:00', end='2025-12-31T19:00')
    assert t.size == 13 and str(t[0]).startswith('2025-12-31T18:00') and str(t[-1]).startswith('2025-12-31T19:00')
    with pytest.raises(ValueError, match='no cache_dir'):
        hilltop.HilltopAdapter(src, SERIES).record('stage', '423')


def test_a_site_factor_corrects_one_site_in_fetch_and_in_record(src, fake, tmp_path):
    # MDC's Doctors Creek serves L/s under m3/sec: a per-site factor, after the unit table, in both paths
    series = {'flow': dict(SERIES['flow'], site_factors={'423': 0.001}), 'stage': SERIES['stage']}
    adapter = hilltop.HilltopAdapter(src, series, cache_dir=tmp_path)
    adapter.stations('flow')
    t_local = five_min_local('2026-01-01T12:00', '2026-01-01T12:30')
    fake.series[(KAN, 'Flow')] = (t_local, np.full(t_local.size, 115.0), None)
    fake.series[('Hikuwai River at Willowflat', 'Flow')] = (t_local, np.full(t_local.size, 115.0), None)
    _t, v, _q = adapter.fetch('flow', '423', t_local[0] - NZST, t_local[-1] - NZST)
    assert v.tolist() == pytest.approx([0.115] * t_local.size)
    _t, v, _q = adapter.fetch('flow', '128', t_local[0] - NZST, t_local[-1] - NZST)
    assert v.tolist() == [115.0] * t_local.size  # other sites untouched
    rows, _ = src.sites('Flow')
    m = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    hilltop.cache_record(src, '423', rows['423'], m, tmp_path, start=t_local[0] - NZST, end=t_local[-1] - NZST,
                         now='2026-02-01T00:00')  # fmt: skip
    _t, raw, _q = hilltop.read_record(tmp_path, src.server, 'Flow', '423')
    assert raw.tolist() == [115.0] * t_local.size  # the cache holds values as served (times the unit table's factor)
    _t, v, _q = adapter.record('flow', '423')
    assert v.tolist() == pytest.approx([0.115] * t_local.size)


def test_a_site_factor_must_be_positive_and_name_a_listed_site(src):
    for bad in (0, -1, float('nan'), 'x', float('inf')):
        with pytest.raises(ValueError, match='positive finite'):
            hilltop.HilltopAdapter(src, {'flow': dict(SERIES['flow'], site_factors={'423': bad})})
    # a factor for a SiteID the SiteList does not list: the run carries on (code review mdc-gaps-code-1, finding 2),
    # and the problem is reported for `check` to refuse and `update` to alarm on
    adapter = hilltop.HilltopAdapter(src, {'flow': dict(SERIES['flow'], site_factors={'4231': 0.001, '423': 0.5})})
    assert sorted(adapter.stations('flow')) == ['128', '423']
    assert adapter.config_problems('flow') == [
        "series 'flow': site_factors for SiteID '4231', which the 'Flow' SiteList does not list with coordinates"]
    fresh = hilltop.HilltopAdapter(src, {'flow': dict(SERIES['flow'], site_factors={'4231': 0.001})})
    assert len(fresh.config_problems('flow')) == 1  # asks the SiteList itself when stations() has not run


# --- 0.12.1 -------------------------------------------------------------------------------------------------------


def test_gwrc_labels_flow_m3_per_sec_with_a_superscript(src, fake):
    # GWRC serves flow under 'm³/sec' (2026-12-09 survey), which 0.12.0 refused at every site
    fake.measurement_list = fake.measurement_list.replace('<Units>cumecs</Units>', '<Units>m³/sec</Units>')
    adapter = hilltop.HilltopAdapter(src, {'flow': dict(SERIES['flow'], units='m³/sec')})
    adapter.stations('flow')
    assert adapter.check('flow', ['423']) == {}
    assert src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')['factor'] == 1.0


def test_a_series_can_exclude_a_site_its_other_series_keep(src):
    # GWRC's lake sites carry a rain gauge (wanted) and a lake level (not a river's stage): one series leaves the
    # site out, the others keep it
    series = {'flow': SERIES['flow'], 'stage': dict(SERIES['stage'], excluded=('128',))}
    adapter = hilltop.HilltopAdapter(src, series)
    assert sorted(adapter.stations('stage')) == ['423']
    assert sorted(adapter.stations('flow')) == ['128', '423']
    assert sorted(adapter._rows['stage']) == ['423']  # what `record`, `cache` and `check` read
    assert adapter.config_problems('stage') == []
    assert hilltop.site_excluded(series['stage'], 'stage') == frozenset({'128'})
    assert hilltop.site_excluded(series['flow'], 'flow') == frozenset()


def test_an_exclusion_must_be_a_list_and_name_a_listed_site(src):
    with pytest.raises(TypeError, match='needs a list or tuple'):
        hilltop.HilltopAdapter(src, {'stage': dict(SERIES['stage'], excluded='128')})
    adapter = hilltop.HilltopAdapter(src, {'stage': dict(SERIES['stage'], excluded=('128', '999'))})
    assert sorted(adapter.stations('stage')) == ['423']
    assert adapter.config_problems('stage') == [
        "series 'stage': excluded SiteID '999', which the 'Water Level' SiteList does not list with coordinates"]


def test_a_failed_measurement_list_leaves_that_site_unchecked_not_refused(src, monkeypatch, caplog):
    # hilltop-py raises ValueError on an empty answer (GWRC, 2026-12-08); 0.12.0's check caught only SiteRefused, so
    # one failure skipped the whole series' daily check (review gwrc-plan-1, finding 5). 0.12.1 then refused the site,
    # which alarmed and dropped it from the deep run on every flaky request (review gwrc-gate-code-1, finding 9): a
    # failed request says nothing about the site, so 0.12.2 leaves it in the run, unchecked, and logs it once
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    real = src.ht.get_measurement_list

    def flaky(site, *a, **kw):
        if site == KAN:
            msg = 'No results returned from URL request'
            raise ValueError(msg)
        return real(site, *a, **kw)

    monkeypatch.setattr(src.ht, 'get_measurement_list', flaky)
    assert adapter.check('flow', ['423', '128']) == {}
    assert adapter.unchecked['flow'] == ['423']
    assert "flow: 1 site(s) not checked (the MeasurementList request failed): ['423']" in caplog.text
    src.max_consecutive_failures = 2  # a success between two failures resets the run of failures
    assert adapter.check('flow', ['423', '128', '128', '128', '423']) == {}
    assert adapter.unchecked['flow'] == ['423', '423']


def test_a_refusal_resets_the_run_of_failed_requests(src, fake, monkeypatch):
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    src.max_consecutive_failures = 2
    calls = []
    real = src.ht.get_measurement_list

    def pattern(site, *a, **kw):  # fail, refuse (no Flow: SiteRefused), fail, then good: never two failures in a row
        calls.append(site)
        if len(calls) in (1, 3):
            msg = 'No results returned from URL request'
            raise ValueError(msg)
        return real(site, *a, **kw)

    full = fake.measurement_list
    no_flow = full.replace('<RequestAs>Flow</RequestAs>', '<RequestAs>Flowx</RequestAs>').replace(
        'Name="Flow"', 'Name="Flowx"')  # fmt: skip

    def pattern_with_refusal(site, *a, **kw):
        fake.measurement_list = no_flow if len(calls) == 1 else full
        try:
            return pattern(site, *a, **kw)
        finally:
            fake.measurement_list = full

    monkeypatch.setattr(src.ht, 'get_measurement_list', pattern_with_refusal)
    refused = adapter.check('flow', ['423', '128', '423', '128', '128'])  # 2 of 5 failed: under half
    assert list(refused) == ['128'] and "no measurement 'Flow'" in refused['128']
    assert adapter.unchecked['flow'] == ['423', '423']


def test_a_run_of_failures_stops_the_check_before_half_the_sites_fail(src, monkeypatch):
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    src.max_consecutive_failures = 2
    real = src.ht.get_measurement_list
    calls = []

    def first_two_fail(site, *a, **kw):
        calls.append(site)
        if len(calls) <= 2:
            msg = 'No results returned from URL request'
            raise ValueError(msg)
        return real(site, *a, **kw)

    monkeypatch.setattr(src.ht, 'get_measurement_list', first_two_fail)
    with pytest.raises(ValueError, match='No results returned'):  # 2 of 6: under half, but two in a row
        adapter.check('flow', ['423', '128', '423', '128', '423', '128'])


def test_most_sites_failing_stops_the_check(src, monkeypatch):
    # a server failing half the requests is not checked site by site (one skipped check), even without a long run
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    real = src.ht.get_measurement_list
    calls = []

    def every_other(site, *a, **kw):
        calls.append(site)
        if len(calls) % 2:
            msg = 'No results returned from URL request'
            raise ValueError(msg)
        return real(site, *a, **kw)

    monkeypatch.setattr(src.ht, 'get_measurement_list', every_other)
    with pytest.raises(ValueError, match='No results returned'):
        adapter.check('flow', ['423', '128', '423', '128', '423'])


def test_a_site_name_lookup_error_is_not_read_as_a_failed_request(src):
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    with pytest.raises(KeyError):  # a toolkit or config bug, not the server's
        adapter.check('flow', ['not-a-listed-site'])


def test_a_shared_siteid_at_an_excluded_site_does_not_stop_the_series(src, fake):
    fake.sitelist = _sitelist(('A', '1', -38.1), ('C', '7', -38.3), ('D', '7', -38.4))
    series = {'stage': dict(SERIES['stage'], excluded=('7',))}
    adapter = hilltop.HilltopAdapter(src, series, usable=lambda _sid, _row: True)
    assert sorted(adapter.stations('stage')) == ['1']  # SiteID 7 is shared, but excluded here: skipped, not raised


def test_excluded_siteids_are_compared_as_text(src):
    adapter = hilltop.HilltopAdapter(src, {'stage': dict(SERIES['stage'], excluded=(128,))})
    assert sorted(adapter.stations('stage')) == ['423']


EMPTY_ML = '<?xml version="1.0" ?><HilltopServer><Agency>T</Agency></HilltopServer>'


def test_an_empty_measurement_list_is_a_failed_request_not_a_refusal(src, fake, monkeypatch):
    # 0.12.2: GWRC's server answered whole bursts of MeasurementList requests with an empty list (2026-12-09), which
    # 0.12.1 read as "no measurement 'Rainfall'": a refusal, alarmed per site on the daily check. A site the SiteList
    # just listed under the measurement never has an empty list, so it is a failed request: the site stays unchecked
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    full = fake.measurement_list
    fake.measurement_list = EMPTY_ML
    with pytest.raises(FetchError, match='empty MeasurementList'):
        src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    fake.measurement_list = full
    real = src.ht.get_measurement_list
    empty_once = []

    def first_empty(site, *a, **kw):  # the first request answers with an empty list, the others in full
        if not empty_once:
            empty_once.append(site)
            fake.measurement_list = EMPTY_ML
            try:
                return real(site, *a, **kw)
            finally:
                fake.measurement_list = full
        return real(site, *a, **kw)

    monkeypatch.setattr(src.ht, 'get_measurement_list', first_empty)
    assert adapter.check('flow', ['423', '128', '128']) == {} and adapter.unchecked['flow'] == ['423']
    monkeypatch.setattr(src.ht, 'get_measurement_list', real)
    fake.measurement_list = EMPTY_ML
    src.max_consecutive_failures = 2
    with pytest.raises(FetchError):  # a burst of them stops the check (one skipped check), not an alarm per site
        adapter.check('flow', ['423', '128'])


def test_a_list_without_the_measurement_is_still_a_refusal(src, fake):
    fake.measurement_list = fake.measurement_list.replace('<RequestAs>Flow</RequestAs>', '<RequestAs>Flowx</RequestAs>')
    fake.measurement_list = fake.measurement_list.replace('Name="Flow"', 'Name="Flowx"')
    with pytest.raises(SiteRefused, match="no measurement 'Flow'"):
        src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')


def test_a_run_of_failed_measurement_lists_still_raises(src, monkeypatch):
    # a server failing mid-check is one skipped check (the runner's warning), not an alarm per site
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    src.max_consecutive_failures = 2

    def down(*_a, **_kw):
        msg = 'No results returned from URL request'
        raise ValueError(msg)

    monkeypatch.setattr(src.ht, 'get_measurement_list', down)
    with pytest.raises(ValueError, match='No results returned'):
        adapter.check('flow', ['423', '128'])


def test_a_site_with_neither_siteid_nor_coordinates_is_not_a_siteid_problem(src, fake):
    # MDC's 231 such entries were logged as SiteID warnings on every run; they join the no-coordinates summary
    fake.sitelist = _sitelist(('A', '1', -38.1), ('B', None, None))
    rows, no_coords, problems = src.site_rows('Water Level')
    assert list(rows) == ['1'] and no_coords == ['B'] and problems == []
    fake.sitelist = _sitelist(('A', '1', -38.1), ('B', None, -38.2))  # with coordinates it is still a problem
    assert [p['site_id'] for p in src.site_rows('Water Level')[2]] == [None]

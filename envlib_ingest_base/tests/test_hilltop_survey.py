"""hilltop_survey: what a server logs, per measurement, from a fake server with three sites."""

# ruff: noqa: S314 - the XML parsed here is the test's own fake replies

import json
import urllib.parse
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import pytest
import requests
from hilltoppy import mountain_top, web_service
from hilltoppy import utils as hilltop_utils

from envlib_ingest_base import hilltop, hilltop_survey
from envlib_ingest_base.tests.test_hilltop import _getdata_xml

AS_OF = '2026-12-01T00:00:00'


def _sitelist(sites, authority=None):
    authority = authority or {}
    body = ''.join(
        f'<Site Name="{n}"><Latitude>-38.5</Latitude><Longitude>177.9</Longitude><SiteID>{sid}</SiteID>'
        + (f'<DataLicense>{lic}</DataLicense>' if lic else '')
        + (f'<RecordingAuthority1>{authority[n]}</RecordingAuthority1>' if n in authority else '') + '</Site>'
        for n, sid, lic in sites
    )  # fmt: skip
    return f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>'


def _ds(site, name, datatype, interp, frm, to, measurements, tstype='StdSeries'):
    ms = ''.join(f'<Measurement Name="{m}"><Item>1</Item><RequestAs>{m}</RequestAs><Units>{u}</Units></Measurement>'
                 for m, u in measurements)  # fmt: skip
    return (f'<DataSource Name="{name}" Site="{site}"><NumItems>1</NumItems><TSType>{tstype}</TSType>'
            f'<DataType>{datatype}</DataType><Interpolation>{interp}</Interpolation><From>{frm}</From><To>{to}</To>'
            f'{ms}</DataSource>')  # fmt: skip


class FakeServer:
    def __init__(self):
        self.sites = [('Alpha', '1', 'CC BY 4.0'), ('Bravo', '2', None), ('Charlie', '3', 'CC BY 4.0')]
        recent, old = '2026-11-30T23:00:00', '2019-05-01T00:00:00'
        self.ml = {
            'Alpha': [_ds('Alpha', 'Water Level', 'SimpleTimeSeries', 'Instant', '1990-01-01T00:00:00', recent,
                          [('Water Level', 'm'), ('Flow', 'cumecs')]),
                      _ds('Alpha', 'Rainfall', 'SimpleTimeSeries', 'Incremental', '2005-01-01T00:00:00', recent,
                          [('Rainfall', 'mm')])],
            'Bravo': [_ds('Bravo', 'Water Level', 'SimpleTimeSeries', 'Instant', '1975-01-01T00:00:00', old,
                          [('Water Level', 'm')]),
                      _ds('Bravo', 'WQ Sample', 'WQData', 'Discrete', '2000-01-01T00:00:00', recent,
                          [('E.Coli', 'MPN/100ml')])],
            'Charlie': [_ds('Charlie', 'Rainfall', 'SimpleTimeSeries', 'Incremental', '2018-01-01T00:00:00', recent,
                            [('Rainfall', 'mm')])],
        }  # fmt: skip
        self.step = {('Alpha', 'Water Level'): 300, ('Alpha', 'Flow'): 300, ('Alpha', 'Rainfall'): 60,
                     ('Charlie', 'Rainfall'): 600}  # fmt: skip
        # what a SiteList with Measurement= answers, as a real server does: the sites carrying it
        self.serves = {'Water Level': {'Alpha', 'Bravo'}, 'Flow': {'Alpha'}, 'Rainfall': {'Alpha', 'Charlie'},
                       'E.Coli': {'Bravo'}}  # fmt: skip
        self.authority = {'Alpha': 'GDC', 'Charlie': 'NIWA'}
        self.requests = []
        self.fail_ml = set()
        self.empty_ml = set()  # sites answering with a datasource hilltop-py cannot read (MDC's water meters)
        self.no_data = set()
        self.override = {}  # (site, measurement) -> fn(a, b) -> (local stamps, values), as served

    def __call__(self, url, timeout=60, **kwargs):  # noqa: ARG002 - hilltop-py's signature
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        self.requests.append(q)
        if q['Request'] == 'SiteList':
            m = q.get('Measurement')
            sites = [s for s in self.sites if m is None or s[0] in self.serves.get(m, set())]
            return ET.fromstring(_sitelist(sites, self.authority))
        if q['Request'] == 'MeasurementList':
            if q['Site'] in self.fail_ml:
                return ET.fromstring('<HilltopServer><Error>boom</Error></HilltopServer>')
            if q['Site'] in self.empty_ml:
                return ET.fromstring(f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency><DataSource '
                                     f'Name="Meter Reading" Site="{q["Site"]}"><NoData /></DataSource></HilltopServer>')
            body = ''.join(self.ml[q['Site']])
            return ET.fromstring(f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>')
        a, b = (np.datetime64(x, 's') for x in q['TimeInterval'].split('/'))
        if (q['Site'], q['Measurement']) in self.no_data:
            return ET.fromstring('<HilltopServer><Error>No data from  1-Dec-2026 09:30:00 to  1-Dec-2026 12:00:00'
                                 '</Error></HilltopServer>')  # fmt: skip
        if (q['Site'], q['Measurement']) in self.override:
            t, v = self.override[(q['Site'], q['Measurement'])](a, b)
            return ET.fromstring(_getdata_xml(q['Site'], 1, t, v).encode())
        step = self.step[(q['Site'], q['Measurement'])]
        t = np.arange(a, b + np.timedelta64(1, 's'), np.timedelta64(step, 's'))
        return ET.fromstring(_getdata_xml(q['Site'], 1, t, np.ones(t.size)).encode())


def _survey_loop_lists(server):
    """The sites the survey's own loop asked a whole MeasurementList for. Since 0.12.0 the loop reads them through
    web_service (which raises on a server error) instead of the Hilltop class's cache, so a sampled site's first
    GetData asks again through hilltop-py's own check, with ``Measurement=``: those are not the loop's."""
    return [q['Site'] for q in server.requests if q['Request'] == 'MeasurementList' and 'Measurement' not in q]


@pytest.fixture
def server(monkeypatch):
    f = FakeServer()
    monkeypatch.setattr(web_service, 'get_hilltop_xml', f)
    monkeypatch.setattr(mountain_top, 'get_hilltop_xml', f)
    return f


def test_survey_counts_sites_activity_licences_and_intervals(server, tmp_path):  # noqa: ARG001 - installs the fake
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    ms = sv['measurements']
    assert sv['n_sites'] == 3
    wl = ms['Water Level']
    assert (wl['sites'], wl['active'], wl['continuous']) == (2, 1, True)  # Bravo's ended in 2019
    assert wl['licences'] == {'CC BY 4.0': 1, '(none)': 1}
    assert wl['first'].startswith('1975')
    assert wl['sampled_intervals_s'] == {'Alpha': 300.0}  # only active sites are sampled
    assert ms['Rainfall']['sampled_intervals_s'] == {'Alpha': 60.0, 'Charlie': 600.0}
    assert ms['Flow']['units'] == {'cumecs': 1}
    ecoli = ms['E.Coli']
    assert ecoli['continuous'] is False and ecoli['sampled_intervals_s'] == {}  # never sampled
    md = hilltop_survey.to_markdown(sv)
    assert '| Rainfall | 2 | 2 |' in md and 'E.Coli' not in md.split('## Other')[0]


def test_survey_lists_every_type_a_server_names(server, tmp_path):
    # until 0.17.0 (hilltop-py 2.4.1) a type nobody had listed was missing from the survey, not even counted
    recent, start = '2026-11-30T23:00:00', '2010-01-01T00:00:00'
    server.ml['Alpha'] += [
        _ds('Alpha', name, datatype, interp, start, recent, [(name, 'x')], tstype=tstype)
        for name, datatype, interp, tstype in [
            ('Tips', 'Rain6', 'Incremental', 'StdSeries'), ('Wind Direction', 'WindDirection', 'Instant', 'StdSeries'),
            ('New', 'Not Seen Yet', 'Instant', 'StdSeries'), ('Hourly Wind', 'WindDirection', 'Histogram', 'StdSeries'),
            ('Lab', 'WQData', 'Instant', 'StdSeries'), ('Sample', 'WQSample', 'Instant', 'StdSeries'),
            ('Gauging', 'GaugingResults', 'Instant', 'StdSeries'),
            ('Meter', 'MeterReading', 'Incremental', 'StdSeries'),
            ('Check', 'SimpleTimeSeries', 'Instant', 'CheckSeries'),
            ('Quality', 'SimpleTimeSeries', 'Instant', 'StdQualSeries'),
            ('Check Quality', 'SimpleTimeSeries', 'Instant', 'CheckQualSeries')]
    ]  # fmt: skip
    server.step |= {('Alpha', m): 300 for m in ('Tips', 'Wind Direction', 'New')}
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    ms = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)['measurements']
    assert [m for m in ('Tips', 'Wind Direction', 'New') if ms[m]['continuous'] and ms[m]['sampled_intervals_s']] == [
        'Tips', 'Wind Direction', 'New']
    others = ('Hourly Wind', 'Lab', 'Sample', 'Gauging', 'Meter', 'Check', 'Quality', 'Check Quality')
    assert [(m, ms[m]['sites'], ms[m]['continuous']) for m in others] == [(m, 1, False) for m in others]


def test_survey_resumes_without_refetching_stored_measurement_lists(server, tmp_path):
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.fail_ml = {'Bravo', 'Charlie'}
    first = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)  # 2 failures < the stop threshold
    assert first['unread_sites'] == ['Bravo', 'Charlie']
    assert '2 sites have no MeasurementList yet' in hilltop_survey.to_markdown(first)
    stored = json.loads((tmp_path / 'measurement-lists.json').read_text())
    assert set(stored) == {'Alpha'}  # a failed site is not recorded as having no measurements
    server.fail_ml = set()
    server.requests.clear()
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    asked = _survey_loop_lists(server)
    assert sorted(asked) == ['Bravo', 'Charlie']
    assert sv['measurements']['Water Level']['sites'] == 2
    assert sv['unread_sites'] == []


def test_a_run_of_failures_stops_the_survey_and_keeps_what_it_has(server, tmp_path, monkeypatch):
    monkeypatch.setattr(hilltop_survey, 'STOP_AFTER_FAILURES', 2)
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.fail_ml = {'Bravo', 'Charlie'}
    with pytest.raises(RuntimeError, match='2 sites failed in a row'):
        hilltop_survey.survey(src, tmp_path, as_of=AS_OF)
    assert set(json.loads((tmp_path / 'measurement-lists.json').read_text())) == {'Alpha'}


def test_an_empty_sample_window_is_no_data_not_an_error(server, tmp_path):
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.no_data = {('Charlie', 'Rainfall')}
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    assert sv['measurements']['Rainfall']['sampled_intervals_s'] == {'Alpha': 60.0, 'Charlie': None}


def test_named_measurements_survey_only_their_sites(server, tmp_path):
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2, measurements=['Rainfall'])
    asked = sorted(_survey_loop_lists(server))
    assert asked == ['Alpha', 'Charlie']  # Bravo serves no rainfall: no MeasurementList
    assert sv['n_sites'] == 2 and sv['site_measurements'] == ['Rainfall']
    assert sv['measurements']['Rainfall']['sites'] == 2
    assert sv['measurements']['Water Level']['sites'] == 1  # another measurement, counted at Alpha only
    assert 'E.Coli' not in sv['measurements']
    assert 'Only the sites serving Rainfall were surveyed' in hilltop_survey.to_markdown(sv)


def test_several_named_measurements_take_the_union_of_their_sites(server, tmp_path):  # noqa: ARG001 - installs the fake
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2, measurements=['Flow', 'E.Coli'])
    assert sv['n_sites'] == 2  # Alpha (Flow) and Bravo (E.Coli)
    assert sv['measurements']['Water Level']['sites'] == 2


def test_lists_stored_for_other_sites_are_not_counted(server, tmp_path):  # noqa: ARG001 - installs the fake
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)  # every site's list is stored
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2, measurements=['Rainfall'])
    assert sv['measurements']['Water Level']['sites'] == 1  # Bravo's stored list is left out
    assert 'E.Coli' not in sv['measurements']


def test_recording_authorities_are_counted(server, tmp_path):  # noqa: ARG001 - installs the fake
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    assert sv['measurements']['Rainfall']['authorities'] == {'GDC': 1, 'NIWA': 1}
    assert sv['measurements']['Water Level']['authorities'] == {'GDC': 1, '(none)': 1}
    assert '| GDC (1), NIWA (1) |' in hilltop_survey.to_markdown(sv)


def test_cli_passes_repeated_measurements(server, tmp_path, monkeypatch):  # noqa: ARG001 - installs the fake
    seen = {}
    real = hilltop_survey.survey

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(hilltop_survey, 'survey', spy)
    hilltop_survey.main(['--base-url', 'http://hilltop.example/', '--hts', 'data.hts', '--out', str(tmp_path),
                         '--measurement', 'Flow', '--measurement', 'Rainfall', '--pause', '0'])  # fmt: skip
    assert seen['measurements'] == ['Flow', 'Rainfall']


# --- 0.12.0: the stop rule, the samples' lag and event share, the clock ------------------------------------------


def test_an_empty_measurement_list_is_unconfirmed_not_a_failure(server, tmp_path, monkeypatch):
    # MDC's water meters answer with a datasource hilltop-py cannot read: the survey went on past them, and a server
    # error still counts (the run of 2 errors below stops it)
    monkeypatch.setattr(hilltop_survey, 'STOP_AFTER_FAILURES', 2)
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.empty_ml = {'Bravo', 'Charlie'}
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    assert sv['unconfirmed_sites'] == ['Bravo', 'Charlie'] and sv['unread_sites'] == []
    assert set(json.loads((tmp_path / 'measurement-lists.json').read_text())) == {'Alpha'}  # not stored
    assert '2 sites answered with an empty MeasurementList' in hilltop_survey.to_markdown(sv)
    server.empty_ml, server.fail_ml = set(), {'Bravo', 'Charlie'}
    with pytest.raises(RuntimeError, match='2 sites failed in a row'):
        hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)


def test_an_empty_list_neither_counts_nor_resets_the_stop(server, tmp_path, monkeypatch):
    # errors with an empty answer between them still stop the survey (code review mdc-gaps-code-1, finding 9)
    monkeypatch.setattr(hilltop_survey, 'STOP_AFTER_FAILURES', 2)
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.fail_ml, server.empty_ml = {'Alpha', 'Charlie'}, {'Bravo'}
    with pytest.raises(RuntimeError, match='2 sites failed in a row'):
        hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)


class _Resp:
    def __init__(self, status, content):
        self.status_code, self.content = status, content

    def raise_for_status(self):
        if self.status_code >= 400:
            msg = f'{self.status_code} Server Error'
            raise requests.HTTPError(msg)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_an_http_error_page_counts_as_a_failure(tmp_path, monkeypatch):
    # hilltop-py never checks the status: an HTML 503 page parsed as an empty list and the survey ran through every
    # site; the survey's own hook now raises on it (code review mdc-gaps-code-1, finding 9)
    sitelist = _sitelist([(n, str(i), None) for i, n in enumerate(('A', 'B', 'C', 'D'))]).encode()

    def get(url, hooks=None, **_kw):  # requests.get, as hilltop-py calls it (with timeout=)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        resp = _Resp(200, sitelist) if q['Request'] == 'SiteList' else _Resp(503, b'<html><body>Busy</body></html>')
        for h in (hooks or {}).get('response', []):
            h(resp)
        return resp

    monkeypatch.setattr(hilltop_utils.requests, 'get', get)
    monkeypatch.setattr(hilltop_utils, 'sleep', lambda _s: None)  # hilltop-py retries a failed request 3 times
    monkeypatch.setattr(hilltop_survey, 'STOP_AFTER_FAILURES', 2)
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    with pytest.raises(RuntimeError, match='2 sites failed in a row'):
        hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)


def test_a_resumed_survey_reports_no_lag_for_lists_from_an_earlier_run(server, tmp_path):  # noqa: ARG001
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    first = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    assert first['measurements']['Water Level']['newest_lag_min'] == {'Alpha': 780.0}
    again = hilltop_survey.survey(src, tmp_path, as_of='2026-12-04T00:00:00', sample_hours=2)
    assert again['measurements']['Water Level']['newest_lag_min'] == {}  # not the store's age (code review)


def _tips(a, b):
    """Hourly heartbeats and 0.5 mm tips at arbitrary seconds, as MDC serves them (irregular: tips at a fixed spacing
    would make that spacing the modal one)."""
    hb = np.arange(a, b + np.timedelta64(1, 's'), np.timedelta64(3600, 's'))
    tips = a + np.array([1207, 1490, 1911, 2604, 2650, 3333, 4100, 4561]).astype('timedelta64[s]')
    t = np.sort(np.concatenate([hb, tips[tips <= b]]))
    return t, np.where(np.isin(t, tips), 0.5, 0.0)


def _n10(a, b):
    """How many 10-min stamps np.arange(a, b, 10 min) gives."""
    return int(np.ceil((b - a) / np.timedelta64(600, 's')))


def test_samples_report_the_lag_and_whether_rain_logs_tips(server, tmp_path):
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    server.override[('Charlie', 'Rainfall')] = _tips
    server.override[('Alpha', 'Rainfall')] = lambda a, b: (np.arange(a, b, np.timedelta64(600, 's')),
                                                           np.tile([0.2, 0.0], 6)[: _n10(a, b)])  # fmt: skip
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    rain = sv['measurements']['Rainfall']
    assert rain['sampled_event_share']['Charlie'] > hilltop_survey.EVENT_SHARE_FLAG
    assert rain['sampled_event_share']['Alpha'] == 0.0
    assert 'sampled_event_share' not in sv['measurements']['Water Level']  # an Instant measurement is not judged
    # the newest stamp, 23:00 NZST, against now on the server's clock (12:00 NZST on 1 December)
    assert sv['measurements']['Water Level']['newest_lag_min'] == {'Alpha': 780.0}
    md = hilltop_survey.to_markdown(sv)
    assert '| 780 min | yes (' in md
    server.override[('Charlie', 'Rainfall')] = lambda a, b: (np.arange(a, b, np.timedelta64(600, 's')),
                                                             np.zeros(_n10(a, b)))  # fmt: skip
    server.override[('Alpha', 'Rainfall')] = server.override[('Charlie', 'Rainfall')]
    dry = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    assert dry['measurements']['Rainfall']['sampled_event_share'] == {'Alpha': None, 'Charlie': None}
    assert 'cannot judge (dry samples)' in hilltop_survey.to_markdown(dry)


def test_nz_daylight_saving_changes():
    got = hilltop_survey.nz_dst_changes(pd.Timestamp('2026-12-01T12:00'))
    assert got == [('start', pd.Timestamp('2026-09-27T02:00')), ('end', pd.Timestamp('2026-04-05T02:00'))]
    got = hilltop_survey.nz_dst_changes(pd.Timestamp('2027-05-01T12:00'))
    assert got == [('end', pd.Timestamp('2027-04-04T02:00')), ('start', pd.Timestamp('2026-09-27T02:00'))]


def _dst_server(a, b):
    """A server on daylight time: its 5-min stamps skip 02:00-03:00 on 27 September and serve 02:00-03:00 twice on 5
    April (local stamps, as served)."""
    t = np.arange(a, b + np.timedelta64(1, 's'), np.timedelta64(300, 's'))
    skip = (np.datetime64('2026-09-27T02:00', 's'), np.datetime64('2026-09-27T03:00', 's'))
    t = t[(t < skip[0]) | (t >= skip[1])]
    rep = (np.datetime64('2026-04-05T02:00', 's'), np.datetime64('2026-04-05T03:00', 's'))
    again = t[(t >= rep[0]) & (t < rep[1])]
    if again.size:
        i = int(np.searchsorted(t, rep[1]))
        t = np.concatenate([t[:i], again, t[i:]])
    return t, np.ones(t.size)


def test_the_clock_check_tells_a_fixed_offset_from_daylight_time(server, tmp_path):
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    sv = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)
    clock = sv['clock']
    assert (clock['verdict'], clock['site'], clock['measurement']) == ('fixed offset', 'Alpha', 'Water Level')
    assert [w['verdict'] for w in clock['windows']] == ['continuous', 'continuous']
    assert '**fixed offset**' in hilltop_survey.to_markdown(sv)
    server.override[('Alpha', 'Water Level')] = _dst_server
    clock = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)['clock']
    assert clock['verdict'] == 'check the windows'  # for a person to read: never 'fixed offset'
    assert [w['verdict'] for w in clock['windows']] == ['hole', 'repeat']

    def outage(a, b):  # a fixed-offset server with a 2-h outage on the April change night only
        t = np.arange(a, b + np.timedelta64(1, 's'), np.timedelta64(300, 's'))
        t = t[(t < np.datetime64('2026-04-05T01:00', 's')) | (t >= np.datetime64('2026-04-05T03:00', 's'))]
        return t, np.ones(t.size)

    server.override[('Alpha', 'Water Level')] = outage
    clock = hilltop_survey.survey(src, tmp_path, as_of=AS_OF, sample_hours=2)['clock']
    assert clock['verdict'] == 'check the windows'  # not 'follows daylight saving' (code review mdc-gaps-code-1)
    assert [w['verdict'] for w in clock['windows']] == ['continuous', 'hole']
    other = hilltop.HilltopSource('http://hilltop.example/', 'data.hts', utc_offset='+10:00')
    assert hilltop_survey.survey(other, tmp_path, as_of=AS_OF, sample_hours=2)['clock']['verdict'] == 'not testable'


def test_the_clock_check_moves_on_from_a_measurement_with_no_fine_samples(server):  # noqa: ARG001 - the fake
    # GWRC (2026-12-09): the Instant measurement with the most active sites was a derived daily mean, sampled at no
    # fine interval, so 0.12.0 stopped at it and reported 'not testable'
    src = hilltop.HilltopSource('http://hilltop.example/', 'data.hts')
    agg = {'Daily mean flow': {'interpolation': {'Instant': 3}, 'active': ['Alpha', 'Bravo', 'Charlie']},
           'Water Level': {'interpolation': {'Instant': 1}, 'active': ['Alpha']}}  # fmt: skip
    out = {'Daily mean flow': {'sampled_intervals_s': {'Alpha': None, 'Bravo': 'error'}},
           'Water Level': {'sampled_intervals_s': {'Alpha': 300.0}}}  # fmt: skip
    clock = hilltop_survey.clock_check(src, agg, out, pd.Timestamp(AS_OF))
    assert (clock['verdict'], clock['measurement'], clock['site']) == ('fixed offset', 'Water Level', 'Alpha')

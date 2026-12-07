"""hilltop_survey: what a server logs, per measurement, from a fake server with three sites."""

# ruff: noqa: S314 - the XML parsed here is the test's own fake replies

import json
import urllib.parse
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from hilltoppy import mountain_top, web_service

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
        self.no_data = set()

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
            body = ''.join(self.ml[q['Site']])
            return ET.fromstring(f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>')
        a, b = (np.datetime64(x, 's') for x in q['TimeInterval'].split('/'))
        if (q['Site'], q['Measurement']) in self.no_data:
            return ET.fromstring('<HilltopServer><Error>No data from  1-Dec-2026 09:30:00 to  1-Dec-2026 12:00:00'
                                 '</Error></HilltopServer>')  # fmt: skip
        step = self.step[(q['Site'], q['Measurement'])]
        t = np.arange(a, b + np.timedelta64(1, 's'), np.timedelta64(step, 's'))
        return ET.fromstring(_getdata_xml(q['Site'], 1, t, np.ones(t.size)).encode())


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
    asked = [q['Site'] for q in server.requests if q['Request'] == 'MeasurementList']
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
    asked = sorted(q['Site'] for q in server.requests if q['Request'] == 'MeasurementList')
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

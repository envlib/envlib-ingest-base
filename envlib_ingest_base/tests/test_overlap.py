"""``hilltop_council overlap`` (0.13.0): a council's rain gauges against envlib's, so no station is published twice.
It replaces ``planning/*/rain_overlap.py`` (review wcrc-names-plan-1, finding 10)."""

import http.server
import threading
import types
import urllib.error

import pytest

from envlib_ingest_base import hilltop_council

BASE = 'https://api.example'


def _entry(owner, dsid, method='sensor_recording'):
    return {'dataset_id': dsid, 'metadata': {'owner': owner, 'method': method}}


def _feature(name, ref, lon, lat):
    return {'geometry': {'coordinates': [lon, lat]}, 'properties': {'label': name, 'station_ref': ref}}


def _fake_api(pages, locations):
    seen = []

    def get(url, headers):
        seen.append((url, dict(headers)))
        if '/locations' in url:
            return {'features': locations[url.split('/collections/')[1].split('/')[0]]}
        return pages[url]

    return get, seen


def test_the_stations_are_every_other_owners_sensor_recorded_hourly_rain():
    first = f'{BASE}/catalogue?variable=precipitation&frequency_interval=1h&limit=100'
    pages = {
        first: {'entries': [_entry('wcrc', 'own'), _entry('fenz', 'f1'), _entry('uc', 'wrf', 'simulation')],
                'links': [{'rel': 'next', 'href': f'{BASE}/catalogue?page=2'}]},
        f'{BASE}/catalogue?page=2': {'entries': [_entry('tdc', 't1')], 'links': []},
    }  # fmt: skip
    locations = {'f1': [_feature('Westport', 'W1', 171.6, -41.74)],
                 't1': [_feature('Longford', '193202', 172.4, -41.8)]}
    get, seen = _fake_api(pages, locations)
    got = hilltop_council.envlib_rain_stations(BASE, {'H': 'x'}, owners_excluded={'wcrc'}, label='commons', get=get)
    assert [(s['owner'], s['ref']) for s in got] == [('fenz', 'W1'), ('tdc', '193202')]
    assert all(h == {'H': 'x'} for _u, h in seen)
    assert not any('wrf' in u or '/own/' in u for u, _h in seen)  # neither the simulation nor the council's own
    pages[first]['links'] = [{'rel': 'next', 'href': 'https://elsewhere.example/catalogue?page=2'}]
    with pytest.raises(ValueError, match='another host'):
        hilltop_council.envlib_rain_stations(BASE, {}, owners_excluded={'wcrc'}, label='restricted', get=get)


def test_nearest_names_each_gauge_s_closest_station_and_lists_the_uncomparable_last():
    stations = [{'owner': 'esnz', 'name': 'Westport', 'ref': 'A', 'lon': 171.6119, 'lat': -41.7433},
                {'owner': 'fenz', 'name': 'Westport twin', 'ref': 'B', 'lon': 171.6119, 'lat': -41.7433},
                {'owner': 'esnz', 'name': 'Reefton', 'ref': 'C', 'lon': 171.86, 'lat': -42.12}]  # fmt: skip
    gauges = [{'site_id': '1', 'name': 'Reefton @ Township', 'lon': 171.861, 'lat': -42.1212},
              {'site_id': '2', 'name': 'Westport EWS', 'lon': 171.6119, 'lat': -41.7433},
              {'site_id': None, 'name': 'Nowhere', 'lon': None, 'lat': None}]  # fmt: skip
    rows = hilltop_council.nearest(gauges, stations)
    assert [r['name'] for r in rows] == ['Westport EWS', 'Reefton @ Township', 'Nowhere']
    assert rows[0]['nearest']['ref'] == 'A' and rows[0]['km'] == 0.0  # a tie goes to the first station given
    assert rows[1]['nearest']['ref'] == 'C' and 0.1 < rows[1]['km'] < 0.2
    assert rows[2]['nearest'] is None and rows[2]['km'] is None
    text = hilltop_council.overlap_text({'catalogues': ['commons'], 'near_km': 2.0,
                                         'rows': [dict(r, usable=True, authority=None) for r in rows]})  # fmt: skip
    assert 'ESNZ and MetService were NOT compared' in text and 'No coordinates (not compared): Nowhere' in text


def _overlap_config():
    meta = {'owner': 'wcrc'}
    return types.SimpleNamespace(DATASETS={'rain': {'metadata': meta}}, usable=lambda _s, _r: True, SERIES={
        'rain': {'measurement': 'Rainfall (raw)', 'variable': 'precipitation', 'units': 'mm'}})  # fmt: skip


def test_gauges_with_a_siteid_problem_are_named_not_dropped(monkeypatch):
    # review wcrc-names-code-1, finding 7: a gauge with no SiteID at an ESNZ station's location was left out unseen
    row = {'SiteName': 'No SiteID', 'lat': -41.7433, 'lon': 171.6119, 'RecordingAuthority1': None}
    rows = {'1': {'SiteName': 'Ok', 'lat': -42.0, 'lon': 171.0, 'RecordingAuthority1': 'WCRC'}}
    problems = [{'message': "site 'No SiteID' has no SiteID", 'site_id': None, 'rows': [row]}]
    monkeypatch.setattr(hilltop_council, 'source', lambda _c: types.SimpleNamespace(
        site_rows=lambda _name: (rows, [], problems)))  # fmt: skip
    station = {'owner': 'esnz', 'name': 'Westport', 'ref': 'W', 'lon': 171.6119, 'lat': -41.7433}
    monkeypatch.setattr(hilltop_council, 'envlib_rain_stations', lambda *_a, **_k: [station])
    result = hilltop_council.overlap(_overlap_config())
    named = {r['name']: r for r in result['rows']}
    assert named['No SiteID']['km'] == 0.0 and 'no SiteID' in named['No SiteID']['problem']
    assert 'SiteID problem' in hilltop_council.overlap_text(result)


def test_a_restricted_toml_must_name_an_https_url(monkeypatch, tmp_path):
    # the access headers must never travel in clear (review wcrc-names-code-1, finding 7)
    toml = tmp_path / 'r.toml'
    toml.write_text('[access]\nurl = "http://api.example"\nclient_id = "i"\nclient_secret = "s"\n')
    called = []
    monkeypatch.setattr(hilltop_council, 'envlib_rain_stations', lambda *a, **_k: called.append(a) or [])
    with pytest.raises(ValueError, match='https'):
        hilltop_council.overlap(_overlap_config(), restricted_toml=toml)
    assert called == []  # refused before any request


def test_the_command_needs_a_choice_of_catalogues():
    with pytest.raises(SystemExit):
        hilltop_council.main(['overlap', '--config', 'no-such-config.py'])


def test_no_request_follows_a_redirect():
    # the restricted API's access headers must never reach another host (urllib re-sends custom headers on a redirect)
    got = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(self.headers.get('CF-Access-Client-Secret'))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{}')

        def log_message(self, *_a):
            pass

    target = http.server.HTTPServer(('127.0.0.1', 0), Target)

    class Redirect(Target):
        def do_GET(self):
            self.send_response(302)
            self.send_header('Location', f'http://127.0.0.1:{target.server_port}/x')
            self.end_headers()

    origin = http.server.HTTPServer(('127.0.0.1', 0), Redirect)
    for s in (target, origin):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.HTTPError):
            hilltop_council._api_get(f'http://127.0.0.1:{origin.server_port}/catalogue',
                                     {'CF-Access-Client-Secret': 's'})  # fmt: skip
        assert got == []
    finally:
        for s in (target, origin):
            s.shutdown()
            s.server_close()

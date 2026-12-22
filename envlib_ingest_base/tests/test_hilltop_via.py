"""The route for every Hilltop request (``ENVLIB_HILLTOP_VIA``, 0.16.0; plan and reviews nz-exit-plan-1, -code-1).

Two levels. ``requests.get`` faked: the fake records each call's keyword arguments and serves ``FakeHilltop``'s answers
(recorded GDC lists, a synthetic series), so every request hilltop-py makes is seen with what it carried. And on the
wire: a local HTTP proxy that serves the same answers to absolute-URI requests, a base URL under ``.invalid``, and a
guard on name lookups, so a request that skipped the proxy is caught rather than reaching a host.
"""

import http.server
import logging
import socket
import threading
import types
import urllib.parse
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import requests
from hilltoppy import utils as hilltop_utils

from envlib_ingest_base import hilltop, hilltop_council, hilltop_survey
from envlib_ingest_base.hilltop import VIA_ENV, HilltopSource, ViaUnreachable
from envlib_ingest_base.tests import conftest
from envlib_ingest_base.tests.test_hilltop import KAN, NZST, SERIES, FakeHilltop, five_min_local

VIA = 'http://nz-exit_gluetun:8888'
ROUTE = {'http': VIA, 'https': VIA}
PROXY_VARS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'all_proxy',
              'no_proxy')  # fmt: skip


class _Resp:
    def __init__(self, content):
        self.status_code, self.content = 200, content

    def raise_for_status(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class Wire:
    """``requests.get`` as hilltop-py calls it: records ``(request kind, kwargs)``, fails the next ``fail`` calls."""

    def __init__(self):
        self.fake = FakeHilltop()
        self.calls = []
        self.fail = 0
        self.exit_answers = True  # what the failure message's connection test finds

    def __call__(self, url, timeout=None, hooks=None, **kwargs):  # noqa: ARG002 - requests.get's signature
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        self.calls.append((q['Request'], dict(kwargs, hooks=hooks)))
        if self.fail:
            self.fail -= 1
            msg = 'connection reset'
            raise requests.exceptions.ConnectionError(msg)
        resp = _Resp(ET.tostring(self.fake(url)))
        for h in (hooks or {}).get('response', []):
            h(resp)
        return resp


@pytest.fixture
def wire(monkeypatch):
    w = Wire()
    monkeypatch.setattr(hilltop_utils.requests, 'get', w)
    monkeypatch.setattr(hilltop_utils, 'sleep', lambda _s: None)  # hilltop-py pauses 10, 20 and 30 s between tries
    monkeypatch.setattr(hilltop, '_exit_answers', lambda _h, _p: None if w.exit_answers else 'ConnectionRefusedError')
    return w


def _whole_run(w):
    """Every kind of request a council's run makes: the constructor's and the adapter's SiteLists, a MeasurementList,
    GetData, and the survey's own MeasurementList (built from ``src.requests_kwargs``)."""
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    assert adapter.check('flow', ['423']) == {}
    t_local = five_min_local('2026-01-01T12:00', '2026-01-01T12:30')
    w.fake.series[(KAN, 'Flow')] = (t_local, np.arange(t_local.size, dtype=float), None)
    t, _v, _q = adapter.fetch('flow', '423', t_local[0] - NZST, t_local[-1] - NZST)
    assert t.size == t_local.size
    assert hilltop_survey._measurement_rows(src, KAN)
    return src


def test_conftest_clears_the_same_variable():
    assert conftest.VIA_ENV == hilltop.VIA_ENV


def test_every_request_of_a_run_goes_through_the_route(wire, monkeypatch):
    monkeypatch.setenv(VIA_ENV, VIA)
    src = _whole_run(wire)
    assert src.via == VIA
    kinds = {k for k, _kw in wire.calls}
    assert kinds >= {'SiteList', 'MeasurementList', 'GetData'}  # not vacuous: each kind was made
    assert any(k == 'MeasurementList' and kw['hooks'] for k, kw in wire.calls)  # the survey's own call was made
    off = [(k, kw.get('proxies')) for k, kw in wire.calls if kw.get('proxies') != ROUTE]
    assert off == []  # the exact dict, both schemes (an https server needs 'https')


def test_unset_every_request_goes_direct(wire):
    src = _whole_run(wire)
    assert src.via is None
    assert wire.calls and all('proxies' not in kw for _k, kw in wire.calls)


def test_a_retried_request_keeps_the_route(wire, monkeypatch):
    monkeypatch.setenv(VIA_ENV, VIA)
    wire.fail = 2  # the constructor's SiteList is reset twice, then served
    HilltopSource('http://hilltop.example/', 'data.hts')
    assert [k for k, _kw in wire.calls] == ['SiteList'] * 3
    assert all(kw.get('proxies') == ROUTE for _k, kw in wire.calls)


def test_an_empty_window_through_the_route_is_no_failure(wire, monkeypatch):
    # hilltop-py's ValueError for 'No data from ...' must pass through _call: wrapping more than requests' errors would
    # turn every empty window at a routed council into a failed site (review nz-exit-code-1, finding D)
    monkeypatch.setenv(VIA_ENV, VIA)
    adapter = hilltop.HilltopAdapter(HilltopSource('http://hilltop.example/', 'data.hts'), SERIES)
    adapter.stations('flow')
    t, _v, _q = adapter.fetch('flow', '423', np.datetime64('2030-01-01T00:00'), np.datetime64('2030-01-01T01:00'))
    assert t.size == 0
    assert [k for k, _kw in wire.calls][-1] == 'GetData'


@pytest.mark.parametrize(
    'value',
    ['', ' http://secret-host.example:8888', 'http://secret-host.example:8888\n', 'http://secret-host.example',
     'ftp://secret-host.example:8888', 'http://user:pw@secret-host.example:8888', 'http://user@secret-host.example:8888',
     'http://secret-host.example:8888/x', 'http://secret-host.example:8888?q=1', 'http://secret-host.example:8888#x',
     'http://secret-host.example:port', 'http://secret-host.example:0', 'http://:8888', 'http://[::1]:8888',
     'secret-host.example:8888'],
)  # fmt: skip
def test_a_bad_route_is_refused_before_any_request_and_never_echoed(wire, monkeypatch, value):
    monkeypatch.setenv(VIA_ENV, value)
    with pytest.raises(ValueError, match=VIA_ENV) as e:
        HilltopSource('http://hilltop.example/', 'data.hts')
    assert wire.calls == []
    assert 'secret-host' not in str(e.value) and 'pw' not in str(e.value)
    # nor in a chained exception, which a traceback (and Sentry) prints
    assert e.value.__context__ is None and e.value.__cause__ is None
    # nor in a toolkit frame's locals, which Sentry sends with the event (review nz-exit-code-1, finding B)
    tb, held = e.value.__traceback__, []
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == hilltop.__file__:
            held += [k for k, v in tb.tb_frame.f_locals.items() if value and value.strip() and value.strip() in repr(v)]
        tb = tb.tb_next
    assert held == []


def test_a_route_beside_explicit_proxies_is_refused(wire, monkeypatch):
    monkeypatch.setenv(VIA_ENV, VIA)
    with pytest.raises(ValueError, match='name the route once'):
        HilltopSource('http://hilltop.example/', 'data.hts', proxies={'http': 'http://other:1'})
    assert wire.calls == []


def test_the_route_is_normalised():
    assert hilltop.hilltop_via({VIA_ENV: 'HTTP://Nz-Exit_Gluetun:8888/'}) == VIA
    assert hilltop.hilltop_via({VIA_ENV: 'https://127.0.0.1:3128'}) == 'https://127.0.0.1:3128'
    assert hilltop.hilltop_via({VIA_ENV: 'http://host:8888#'}) == 'http://host:8888'  # an empty fragment is none
    assert hilltop.hilltop_via({}) is None


def test_the_log_names_the_route(wire, monkeypatch, caplog):  # noqa: ARG001 - the fake must be installed first
    monkeypatch.setenv(VIA_ENV, VIA)
    with caplog.at_level(logging.INFO, logger='envlib_ingest_base.hilltop'):
        HilltopSource('http://hilltop.example/', 'data.hts')
    assert [r.getMessage() for r in caplog.records if 'go through' in r.getMessage()] == [
        f'Hilltop requests go through {VIA} ({VIA_ENV})'
    ]


@pytest.mark.parametrize(('answers', 'says'), [(True, 'the exit answers'), (False, 'the exit does not answer')])
def test_a_failure_through_the_route_names_it_and_which_side_answered(wire, monkeypatch, answers, says):
    monkeypatch.setenv(VIA_ENV, VIA)
    wire.fail, wire.exit_answers = 99, answers
    with pytest.raises(ViaUnreachable, match=f'failed through {VIA_ENV} {VIA}: {says}') as e:
        HilltopSource('http://hilltop.example/', 'data.hts')
    assert isinstance(e.value.__cause__, requests.exceptions.ConnectionError)  # hilltop-py's error is kept
    assert len(wire.calls) == 4  # hilltop-py's four tries, all through the route


def test_every_wrapped_call_names_the_route(wire, monkeypatch):
    monkeypatch.setenv(VIA_ENV, VIA)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    adapter = hilltop.HilltopAdapter(src, SERIES)
    adapter.stations('flow')
    calls = {
        'site_rows': lambda: src.site_rows('Flow'),
        'measurement_list': lambda: src.measurement_list(KAN),
        'fetch': lambda: adapter.fetch('flow', '423', np.datetime64('2026-01-01T00'), np.datetime64('2026-01-01T01')),
        'the survey SiteList': lambda: hilltop_survey._site_list(src),
        'the survey MeasurementList': lambda: hilltop_survey._measurement_rows(src, KAN),
    }  # fmt: skip
    for name, call in calls.items():
        wire.fail = 99
        with pytest.raises(ViaUnreachable, match=VIA_ENV):
            call()
        assert wire.fail == 95, name  # hilltop-py's four tries were made, through the route


def test_unset_a_dead_server_keeps_hilltop_pys_error(wire):
    wire.fail = 99
    with pytest.raises(requests.exceptions.ConnectionError, match='probably down') as e:
        HilltopSource('http://hilltop.example/', 'data.hts')
    assert not isinstance(e.value, ViaUnreachable)


def test_an_sos_council_warns_that_the_route_does_not_apply(monkeypatch, caplog):
    monkeypatch.setenv(VIA_ENV, VIA)
    with caplog.at_level(logging.WARNING, logger='envlib_ingest_base.hilltop_council'):
        hilltop_council.source(types.SimpleNamespace(SOURCE='sos', BASE_URL='http://sos.example/service'))
    assert any(VIA_ENV in r.getMessage() and 'Hilltop sources only' in r.getMessage() for r in caplog.records)


# --- on the wire --------------------------------------------------------------------------------------------------


class _Proxy(http.server.ThreadingHTTPServer):
    daemon_threads = True


def _proxy(fake, *, fail_getdata=False):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # http.server's name
            seen.append(self.path)  # a forward proxy receives the absolute URI
            upstream_down = fail_getdata and 'Request=GetData' in self.path
            body = ET.tostring(fake(self.path)) if self.path.startswith('http://') and not upstream_down else b''
            self.send_response(200 if body else 500)  # gluetun answers 500 when its upstream request fails
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    server = _Proxy(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


@pytest.fixture
def guard(monkeypatch):
    """Name lookups of anything but loopback are refused and recorded: a request that skipped the proxy fails here. The
    shell's own proxy settings are cleared, so they cannot stand in for the route (review nz-exit-code-1, finding D)."""
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    refused, real = [], socket.getaddrinfo

    def getaddrinfo(host, *a, **k):
        if host not in ('127.0.0.1', 'localhost', '::1'):
            refused.append(host)
            msg = f'guard: no lookup of {host}'
            raise socket.gaierror(msg)
        return real(host, *a, **k)

    monkeypatch.setattr(socket, 'getaddrinfo', getaddrinfo)
    monkeypatch.setattr(hilltop_utils, 'sleep', lambda _s: None)
    return refused


def test_on_the_wire_every_request_goes_through_the_proxy(guard, monkeypatch):
    fake = FakeHilltop()
    server, seen = _proxy(fake)
    try:
        monkeypatch.setenv(VIA_ENV, f'http://127.0.0.1:{server.server_address[1]}')
        src = HilltopSource('http://hilltop.invalid/', 'data.hts')
        adapter = hilltop.HilltopAdapter(src, SERIES)
        adapter.stations('flow')
        t_local = five_min_local('2026-01-01T12:00', '2026-01-01T12:30')
        fake.series[(KAN, 'Flow')] = (t_local, np.arange(t_local.size, dtype=float), None)
        t, _v, _q = adapter.fetch('flow', '423', t_local[0] - NZST, t_local[-1] - NZST)
    finally:
        server.shutdown()
    assert t.size == t_local.size
    assert guard == []  # nothing went direct
    kinds = {urllib.parse.parse_qs(urllib.parse.urlsplit(p).query)['Request'][0] for p in seen}
    assert kinds >= {'SiteList', 'MeasurementList', 'GetData'}
    assert all(p.startswith('http://hilltop.invalid/') for p in seen)


def test_on_the_wire_a_failure_behind_a_live_exit_says_the_exit_answers(guard, monkeypatch):
    fake = FakeHilltop()
    server, _seen = _proxy(fake, fail_getdata=True)
    try:
        monkeypatch.setenv(VIA_ENV, f'http://127.0.0.1:{server.server_address[1]}')
        adapter = hilltop.HilltopAdapter(HilltopSource('http://hilltop.invalid/', 'data.hts'), SERIES)
        adapter.stations('flow')
        with pytest.raises(ViaUnreachable, match='the exit answers, so the council server'):
            adapter.fetch('flow', '423', np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-01T01:00'))
    finally:
        server.shutdown()
    assert guard == []


def test_on_the_wire_a_dead_exit_says_so(guard, monkeypatch):
    with socket.socket() as s:  # a port nothing listens on
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    monkeypatch.setenv(VIA_ENV, f'http://127.0.0.1:{port}')
    with pytest.raises(ViaUnreachable, match='the exit does not answer'):
        HilltopSource('http://hilltop.invalid/', 'data.hts')
    assert guard == []


def test_on_the_wire_unset_goes_direct_and_the_guard_sees_it(guard):
    with pytest.raises(requests.exceptions.ConnectionError):
        HilltopSource('http://hilltop.invalid/', 'data.hts')
    assert set(guard) == {'hilltop.invalid'}  # the control: the guard catches a direct request

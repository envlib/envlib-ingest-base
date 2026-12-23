"""The replay gate: each live council's real adapter and config over the saved MeasurementLists, for two pairs of hilltop-py and toolkit.

  python replay.py run <folder with hilltoppy> <folder with envlib_ingest_base> <council> <out.json> [dup|cqual|item]
  python replay.py diff <old.json> <new.json>

Per configured name and saved site: A = HilltopSource.measurement (the row, or the refusal with its message); B = the row the Hilltop class
caches, which the hourly fetch reads its column from; C = HilltopAdapter.fetch; D = HilltopAdapter.check. Only get_hilltop_xml is faked. The
data reply's columns differ (I1 = 11, I2 = 22, ...), so a wrong column shows. Limits: the SiteList is made from sites.json (real SiteIDs only
where stations.py names the site), and every listed site counts as usable.
It does NOT check what is asked of the server: every data request gets the same reply, without quality codes, so a fault in the request (its
window, series type or ShowQuality) passes. Do not use it to clear a change to the request code. Every configured series is column 1, so a
fault that turns other columns into 1 passes too (strict_compare.py sees it). Logging is off, so it cannot see a new warning.
A plant changes every datasource that serves a configured name: dup (repeated), cqual (its series type becomes CheckQualSeries, so it
REPLACES the real one), item (its column number becomes 2)."""
import copy, hashlib, json, logging, os, pathlib, sys, urllib.parse as up, xml.etree.ElementTree as ET
sys.dont_write_bytecode = True
D = pathlib.Path(os.environ.get('HILLTOP_LISTS', '~/data/hilltop-surveys/type-lists-2026-12-23')).expanduser()
INGEST = pathlib.Path(__file__).resolve().parents[3]


def ids(table, out):
    """{SiteName: SiteID} from every station table in stations.py."""
    for k, v in table.items():
        if isinstance(v, dict):
            if 'name' in v and isinstance(v['name'], str): out.setdefault(v['name'], str(k))
            else: ids(v, out)
    return out


def run(lib, toolkit, council, out, plant=None):
    sys.path[:0] = [lib, toolkit, str(INGEST / f'envlib-ingest-{council}')]
    import hilltoppy, envlib_ingest_base, numpy as np
    from hilltoppy import mountain_top, web_service
    from envlib_ingest_base import hilltop, hilltop_council
    import config, stations
    assert hilltoppy.__file__.startswith(str(pathlib.Path(lib).resolve())) and envlib_ingest_base.__file__.startswith(str(pathlib.Path(toolkit).resolve()))
    logging.disable(logging.ERROR)
    served = json.loads((D / council / 'sites.json').read_text())
    known = ids({k: v for k, v in vars(stations).items() if isinstance(v, dict)}, {})
    sid = {s: known.get(s, f'x{i}') for i, s in enumerate(served)}
    names = {k: [n for n, _u in hilltop.series_names(s, k)] for k, s in config.SERIES.items()}
    wanted = {n.lower() for ns in names.values() for n in ns}

    def tree(site):
        r = ET.fromstring((D / council / (hashlib.sha1(site.encode()).hexdigest()[:16] + '.xml')).read_bytes())
        for d in r.findall('DataSource') if plant else ():
            hit = [m for m in d.findall('Measurement') if (m.findtext('RequestAs') or '').lower() in wanted]
            if not hit or d.find('TSType') is None: continue
            if plant == 'dup': r.append(copy.deepcopy(d))
            if plant == 'cqual': d.find('TSType').text = 'CheckQualSeries'
            if plant == 'item': [setattr(m.find('Item'), 'text', '2') for m in hit]
        return r

    def answer(url, timeout=60, **_kw):
        q = {k: v[0] for k, v in up.parse_qs(up.urlsplit(url).query).items()}
        if q['Request'] == 'SiteList':
            body = ''.join(f'<Site Name={ET_attr(s)}><Latitude>-41</Latitude><Longitude>174</Longitude><SiteID>{sid[s]}</SiteID></Site>'
                           for s, ms in served.items() if 'Measurement' not in q or q['Measurement'] in ms)
            return ET.fromstring(f'<HilltopServer>{body}</HilltopServer>')
        if q['Request'] == 'MeasurementList': return tree(q['Site'])
        cols = ''.join(f'<I{i}>{11 * i}</I{i}>' for i in range(1, 16))
        return ET.fromstring(f'<Hilltop><Measurement SiteName="s"><DataSource Name="d" NumItems="15"><TSType>StdSeries</TSType><DataType>SimpleTimeSeries</DataType>'
                             f'<Interpolation>Instant</Interpolation></DataSource><Data><E><T>2026-12-23T12:00:00</T>{cols}</E></Data></Measurement></Hilltop>')

    web_service.get_hilltop_xml = mountain_top.get_hilltop_xml = answer
    text = lambda r: {k: f'{type(v).__name__} {v}' for k, v in sorted(r.items())}

    def attempt(f):
        try: return f()
        except Exception as e: return f'{type(e).__name__}: {e}'

    res = {}
    src = hilltop_council.source(config)
    for s in served:
        ml = attempt(lambda: src.measurement_list(s))
        for k, ns in names.items():
            for n in ns:
                c = config.SERIES[k]
                res[f'A|{k}|{n}|{s}'] = ml if isinstance(ml, str) else attempt(lambda: text(src.measurement(s, n, variable=c['variable'], statistic=c['statistic'], ml=ml)))
                row = src.ht._measurements.get(s, {}).get(n.lower())
                res[f'B|{n}|{s}'] = None if row is None else text(row)
    config.usable = lambda _sid, _row: True
    a = hilltop_council.make_adapter(config)
    now, start = np.datetime64('2026-12-23T03:00'), np.datetime64('2026-12-22T21:00')
    for k in names:
        for ref in sorted(a.stations(k)):
            res[f'C|{k}|{ref}'] = attempt(lambda: [x.astype(str).tolist() for x in a.fetch(k, ref, start, now, now=now)])
        for ref in sorted(a.stations(k)):
            res[f'D|{k}|{ref}'] = attempt(lambda: a.check(k, [ref], now=now))
    res['alarms'] = sorted(map(str, a.drain_alarms()))
    json.dump(dict(versions=[hilltoppy.__version__, envlib_ingest_base.__version__], plant=plant, res=res), open(out, 'w'))


def ET_attr(s):
    return '"' + s.replace('&', '&amp;').replace('<', '&lt;').replace('"', '&quot;') + '"'


def diff(a, b):
    A, B = (json.loads(pathlib.Path(x).read_text()) for x in (a, b)); ra, rb = A['res'], B['res']; bad = {}
    for k in ra.keys() | rb.keys():
        if ra.get(k, 'absent') != rb.get(k, 'absent'): bad.setdefault(k[0] if '|' in k else k, []).append(k)
    kinds = {p: sum(k.startswith(p + '|') for k in ra) for p in 'ABCD'}
    ok = {'A accepted': sum(k[0] == 'A' and isinstance(v, dict) for k, v in ra.items()), 'C with data': sum(k[0] == 'C' and isinstance(v, list) and bool(v[0]) for k, v in ra.items()),
          'C values': sorted({x for k, v in ra.items() if k[0] == 'C' and isinstance(v, list) for x in v[1]})[:6], 'D refused': sum(k[0] == 'D' and v not in ({},) for k, v in ra.items())}
    print('FAIL' if bad else 'same', A['versions'], B['versions'], 'plant', B['plant'], '| compared', kinds, ok, '| differing', {k: len(v) for k, v in bad.items()})
    for p in 'ABCD':
        for k in sorted(bad.get(p, []))[:1]: print('   ', k, '\n      old', str(ra.get(k))[:200], '\n      new', str(rb.get(k))[:200])
    return bool(bad)


if __name__ == '__main__':
    if sys.argv[1] == 'run': run(*sys.argv[2:])
    else: sys.exit(diff(*sys.argv[2:]))

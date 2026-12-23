"""Every saved MeasurementList through two hilltop-py versions, compared with Python types and column dtypes, and against the raw XML.
Usage: python strict_compare.py dump <folder holding hilltoppy> <out.pkl> <council>...   then   python strict_compare.py diff <old.pkl> <new.pkl>
The XML: ~/data/hilltop-surveys/type-lists-2026-12-23/<council>/ (sites.json, <sha1 of the site name, 16 hex>.xml)."""
import collections, hashlib, json, logging, os, pathlib, pickle, sys, xml.etree.ElementTree as ET
sys.dont_write_bytecode = True
D = pathlib.Path(os.environ.get('HILLTOP_LISTS', '~/data/hilltop-surveys/type-lists-2026-12-23')).expanduser()


def dump(lib, out, councils):
    sys.path.insert(0, lib)
    from hilltoppy import mountain_top as mt, web_service as ws
    assert ws.__file__.startswith(str(pathlib.Path(lib).resolve())), ws.__file__
    logs = []
    h = logging.Handler(); h.emit = lambda r: logs.append(r.getMessage()); logging.getLogger('hilltoppy').addHandler(h)
    cur = [None]; ws.get_hilltop_xml = lambda url, **_k: cur[0]; res = {}
    for c in councils:
        for s in json.loads((D / c / 'sites.json').read_text()):
            cur[0] = ET.fromstring((D / c / (hashlib.sha1(s.encode()).hexdigest()[:16] + '.xml')).read_bytes())
            raw = [m.findtext('RequestAs') for d in cur[0].findall('DataSource') if d.find('NoData') is None or d.find('DataType') is not None for m in d.findall('Measurement')]
            nodata = [m.findtext('RequestAs') for d in cur[0].findall('DataSource') if d.find('NoData') is not None and d.find('DataType') is None for m in d.findall('Measurement')]
            ht = mt.Hilltop.__new__(mt.Hilltop); ht.base_url, ht.hts, ht.timeout, ht._requests_kwargs, ht._measurements, ht.available_sites = 'http://x/', 'd', 60, {}, {}, [s]
            df = ht.get_measurement_list(s)
            rows = [{k: (type(v).__name__, str(v)) for k, v in r.items() if v == v and v is not None} for r in df.to_dict('records')]
            cache = {n: {k: (type(v).__name__, str(v)) for k, v in r.items()} for n, r in ht._measurements[s].items()}
            res[c, s] = dict(rows=rows, dtypes={k: str(v) for k, v in df.dtypes.items()}, cache=cache, raw=raw, nodata=nodata)
    pickle.dump(dict(res=res, logs=logs), open(out, 'wb'))


def diff(a, b):
    A, B = (pickle.load(open(x, 'rb')) for x in (a, b)); T = collections.defaultdict(collections.Counter); key = lambda r: tuple(sorted(r.items()))
    for k, n in B['res'].items():
        o, t = A['res'][k], T[k[0]]; oc, nc = (collections.Counter(map(key, x['rows'])) for x in (o, n))
        t['sites'] += 1; t['in XML'] += len(n['raw']); t['untyped NoData measurements'] += len(n['nodata']); t['old rows'] += len(o['rows']); t['new rows'] += len(n['rows'])
        t['old rows lost or changed'] += sum((oc - nc).values()); t['XML not returned'] += sum((collections.Counter(n['raw']) - collections.Counter(r['MeasurementName'][1] for r in n['rows'])).values())
        t['dtype changed'] += sum(n['dtypes'].get(c) != d for c, d in o['dtypes'].items() if o['rows'])
        t['cache row changed'] += sum(n['cache'].get(m) != r for m, r in o['cache'].items())
        dup = lambda x: {m for m, c in collections.Counter(r['MeasurementName'][1].lower() for r in x['rows']).items() if c > 1}
        t['new duplicate names'] += len(dup(n) - dup(o))
    for c, t in T.items(): print(c, dict(t))
    print('total', dict(sum(T.values(), collections.Counter())) | {k: 0 for t in T.values() for k in t if not sum(x[k] for x in T.values())})
    print('warnings: old', len(A['logs']), 'new', len(B['logs'])); print(*B['logs'][:6], sep='\n')


if __name__ == '__main__':
    dump(sys.argv[2], sys.argv[3], sys.argv[4:]) if sys.argv[1] == 'dump' else diff(*sys.argv[2:])

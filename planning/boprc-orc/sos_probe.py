"""Read-only probe of a council's 52North SOS 2.0 server (Aquarius behind it), before a plan for an SOS adapter.

Writes to OUT_DIR: `<name>-availability.json` (every offering with its parsed parameter, label and location),
`<name>-foi.json` (every feature of interest as served), `<name>-samples.json` (a few recent observations per kind,
raw stamps kept) and prints a summary. Requests: GetDataAvailability, GetFeatureOfInterest, then one GetObservation
per sampled offering (a few days each), one at a time.

    uv run python sos_probe.py <name> <service url> <out dir> [--days 3] [--per-kind 4]
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import statistics
import time

import requests

KINDS = {  # a kind -> the pattern its offering's parameter matches (case-insensitive)
    'flow': r'discharge|flow',
    'rain': r'precip|rain',
    'stage': r'stage|level|height',
}
NZ_LAT = (-48.0, -34.0)
NZ_LON = (165.0, 179.9)


def get(url, params, timeout=180):
    t0 = time.monotonic()
    r = requests.get(url, params=dict(service='SOS', version='2.0.0', **params),
                     headers={'Accept': 'application/json'}, timeout=timeout)
    r.raise_for_status()
    return r.json(), time.monotonic() - t0, len(r.content)


def split_offering(off):
    """'Discharge.Master@EG112' -> ('Discharge', 'Master', 'EG112'); Aquarius's Parameter.Label@Location."""
    head, _, loc = off.partition('@')
    param, _, label = head.partition('.')
    return param, label, loc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('url')
    ap.add_argument('out')
    ap.add_argument('--days', type=float, default=3)
    ap.add_argument('--per-kind', type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)

    da, secs, size = get(a.url, {'request': 'GetDataAvailability'})
    rows = []
    for d in da['dataAvailability']:
        param, label, loc = split_offering(d.get('offering', ''))
        pt = d.get('phenomenonTime') or [None, None]
        rows.append(dict(offering=d.get('offering'), parameter=param, label=label, location=loc,
                         procedure=d.get('procedure'), observed_property=d.get('observedProperty'),
                         foi=d.get('featureOfInterest'), from_=pt[0], to=pt[-1], keys=sorted(d)))
    json.dump(rows, open(os.path.join(a.out, f'{a.name}-availability.json'), 'w'), indent=1)
    print(f'== {a.name}: GetDataAvailability {len(rows)} offerings, {size} bytes, {secs:.1f} s')
    print(f'   keys of an entry: {rows[0]["keys"] if rows else None}')

    foi, secs, size = get(a.url, {'request': 'GetFeatureOfInterest'})
    feats = [f for f in foi['featureOfInterest'] if isinstance(f, dict)]
    json.dump(feats, open(os.path.join(a.out, f'{a.name}-foi.json'), 'w'), indent=1)
    first = [f['geometry']['coordinates'][0] for f in feats if f.get('geometry', {}).get('coordinates')]
    lat_first = sum(NZ_LAT[0] <= c <= NZ_LAT[1] for c in first)
    lon_first = sum(NZ_LON[0] <= c <= NZ_LON[1] for c in first)
    print(f'   GetFeatureOfInterest {len(feats)} features, {size} bytes, {secs:.1f} s; first coordinate is a NZ '
          f'latitude at {lat_first}, a NZ longitude at {lon_first}, neither at {len(first) - lat_first - lon_first}')
    if feats:
        f0 = feats[0]
        print(f'   a feature: keys {sorted(f0)}, geometry {f0.get("geometry")}, crs {f0.get("geometry", {}).get("crs")}')

    print('   offerings per parameter.label (active = phenomenonTime end within 30 days; the old extraction says that '
          'end can be wrong):')
    by = collections.defaultdict(list)
    for r in rows:
        by[(r['parameter'], r['label'])].append(r)
    for (param, label), rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        active = sum(1 for r in rs if r['to'] and (now - dt.datetime.fromisoformat(r['to'].replace('Z', '+00:00')))
                     < dt.timedelta(days=30))
        print(f'     {param}.{label}: {len(rs)} offerings, {active} active')

    samples = []
    start = (now - dt.timedelta(days=a.days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    end = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    for kind, pat in KINDS.items():
        cands = [r for r in rows if re.search(pat, r['parameter'] or '', re.I) and r['to'] and
                 (now - dt.datetime.fromisoformat(r['to'].replace('Z', '+00:00'))) < dt.timedelta(days=30)]
        groups = collections.defaultdict(list)  # one offering of every parameter.label, then more of the largest
        for r in sorted(cands, key=lambda r: r['location']):
            groups[(r['parameter'], r['label'])].append(r)
        picked = [g[0] for g in groups.values()]
        if groups:
            largest = max(groups.values(), key=len)
            picked += largest[1:max(1, a.per_kind - len(groups) + 1)]
        for r in picked:
            try:
                obs, secs, size = get(a.url, {'request': 'GetObservation', 'offering': r['offering'],
                                              'temporalFilter': f'om:phenomenonTime,{start}/{end}'})
            except Exception as e:  # report and go on: a probe
                print(f'   {kind} {r["offering"]}: FAILED {type(e).__name__}: {e}')
                continue
            obs_list = obs.get('observations', [])
            stamps, values, uoms, okeys, rkeys = [], [], set(), set(), set()
            for o in obs_list:
                okeys.update(o)
                res = o.get('result')
                if isinstance(res, dict) and 'values' in res:  # the bulk (SWE array) form
                    rkeys.update(res)
                    uoms.add(str(res.get('fields')))
                    for v in res['values']:
                        stamps.append(v[0])
                        values.append(v[1])
                else:
                    rkeys.update(res if isinstance(res, dict) else {})
                    uoms.add(str(res.get('uom')) if isinstance(res, dict) else None)
                    pt = o.get('phenomenonTime')
                    stamps.append(pt if isinstance(pt, str) else o.get('resultTime'))
                    values.append(res.get('value') if isinstance(res, dict) else res)
            parsed = sorted(dt.datetime.fromisoformat(s.replace('Z', '+00:00')) for s in stamps if isinstance(s, str))
            gaps = [(b - c).total_seconds() / 60 for c, b in zip(parsed, parsed[1:])]
            offsets = sorted({s[19:] for s in stamps if isinstance(s, str)})
            nums = [v for v in values if isinstance(v, (int, float))]
            info = dict(kind=kind, offering=r['offering'], n_obs_objects=len(obs_list), n_values=len(stamps),
                        secs=round(secs, 2), bytes=size, obs_keys=sorted(okeys), result_keys=sorted(rkeys),
                        uoms=sorted(u for u in uoms if u), stamp_suffixes=offsets,
                        first_stamps=stamps[:3], last_stamps=stamps[-3:],
                        median_interval_min=statistics.median(gaps) if gaps else None,
                        max_gap_min=max(gaps) if gaps else None,
                        zero_share=round(sum(v == 0 for v in nums) / len(nums), 3) if nums else None,
                        newest_age_min=round((now - parsed[-1]).total_seconds() / 60, 1) if parsed else None,
                        first_obs_object=json.dumps(obs_list[0])[:1500] if obs_list else None)
            samples.append(info)
            print(f'   {kind} {r["offering"]}: {len(stamps)} values in {len(obs_list)} objects, {secs:.1f} s; median '
                  f'interval {info["median_interval_min"]} min, max gap {info["max_gap_min"]} min, newest '
                  f'{info["newest_age_min"]} min old; stamp suffixes {offsets}; uom {info["uoms"]}; result keys '
                  f'{info["result_keys"]}; observation keys {info["obs_keys"]}')
            time.sleep(0.5)
    json.dump(samples, open(os.path.join(a.out, f'{a.name}-samples.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()

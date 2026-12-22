"""Read-only: the last DAYS of every active offering whose `parameter.label` is listed, from a probed SOS server
(`sos_probe.py` wrote `<name>-availability.json`), one request at a time. Saves each series as served
(`<data dir>/<name>/<offering>.json`: [[stamp, value], ...]) and prints, per offering, its count, median interval,
the gaps longer than 3 medians, and the share of zeros.

    uv run python sos_series.py <name> <service url> <probe dir> <data dir> --labels 'Discharge.Master' ... [--days 30]
"""
import argparse
import datetime as dt
import json
import os
import statistics
import time
import urllib.parse

import requests


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('url')
    ap.add_argument('probe_dir')
    ap.add_argument('data_dir')
    ap.add_argument('--labels', nargs='+', required=True)
    ap.add_argument('--days', type=float, default=30)
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    rows = json.load(open(os.path.join(a.probe_dir, f'{a.name}-availability.json')))
    want = [r for r in rows if f'{r["parameter"]}.{r["label"]}' in a.labels and r['to'] and
            (now - dt.datetime.fromisoformat(r['to'].replace('Z', '+00:00'))) < dt.timedelta(days=30)]
    out = os.path.join(a.data_dir, a.name)
    os.makedirs(out, exist_ok=True)
    start = (now - dt.timedelta(days=a.days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    end = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    print(f'== {a.name}: {len(want)} active offerings of {a.labels}, {start} to {end}')
    summary = []
    for r in sorted(want, key=lambda r: (r['parameter'], r['label'], r['location'])):
        t0 = time.monotonic()
        try:
            resp = requests.get(a.url, params=dict(service='SOS', version='2.0.0', request='GetObservation',
                                                   offering=r['offering'],
                                                   temporalFilter=f'om:phenomenonTime,{start}/{end}'),
                                headers={'Accept': 'application/json'}, timeout=300)
            resp.raise_for_status()
            obs = resp.json().get('observations', [])
        except Exception as e:  # a probe: report and go on
            print(f'  {r["offering"]}: FAILED {type(e).__name__}: {e}')
            continue
        vals = []
        for o in obs:
            res = o.get('result', {})
            if isinstance(res, dict) and 'values' in res:
                vals.extend(res['values'])
            else:
                vals.append([o.get('phenomenonTime') if isinstance(o.get('phenomenonTime'), str)
                             else o.get('resultTime'), res.get('value') if isinstance(res, dict) else res])
        json.dump(vals, open(os.path.join(out, urllib.parse.quote(r['offering'], safe='') + '.json'), 'w'))
        ts = sorted(dt.datetime.fromisoformat(v[0].replace('Z', '+00:00')) for v in vals)
        gaps = [(b - c).total_seconds() / 60 for c, b in zip(ts, ts[1:])]
        med = statistics.median(gaps) if gaps else None
        long = [(c, (b - c).total_seconds() / 60) for c, b in zip(ts, ts[1:]) if med and (b - c).total_seconds() / 60 > 3 * med]
        nums = [v[1] for v in vals if isinstance(v[1], (int, float))]
        s = dict(offering=r['offering'], n=len(vals), median_min=med, n_long_gaps=len(long),
                 longest_gap_min=max((g for _, g in long), default=None),
                 long_gaps=[(c.isoformat(), g) for c, g in long][:20],
                 zero_share=round(sum(v == 0 for v in nums) / len(nums), 3) if nums else None,
                 nonnum=len(vals) - len(nums), first=vals[0][0] if vals else None, last=vals[-1][0] if vals else None,
                 secs=round(time.monotonic() - t0, 1))
        summary.append(s)
        print(f'  {r["offering"]}: n {s["n"]}, median {med} min, {s["n_long_gaps"]} gaps > 3 medians (longest '
              f'{s["longest_gap_min"]} min), zeros {s["zero_share"]}, non-numeric {s["nonnum"]}, {s["secs"]} s')
        time.sleep(0.5)
    json.dump(summary, open(os.path.join(a.probe_dir, f'{a.name}-series-summary.json'), 'w'), indent=1, default=str)


if __name__ == '__main__':
    main()

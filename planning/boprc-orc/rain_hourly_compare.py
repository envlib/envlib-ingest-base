"""From `sos_series.py`'s saved series (no requests): at each location with both `Rainfall.Master` and
`Rainfall.Master-Hourly`, what the hourly series is. For each Master-Hourly stamp H, the Master sum over (H-1h, H] and
over [H, H+1h) are compared with its value; the share of hours equal within 0.05 mm says which hour it labels.
Also lists the Master-Hourly hours with no Master reading in (H-1h, H] (an outage, if Master has a slot), and their
values.

    uv run python rain_hourly_compare.py <data dir>/orc [RAW_LABEL HOURLY_LABEL]

The labels default to ORC's (`Rainfall.Master`, `Rainfall.Master-Hourly`); BOPRC's are `'Precip Total.Primary'` and
`'Precip Total.HourTotal'`.
"""
import datetime as dt
import glob
import json
import os
import sys
import urllib.parse


def load(path):
    out = []
    for t, v in json.load(open(path)):
        if isinstance(v, (int, float)):
            out.append((dt.datetime.fromisoformat(t.replace('Z', '+00:00')), float(v)))
    return sorted(out)


def main():
    d = sys.argv[1]
    raw, hourly = sys.argv[2:4] if len(sys.argv) >= 4 else ('Rainfall.Master', 'Rainfall.Master-Hourly')
    files = {urllib.parse.unquote(os.path.basename(p))[:-5]: p for p in glob.glob(os.path.join(d, '*.json'))}
    locs = sorted({k.split('@')[1] for k in files if k.startswith(f'{hourly}@')}
                  & {k.split('@')[1] for k in files if k.startswith(f'{raw}@')})
    print(f'{len(locs)} locations with both')
    H = dt.timedelta(hours=1)
    for loc in locs:
        m = load(files[f'{raw}@{loc}'])
        h = load(files[f'{hourly}@{loc}'])
        t0, t1 = m[0][0], m[-1][0]
        h = [(t, v) for t, v in h if t0 + H <= t <= t1 - H]
        before = after = 0
        empty = []
        for t, v in h:
            sb = [x for s, x in m if t - H < s <= t]
            sa = [x for s, x in m if t <= s < t + H]
            before += abs(sum(sb) - v) <= 0.05
            after += abs(sum(sa) - v) <= 0.05
            if not sb:
                empty.append((t.isoformat()[:16], v))
        pos = [v for _, v in empty if v > 0]
        print(f'  {loc}: {len(h)} hours; equals Master over (H-1h, H] at {before}, over [H, H+1h) at {after}; '
              f'{len(empty)} hours with no Master reading in (H-1h, H], their values: {len(empty) - len(pos)} zero, '
              f'{len(pos)} positive; total Master {sum(x for _, x in m):.1f} mm, Master-Hourly {sum(v for _, v in h):.1f} mm')


if __name__ == '__main__':
    main()

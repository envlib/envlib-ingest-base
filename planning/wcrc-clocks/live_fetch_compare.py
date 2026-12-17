"""Compare live_fetch.py's two outputs per council (0.13.0 and 0.14.0, the same window): every site must return the
same readings (count and sum), and 0.14.0 must raise no clock alarm. A site 0.14.0 withholds shows as a count of 0
beside its alarm.

    python live_fetch_compare.py DIR   (DIR holds <council>.0130.json and <council>.0140.json)
"""

import json
import pathlib
import sys

d = pathlib.Path(sys.argv[1]).expanduser()
bad = 0
for c in ('gdc', 'mdc', 'gwrc', 'tdc', 'trc', 'es'):
    try:
        a, b = (json.loads((d / f'{c}.{v}.json').read_text()) for v in ('0130', '0140'))
    except FileNotFoundError as e:
        print(f'{c}: missing {e.filename}')
        bad += 1
        continue
    diffs = []
    for key in sorted(set(a['series']) | set(b['series'])):
        sa, sb = a['series'].get(key, {}), b['series'].get(key, {})
        for ref in sorted(set(sa) | set(sb)):
            x, y = sa.get(ref), sb.get(ref)
            if x is None or y is None or x[0] != y[0] or abs(x[1] - y[1]) > 1e-6:
                diffs.append(f'{key}:{ref} {x} -> {y}')
    clock = [al[:2] for al in b['alarms'] if str(al[0]).startswith('clock:')]
    sites = sum(len(s) for s in b['series'].values())
    ok = not diffs and not clock and set(a['failed']) == set(b['failed'])
    bad += not ok
    print(f'{c}: {a["version"]} vs {b["version"]}, {sites} sites over {b["start"][:16]}..{b["end"][:16]}: '
          f'{len(diffs)} differ {diffs[:4]}; clock alarms {clock}; failed {len(a["failed"])} / {len(b["failed"])}')
print('PASS' if not bad else f'FAIL ({bad})')
sys.exit(1 if bad else 0)

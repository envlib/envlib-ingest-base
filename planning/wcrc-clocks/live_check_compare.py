"""Compare each live council's `check --local` on its locked toolkit and on 0.14.0 (`live_check.sh`'s logs): the
datasets' station counts and table differences, the refusals and the adapter alarms must be the same, and 0.14.0 must
raise no clock alarm (plan wcrc-clocks, step 5.2).

    python live_check_compare.py OUT_DIR
"""

import ast
import pathlib
import sys

d = pathlib.Path(sys.argv[1]).expanduser()
bad = 0


def last_dict(path):
    for line in reversed(path.read_text().splitlines()):
        if line.startswith('{'):
            return ast.literal_eval(line)
    return None


for c in ('gdc', 'mdc', 'gwrc', 'tdc', 'trc', 'es'):
    # the baseline is the released 0.13.0 (live_check_0130.sh) where it exists, else the council's own lock
    which = '0130' if (d / f'{c}.0130.log').exists() else 'locked'
    if not (d / f'{c}.0140.log').exists():
        print(f'{c}: not run yet')
        bad += 1
        continue
    old, new = last_dict(d / f'{c}.{which}.log'), last_dict(d / f'{c}.0140.log')
    ver = (d / f'{c}.{which}.version').read_text().strip()
    if old is None or new is None:
        print(f'{c}: a check produced no result (locked {old is not None}, 0.14.0 {new is not None}): see its log')
        bad += 1
        continue
    same = {k: old[k] == new[k] for k in ('datasets', 'refused_by_check')}
    clock = [a for a in new.get('adapter_alarms', []) if str(a[0]).startswith('clock:')]
    other_alarms_same = [a for a in old.get('adapter_alarms', [])] == [
        a for a in new.get('adapter_alarms', []) if not str(a[0]).startswith('clock:')
    ]
    ok = all(same.values()) and not clock and other_alarms_same
    bad += not ok
    counts = {k: v['stations'] for k, v in new['datasets'].items()}
    print(f'{c}: {"" if which == "0130" else "locked "}{ver} vs 0.14.0: datasets same {same["datasets"]}, refusals same {same["refused_by_check"]}, '
          f'clock alarms {clock}, other alarms same {other_alarms_same}; stations {counts}')
print('PASS' if not bad else f'FAIL ({bad})')
sys.exit(1 if bad else 0)

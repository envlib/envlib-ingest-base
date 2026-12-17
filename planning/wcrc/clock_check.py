"""Does any kept WCRC site stamp ahead of real time? Read-only; reads the snapshots of `planning/tdc-trc/arrival.py snap`.

A snapshot taken at real time s (its `start`, UTC) that already shows a newest stamp n (converted from NZST to UTC)
means the logger's clock leads real time by at least n - s, with zero allowance. Over several snapshots the largest
n - s is the best lower bound. Prints each series whose newest stamp was ever after its snapshot's start, with the
lead in every snapshot, and the count of series never ahead.

    python clock_check.py SNAPSHOTS.jsonl
"""

import collections
import datetime as dt
import json
import sys

snaps = [json.loads(line) for line in open(sys.argv[1])]
leads = collections.defaultdict(list)
for s in snaps:
    start = dt.datetime.fromisoformat(s['start'])
    for key, newest in s['newest'].items():
        leads[key].append((dt.datetime.fromisoformat(newest) - start).total_seconds() / 60)
ahead = {k: v for k, v in leads.items() if max(v) > 0}
print(f'{len(snaps)} snapshots, {snaps[0]["start"][:16]} .. {snaps[-1]["start"][:16]} UTC; {len(leads)} series')
print(f'series ever ahead of real time: {len(ahead)}; never ahead: {len(leads) - len(ahead)}')
for k, v in sorted(ahead.items(), key=lambda x: -max(x[1])):
    print(f'  {k:12s} lead at least {max(v):5.1f} min; per snapshot: {" ".join(f"{x:+.1f}" for x in v)}')

"""Upper bound on each dataset's lock hold, per run: time from the previous dataset's 'stations merged' line
(or, for a run's first dataset, from its first 'Pulling'/'push upload starting' line, a LOWER bound) to its own."""
import sys, re, datetime as dt
for path in sys.argv[1:]:
    rows = []
    for line in open(path):
        m = re.match(r'(\S+)Z? (.*)', line.strip())
        if not m: continue
        try: t = dt.datetime.fromisoformat(m.group(1)[:26])
        except ValueError: continue
        rows.append((t, m.group(2)))
    rows.sort()
    runs, cur = [], []
    for t, msg in rows:
        if cur and (t - cur[-1][0]).total_seconds() > 900:
            runs.append(cur); cur = []
        cur.append((t, msg))
    runs.append(cur)
    print('==', path.split('/')[-1])
    allgaps = []
    for run in runs:
        merges = [(t, re.search(r'INFO (\S+): \d+ stations merged', msg).group(1)) for t, msg in run if 'stations merged' in msg]
        if not merges: continue
        first_push = next((t for t, msg in run if 'Pulling' in msg or 'push upload starting' in msg), None)
        gaps = [(merges[0][1] + '*', (merges[0][0] - first_push).total_seconds() if first_push else float('nan'))]
        gaps += [(n, (t - merges[i][0]).total_seconds()) for i, (t, n) in enumerate(merges[1:])]
        allgaps += [g for _, g in gaps[1:]]
        print(f"  run {run[0][0]:%m-%d %H:%M}  {len(merges)} datasets  max {max(g for _, g in gaps[1:]) if len(gaps)>1 else float('nan'):5.1f}s  "
              + ' '.join(f"{n[:14]}={g:.0f}" for n, g in gaps))
    if allgaps: print(f"  OVERALL upper bounds: n={len(allgaps)} median {sorted(allgaps)[len(allgaps)//2]:.0f}s max {max(allgaps):.0f}s")

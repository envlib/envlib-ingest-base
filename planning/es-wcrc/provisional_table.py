"""A stand-in sites-proposed.md (decision 'undecided') for every active site of one profiled measurement, so
rain_overlap.py can run before the council's config exists."""
import json, pathlib, sys
d = pathlib.Path(sys.argv[1]).expanduser(); m = sys.argv[2]; out = pathlib.Path(sys.argv[3])
p = json.loads((d / 'profile.json').read_text())
lines = ['| series | SiteID | site | decision | reason | authority | last |', '|---|---|---|---|---|---|---|']
for s in p['measurements'][m]['sites']:
    if s['last'] and p['active_from'] <= s['last'] <= p['future_from']:
        lines.append(f"| rain | {s['site_id']} | {s['name']} | undecided |  | {s['authority']} | {s['last'][:16]} |")
out.write_text('\n'.join(lines) + '\n'); print(len(lines) - 2, 'active')

"""Second route to the pin count: the order applied to every kept active WCRC site (profile.json SiteLists, which list
sites with coordinates only). A site needs a pin when the first listed name is inactive while another listed name is
active, or when the choice differs from WCRC's 2023 Primary (given here from the sheet, sites with live sensors only)."""
import json, pathlib, sys
p = json.loads(pathlib.Path(sys.argv[1]).expanduser().joinpath('profile.json').read_text()); af = p['active_from']
ORDER = {'flow': ['Flow (bubbler 1)', 'Flow (radar)', 'Flow (encoder)', 'Flow (bubbler 2)', 'Flow'],
         'stage': ['Stage (bubbler 1)', 'Stage (radar)', 'Stage (encoder)', 'Stage (bubbler 2)', 'Stage']}
KEEP_AUTH = {'WCRC', 'NIWA/WCRC', 'WCRC/NIWA', None}
EXCLUDED = {'136', '143', '567', '1935', '1877', '197'}  # NIWA x3 (ruling 6), Kaniere Lake Outlet, Westport EWS, tidal Buller SH67
EXCL_NAMES = ('Matakitaki', 'Arnold Rv @ L Brunner', 'Arnold Rv @ below dam')
PRIMARY = {'Karamea Rv @ Gorge WCRC': 'encoder', 'Hokitika Rv @ Kaniere Br': 'radar', 'Waiho Rv @ SH6': 'radar'}
for kind, order in ORDER.items():
    sites = {}
    for m in order:
        for s in p['measurements'].get(m, {}).get('sites', []):
            if s['authority'] not in KEEP_AUTH or s['site_id'] in EXCLUDED or s['name'].startswith(EXCL_NAMES):
                continue
            sites.setdefault((s['site_id'], s['name']), {})[m] = bool(s['last'] and s['last'] >= af)
    n_active = 0
    for (sid, name), ms in sorted(sites.items()):
        if not any(ms.values()):
            continue
        n_active += 1
        chosen = next(m for m in order if m in ms)
        live = [m for m in order if ms.get(m)]
        why = []
        if not ms[chosen]:
            why.append(f'chosen {chosen!r} inactive; live {live}')
        prim = PRIMARY.get(name)
        if prim and prim not in chosen:
            why.append(f"WCRC Primary is {prim}, order picks {chosen!r}")
        if why:
            print(f'{kind} {sid} {name}: ' + '; '.join(why))
    print(f'{kind}: {n_active} kept active sites (with coordinates)')

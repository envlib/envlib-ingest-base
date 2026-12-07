"""Read-only: catalogue time_end of FENZ's 11 commons datasets and the 18 restricted ones."""
import datetime as dt, envlib
URL = 'https://b2.envlib.xyz/file/envlib/envlib-restricted/catalogue'
now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
rows = [('commons', r.metadata) for r in envlib.Catalogue().query(owner='fenz')]
rows += [('restricted', r.metadata) for r in envlib.Catalogue(URL).query()]
for where, m in sorted(rows, key=lambda x: (x[0], str(x[1].get('owner')), str(x[1].get('frequency_interval')), str(x[1].get('variable')))):
    te = m.get('time_end'); age = (now - dt.datetime.fromisoformat(str(te)[:19])) if te else None
    print(f"{where:10s} {str(m.get('owner')):10s} {str(m.get('variable')):28s} {str(m.get('frequency_interval')):6s} end {str(te)[:16]}  age {str(age)[:8]}  modified {str(m.get('modified_date') or m.get('modified_at'))[:16]}")
print(len(rows), 'entries; now', now.isoformat()[:16])

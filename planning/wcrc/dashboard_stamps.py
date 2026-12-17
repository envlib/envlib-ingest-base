"""Read-only: the server's stage stamps and values at three sites, 13:00-16:00 NZST on 2026-12-16, to match against
WCRC's dashboard."""
import config
from envlib_ingest_base import hilltop_council
a = hilltop_council.make_adapter(config)
for site, meas in [('Karamea Rv @ SH67 Br', 'Stage (radar)'), ('Ahaura Rv @ Gorge WCRC', 'Stage (bubbler 1)'),
                   ('Little Wanganui Rv @ SH67', 'Stage (radar)')]:
    d = a.source.ht.get_data(site, meas, from_date='2026-12-16 13:00', to_date='2026-12-16 16:00')
    print(site, meas, '(server stamps, NZST):')
    print('   ' + '  '.join(f'{t:%H:%M:%S}={v / 1000:.3f}' for t, v in zip(d['Time'], d['Value'].astype(float))))

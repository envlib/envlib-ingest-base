"""Verify finding 1: a council-made hourly total stamped on and off the 10-min grid, after a 60-min silence with heartbeat
zeros resuming, under the real event sum at max_gap 10min and 3h."""
import numpy as np
from envlib_ingest_base import resample
def rec(total_at, keep_zeros=False):
    t = [np.datetime64('2026-01-01T08:00') + np.timedelta64(5 * i, 'm') for i in range(13)]  # zeros to 09:00
    v = [0.0] * len(t)
    if keep_zeros:
        t += [np.datetime64('2026-01-01T09:05') + np.timedelta64(5 * i, 'm') for i in range(11)]
        v += [0.0] * 11
    t.append(np.datetime64(total_at)); v.append(7.0)
    t += [np.datetime64('2026-01-01T10:05') + np.timedelta64(5 * i, 'm') for i in range(12)]; v += [0.0] * 12
    o = np.argsort(np.array(t, 'datetime64[us]'), kind='stable')
    return np.array(t, 'datetime64[us]')[o], np.array(v)[o]
for at, kz in (('2026-01-01T10:00:00', False), ('2026-01-01T10:00:01', False), ('2026-01-01T10:00:30', False),
               ('2026-01-01T10:00:00', True)):
    t, v = rec(at, kz)
    for g in ('10min', '3h'):
        tt, vv = resample(t, v, statistic='sum', freq='10min', events=True, max_gap=g)
        wet = [(str(a)[11:16], b) for a, b in zip(tt, vv) if b > 0]
        print(f'total at {at[11:]} zeros_kept={kz} max_gap={g}: wet intervals {wet}')

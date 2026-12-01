"""quality: the NEMS ranking and the worst code per interval, for each statistic's own reading rule."""

import numpy as np
import pytest

from envlib_ingest_base.quality import code_key, decode_code_key, interval_worst_code
from envlib_ingest_base.resample import resample

T0 = np.datetime64('2026-11-01T00:00', 'us')
MIN = np.timedelta64(1, 'm')


def test_the_ranking_is_by_usability_not_by_number():
    keys = code_key([600, 200, 300, 0, 500, 520, 400, 100])
    worst_first = decode_code_key(np.sort(keys))
    assert worst_first.tolist() == [100, 300, 0, 200, 400, 500, 520, 600]  # 0 just below 200; 520 just above 500
    assert decode_code_key(code_key([200, 300])).tolist() == [200, 300]  # exact inverse


def test_an_unranked_or_missing_code_raises_when_strict_and_drops_out_otherwise():
    with pytest.raises(ValueError, match=r'\[250.0\] are not in NEMS_RANK'):
        code_key([400, 250])
    with pytest.raises(ValueError, match='1 NaN'):
        code_key([400, np.nan])
    k = code_key([400, 250, np.nan], strict=False)
    assert np.isnan(k[1:]).all() and decode_code_key(k[:1]).tolist() == [400]


def _series(codes, step_min):
    t = T0 + MIN * step_min * np.arange(len(codes))
    return t, np.asarray(codes, dtype='float64')


def test_mean_counts_both_boundary_readings_for_each_neighbour():
    # 5-min readings at 00:00 .. 00:20; 10-min intervals 00:00 and 00:10
    t, q = _series([600, 600, 400, 600, 600], 5)  # the 400 is at 00:10, the boundary of both intervals
    labels = np.array([T0, T0 + 10 * MIN])
    assert interval_worst_code(t, q, labels, '10min', statistic='mean').tolist() == [400, 400]
    t, q = _series([600, 300, 600, 600, 600], 5)  # the 300 at 00:05 is inside the first interval only
    assert interval_worst_code(t, q, labels, '10min', statistic='mean').tolist() == [300, 600]


def test_sum_is_right_closed():
    t, q = _series([300, 600, 400, 600, 600], 5)  # readings at 00:00 .. 00:20; the 400 at 00:10
    labels = np.array([T0, T0 + 10 * MIN])
    # (00:00, 00:10] holds 00:05 and 00:10 (600, 400); (00:10, 00:20] holds 00:15 and 00:20 (600, 600);
    # the 300 at 00:00 closes the interval before. Left-closed bins would give [300, 400].
    assert interval_worst_code(t, q, labels, '10min', statistic='sum').tolist() == [400, 600]


def test_point_takes_the_reading_at_the_label():
    t, q = _series([0, 300, 600], 5)
    labels = np.array([T0, T0 + 10 * MIN])
    assert interval_worst_code(t, q, labels, '10min', statistic='point').tolist() == [0, 600]


def test_a_duplicate_stamp_keeps_its_worst_code_and_an_interval_without_readings_is_nan():
    t = np.array([T0, T0, T0 + 5 * MIN, T0 + 10 * MIN])
    q = np.array([600, 300, 600, 600], dtype='float64')
    labels = np.array([T0, T0 + 60 * MIN])
    out = interval_worst_code(t, q, labels, '10min', statistic='sum')
    assert np.isnan(out[1])
    assert interval_worst_code(t, q, labels[:1], '10min', statistic='mean').tolist() == [300]


def test_on_the_real_resampler_labels():
    # 1-min rain to 10-min sums: each interval's code is the worst of its ten readings
    t = T0 + MIN * np.arange(1, 31)
    v = np.zeros(30)
    q = np.full(30, 600.0)
    q[14] = 0.0  # 00:15, in (00:10, 00:20]
    labels, _ = resample(t, v, statistic='sum', freq='10min')
    codes = interval_worst_code(t, q, labels, '10min', statistic='sum')
    assert dict(zip(labels.astype(str).tolist(), codes.tolist(), strict=True))['2026-11-01T00:10:00.000000'] == 0


def _random_series(rng, step_s):
    """Irregular readings: a base step, dropped runs (holes and short gaps), and some off-grid stamps."""
    n = 90
    t = T0 + np.cumsum(rng.choice([1, 1, 1, 1, 2, 3, 9, 25], size=n) * step_s).astype('timedelta64[s]')
    t = t + (rng.random(n) < 0.15) * rng.integers(1, step_s, size=n).astype('timedelta64[s]')
    t = np.unique(t.astype('datetime64[us]'))
    return t, np.round(rng.random(t.size) * 5, 3)


def _oracle_check(t, v, statistic, freq):
    """For every reading: the intervals whose VALUE moves when it moves must be exactly the intervals that
    take its CODE. Independent of how interval_worst_code chooses readings."""
    lab, out = resample(t, v, statistic=statistic, freq=freq)
    bad = []
    for i in range(t.size):
        v2 = v.copy()
        v2[i] += 1.234
        lab2, out2 = resample(t, v2, statistic=statistic, freq=freq)
        assert np.array_equal(lab, lab2)
        moved = set(lab[np.abs(out2 - out) > 1e-9].tolist())
        q = np.full(t.size, 600.0)
        q[i] = 100.0
        codes = interval_worst_code(t, q, lab, freq, statistic=statistic)
        coded = set(lab[codes == 100].tolist())
        if moved != coded:
            bad.append((str(t[i]), sorted(moved ^ coded)[:3]))
    return bad, lab.size


@pytest.mark.parametrize('statistic', ['mean', 'sum', 'point'])
@pytest.mark.parametrize('step_s', [60, 300, 420, 3600])
def test_codes_follow_exactly_the_readings_each_value_uses(statistic, step_s):
    rng = np.random.default_rng(step_s)
    freq = '10min' if step_s < 3600 else '1h'
    total = 0
    for _ in range(3):
        t, v = _random_series(rng, step_s)
        if statistic == 'point':  # a point product keeps on-grid readings: put most stamps on the grid
            t = np.unique((t.astype('datetime64[m]')).astype('datetime64[us]'))
            v = np.round(rng.random(t.size) * 5, 3)
        bad, n = _oracle_check(t, v, statistic, freq)
        total += n
        assert bad == [], bad[:3]
    assert total > 0

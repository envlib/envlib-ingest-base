"""Mutants for the code-review fixes (round mdc-gaps-code-1) and the arms' surviving mutants. Run with
`python3 mut.py mutants_review.py test_events.py test_check.py test_hilltop_council.py test_hilltop.py
test_hilltop_survey.py test_intervals.py test_hilltop_assess.py test_runner.py`."""

MUTANTS = [
    # finding 1: daily-or-coarser logging
    ('days judged by spacings starting in them (old rule)', 'intervals.py',
     '    d, day = np.diff(t), t[1:] // _DAY_US', '    d, day = np.diff(t), t[:-1] // _DAY_US'),
    ('single-reading days neutral again', 'intervals.py', '    d, day = np.diff(t), t[1:] // _DAY_US',
     '    same = (t[1:] // _DAY_US) == (t[:-1] // _DAY_US)\n    d, day = np.diff(t)[same], (t[1:] // _DAY_US)[same]'),
    # finding 2: the factored site
    ('unlisted factor raises in stations() again', 'hilltop.py',
     "        if self._unlisted_factors[key]:\n            # a warning, never a stop",
     "        if self._unlisted_factors[key]:\n            raise ValueError('unlisted factor')\n            # a warning"),
    ('update does not alarm on config problems', 'runner.py',
     "    for problem in _config_problems(adapter, keys):  # an alarm each", "    for problem in []:  # an alarm each"),
    ('check does not refuse config problems', 'runner.py',
     "    if problems:  # updates only alarm on these", "    if False:  # updates only alarm on these"),
    # finding 3: MDC's migration
    ('renamed tables accepted', 'hilltop_council.py', '        if want - have and have - want:', '        if False:'),
    ('stations refuses the old event SLOTS again', 'hilltop_council.py',
     "    events = tuple(k for k, s in config.SERIES.items() if s.get('logging') == 'events')",
     "    from envlib_ingest_base.runner import _event_gap\n"
     "    events = tuple(k for k in config.SERIES if _event_gap(config, k) is not None)"),
    # finding 4: no cache
    ('stations writes None starts', 'hilltop_council.py',
     '    if start is None and (any(slots.values()) or any(subs.values())):', '    if False:'),
    # finding 5: per-station starts
    ('one start for every station', 'hilltop_council.py',
     "no_slots=(), per_station=True):", "no_slots=(), per_station=False):"),
    ('own start ignored (min instead of max)', 'hilltop_council.py', 'max(start, own) if per_station',
     'min(start, own) if per_station'),
    # finding 6: production paths
    ('tsortho never calls check_dataset (C9)', 'tsortho.py',
     '            if check_dataset is not None:\n                check_dataset(ds)', '            pass'),
    ('commons stored_id always None', 'runner.py',
     "            with cfdb.open_edataset(self._member(cfg), path, flag='r') as ds:\n"
     "                return ds.attrs.get('envlib_dataset_version_id')",
     "            return None"),
    ("commons stored_id reads into the update's working cache", 'runner.py',
     "            path = os.path.join(tmp, f\"{cfg['member_key']}.cfdb\")", '            path = self._work(cfg)'),
    # finding 7: max_gap
    ('runner passes a constant gap to the sum (N1)', 'runner.py',
     "        times, values = resample(t, v, statistic=stat, freq=freq, max_gap=gap, events=True)",
     "        times, values = resample(t, v, statistic=stat, freq=freq, max_gap='2h', events=True)"),
    ('runner passes a constant gap to the codes (N2)', 'runner.py',
     "statistic=stat, strict=strict, max_gap=gap, events=True)", "statistic=stat, strict=strict, max_gap='2h', events=True)"),
    ('event codes use the local-median gap (M5)', 'quality.py',
     '            out = np.fmin(out, _mean_worst(t, worst, lab, f, gap_multiplier, max_gap))',
     '            out = np.fmin(out, _mean_worst(t, worst, lab, f, gap_multiplier, None))'),
    # finding 8: Sonnet's survivors
    ('event path always gives codes', 'runner.py',
     "        if not cfg.get('quality_code'):\n            return times, values\n        codes = interval_worst_code(t, q, times, "
     "freq, statistic=stat, strict=strict, max_gap=gap",
     "        codes = interval_worst_code(t, q, times, freq, statistic=stat, strict=strict, max_gap=gap"),
    ('assess without factors', 'hilltop_council.py', '                                 usable=config.usable, factors=factors)',
     '                                 usable=config.usable, factors={})'),
    ('assess without the site rule', 'hilltop_council.py',
     '                                 usable=config.usable, factors=factors)', '                                 usable=None, factors=factors)'),
    ('stations without verify', 'hilltop_council.py',
     '    problems = verify(assessment, series, subhourly, groups, interval, subs) if subhourly else []',
     '    problems = []'),
    ('main check without the member publisher', 'runner.py',
     '        out = check(config, adapter, publisher=member_publisher(config, args.local))',
     '        out = check(config, adapter, publisher=publisher(config, args.local))'),
    # finding 9-11: survey
    ('empty list resets the stop counter', 'hilltop_survey.py',
     '            if rows is None:  # an answer, but neither a failure nor a success: it neither counts nor resets\n'
     '                unconfirmed.append(name)',
     '            if rows is None:  # an answer, but neither a failure nor a success: it neither counts nor resets\n'
     '                failures = 0\n                unconfirmed.append(name)'),
    ('no HTTP status hook', 'hilltop_survey.py', "+ [_raise_for_status]", ""),
    ('lag from lists stored by an earlier run', 'hilltop_survey.py', '                if name in fetched_at:',
     '                if True:\n                    fetched_at.setdefault(name, as_of + pd.Timedelta(src._offset))'),
    ('clock: any continuous window reads fixed', 'hilltop_survey.py',
     "                fixed = all(w['verdict'] == 'continuous' for w in windows)",
     "                fixed = any(w['verdict'] == 'continuous' for w in windows)"),
    # finding 12: check
    ('check exits 0 on an id mismatch', 'runner.py', '        return 1 if bad else 0', '        return 0'),
    ('probe errors unwrapped', 'runner.py',
     '        except Exception as e:\n            msg = f"{cfg[\'member_key\']}: the write probe failed on {where}: {e}"\n'
     '            raise PermissionError(msg) from e',
     '        except Exception:\n            raise'),
    # findings 13, 14, 19
    ('encodings key unchecked', 'hilltop_council.py', '        if k not in VARIABLES:\n            msg = f\'encodings key',
     '        if False:\n            msg = f\'encodings key'),
    ('encodings partial accepted', 'hilltop_council.py',
     "        if set(e) != {'precision', 'min_value', 'max_value'}:", '        if False:'),
    ('site_rule takes a string apart', 'hilltop.py', '        if isinstance(val, str):', '        if False:'),
    ('max_gap on a slot series accepted', 'runner.py', "    if mode == 'slot' and 'max_gap' in s:", '    if False:'),
]

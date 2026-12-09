"""Mutants for toolkit 0.12.1 (the GWRC plan, step 1; review gwrc-plan-1). Run from planning/mdc with
`uv run python mut.py ../gwrc/mutants_0121.py test_hilltop.py test_hilltop_assess.py test_hilltop_council.py
test_hilltop_survey.py`. Every mutant must be KILLED."""

MUTANTS = [
    # 1.1 the unit
    ('m³/sec removed from the unit table', 'hilltop.py', " 'm³/sec': 1.0,", ''),
    # 1.2 the per-series exclusion
    ('exclusion ignored in stations()', 'hilltop.py',
     'if self.usable(sid, r) and sid not in excluded}', 'if self.usable(sid, r)}'),
    ('exclusion ignored in the assessment', 'hilltop_assess.py', '                if sid in excluded.get(m, ()):',
     '                if False:'),
    ('a fully excluded site silently omitted from the summary', 'hilltop_assess.py',
     '                    if out:  # every measurement', '                    if False:  # every measurement'),
    ('an unlisted exclusion not reported', 'hilltop.py',
     'self._unlisted_excluded[key] = sorted(excluded - set(rows))', 'self._unlisted_excluded[key] = []'),
    ('a bare string accepted as an exclusion', 'hilltop.py',
     "    if isinstance(val, str):\n        msg = f'series {key!r}: excluded",
     "    if False:\n        msg = f'series {key!r}: excluded"),
    ('the assess command does not pass the exclusions', 'hilltop_council.py',
     'usable=config.usable, factors=factors, excluded=excluded)', 'usable=config.usable, factors=factors)'),
    # 1.3 per-site errors
    ('check catches only SiteRefused again', 'hilltop.py',
     '            except Exception as e:  # a failed request', '            except SiteRefused as e:  # a failed request'),
    ('check never raises on a run of failures', 'hilltop.py',
     '                if failures >= self.source.max_consecutive_failures:\n                    raise',
     '                if False:\n                    raise'),
    ('check does not reset the run on a success', 'hilltop.py',
     "            failures = 0\n            if m.get('Units')", "            if m.get('Units')"),
    ('cache_jobs catches only SiteRefused again', 'hilltop_council.py',
     '            except Exception as e:  # one failed request',
     '            except hilltop.SiteRefused as e:  # one failed request'),
    ('cache_jobs never raises on a run of failures', 'hilltop_council.py',
     '                if streak >= src.max_consecutive_failures:\n                    raise',
     '                if False:\n                    raise'),
    ('cache_jobs does not reset the run on a success', 'hilltop_council.py',
     "            streak = 0\n            if m.get('Units')", "            if m.get('Units')"),
    ('cache_jobs does not name the skipped sites at the end', 'hilltop_council.py',
     "    if failed:\n        logger.warning('skipped after", "    if False:\n        logger.warning('skipped after"),
    # 1.4 the SiteID log noise
    ('a site without coordinates and SiteID is a SiteID problem again', 'hilltop.py',
     '            if lat is None or lon is None:\n                # coordinates first',
     '            if sid is not None and (lat is None or lon is None):\n                # coordinates first'),
    # 1.5 the clock check
    ('the clock check stops at the first measurement again', 'hilltop_survey.py', '    for m in inst:\n',
     '    for m in inst[:1]:\n'),
    ('an unsampled measurement counts as a try', 'hilltop_survey.py',
     '        if not fine:\n            continue\n        tried += 1', '        tried += 1'),
]

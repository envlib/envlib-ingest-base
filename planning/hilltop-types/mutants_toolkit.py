"""Toolkit 0.17.0's type checks against each fault their tests were written for, on copies.
Usage: PYTHONPATH=<hilltop-py 2.5.0 checkout> python mutants_toolkit.py   (with the toolkit's own environment)"""
import concurrent.futures as cf, os, pathlib, shutil, subprocess, sys, tempfile
REPO = pathlib.Path(__file__).resolve().parents[2]
H, S = 'hilltop.py', 'hilltop_survey.py'
TS = "row.get('TSType') not in STANDARD_TSTYPES:"
MUTANTS = {
    'Rain6 not accepted for rain': (H, "('SimpleTimeSeries', 'Rain6')}", "('SimpleTimeSeries',)}"),
    'Rain6 accepted for every variable': (H, "DEFAULT_DATA_TYPES = ('SimpleTimeSeries',)", "DEFAULT_DATA_TYPES = ('SimpleTimeSeries', 'Rain6')"),
    'any type accepted': (H, "row.get('DataType') not in types or ", ''),
    'only CheckSeries refused (0.16.0)': (H, TS, "row.get('TSType') == 'CheckSeries':"),
    'StdQualSeries accepted': (H, "STANDARD_TSTYPES = ('StdSeries',)", "STANDARD_TSTYPES = ('StdSeries', 'StdQualSeries')"),
    'a list of refused series types': (H, TS, "row.get('TSType') in ('CheckSeries', 'CheckQualSeries', 'StdQualSeries'):"),
    'Rain6 accepted for stage': (H, "DATA_TYPES = {", "DATA_TYPES = {'gage_height': ('SimpleTimeSeries', 'Rain6'), "),
    'series type not checked':(H, ' or ' + TS, ':'),
    'survey: SimpleTimeSeries only (0.16.0)': (S, "row.get('DataType') not in NOT_CONTINUOUS", "row.get('DataType') == 'SimpleTimeSeries'"),
    'survey: every series type': (S, "row.get('TSType') in hilltop.STANDARD_TSTYPES and ", ''),
    'survey: interpolation not checked': (S, "\n            and row.get('Interpolation') in CONTINUOUS_INTERPOLATION", ''),
    **{f'survey: {t} counts as continuous': (S, "NOT_CONTINUOUS = ('WQData', 'WQSample', 'GaugingResults', 'MeterReading')", f'NOT_CONTINUOUS = {tuple(x for x in ("WQData", "WQSample", "GaugingResults", "MeterReading") if x != t)}')
       for t in ('WQData', 'WQSample', 'GaugingResults', 'MeterReading')},
}


def run(name):
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(REPO / 'envlib_ingest_base', pathlib.Path(t, 'envlib_ingest_base'), ignore=shutil.ignore_patterns('__pycache__'))
        if name:
            f, a, b = MUTANTS[name]; p = pathlib.Path(t, 'envlib_ingest_base', f); s = p.read_text()
            assert s.count(a) == 1, f'{name}: {s.count(a)} matches'
            p.write_text(s.replace(a, b))
        tests = [f'envlib_ingest_base/tests/{x}' for x in ('test_hilltop.py', 'test_hilltop_survey.py')]
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *tests], cwd=t, capture_output=True, text=True, timeout=120,
                           env=os.environ | {'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': t + os.pathsep + os.environ['PYTHONPATH']})
        return name, r.returncode, sorted({x.split('::')[1].split('[')[0].split(' ')[0] for x in r.stdout.splitlines() if x.startswith('FAILED')}), r.stdout.strip().splitlines()[-1]


with cf.ThreadPoolExecutor(6) as ex:
    for n, code, failed, last in ex.map(run, [None, *MUTANTS]):
        print('unmutated: ' + last if n is None else f"  {'killed  ' if code == 1 and failed else 'SURVIVED' if code == 0 else 'ERROR   '} {n} | {', '.join(failed) or last}")

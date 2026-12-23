"""hilltop-py 2.5.0's offline tests against each fault they were written for. Each mutant is a copy in a temporary folder.
Usage: python mutants_hilltoppy.py <hilltop-py checkout> <python> [<python> ...]   (one python per pandas version)"""
import concurrent.futures as cf, os, pathlib, shutil, subprocess, sys, tempfile

W, U, M = 'web_service.py', 'utils.py', 'mountain_top.py'
LINES = {f: next(x for x in pathlib.Path(sys.argv[1]).expanduser().joinpath('hilltoppy', U).read_text().splitlines(True) if x.startswith(f'    {f}: str = Field('))
         for f in ('TSType', 'DataType', 'Interpolation')}  # the whole line: an annotation cannot share its default's name
MUTANTS = {
    **{f'enum restored on {f}': (U, line, f'    {f}: {f}\n') for f, line in LINES.items()},
    'Divisor Optional[int]': (U, 'Divisor: Optional[Union[int, float]]', 'Divisor: Optional[int]'),
    'Divisor Optional[float]': (U, 'Divisor: Optional[Union[int, float]]', 'Divisor: Optional[float]'),
    'convert_value in the helper': (W, 'm_dict = {c.tag: c.text for c in element if c.text is not None}', 'm_dict = {c.tag: convert_value(c.text) for c in element if c.text is not None}'),
    'a bad measurement ends its datasource': (W, "data_type, _reason(err))\n                continue\n", "data_type, _reason(err))\n                break\n"),
    'measurement warning removed': (W, "                logger.warning('Site %r: measurement", "                logger.debug('Site %r: measurement"),
    'datasource warning removed': (W, "            logger.warning('Site %r: datasource", "            logger.debug('Site %r: datasource"),
    'datasource failure raises': (W, "data_type, _reason(err))\n            continue\n", "data_type, _reason(err))\n            raise\n"),
    'datasource dates not checked (pandas 2 only)': (W, '            _check_dates(ds_dict1)\n', ''),
    'measurement dates not checked (pandas 2 only)': (W, '                _check_dates(m_dict1)\n', ''),
    'a UTC offset refused': (W, "            pd.to_datetime(row[col], format='ISO8601')\n", "            assert pd.to_datetime(row[col], format='ISO8601').tzinfo is None\n"),
    'a float column number (class)': (M, "int(m_dict1['Item'])", "m_dict1['Item']"),
    'a float column number (function)': (W, "str(int(ds_dict1['Item']))", "str(ds_dict1['Item'])"),
    'precision always 0': (W, "len(f_text_list[1]) if len(f_text_list) == 2 else 0", '0'),
    'only a CheckSeries gives way (class)': (M, "row_dict['TSType'] != 'StdSeries':", "row_dict['TSType'] == 'CheckSeries':"),
    'column format not ISO8601': (W, "output1[col] = pd.to_datetime(output1[col], format='ISO8601')", 'output1[col] = pd.to_datetime(output1[col])'),
    'missing date column not allowed for': (W, '            if col in output1:\n                output1[col]', '            if True:\n                output1[col]'),
    'every skip warns': (W, "is not None):\n            continue\n", "is not None):\n            logger.warning('skipped')\n            continue\n"),
    'skip keyed on the missing type': (W, "(data_type is None and d.find('NoData') is not None)", 'data_type is None'),
    'NoData not skipped': (W, " or (data_type is None and d.find('NoData') is not None)", ''),
    'a typed NoData skipped': (W, "(data_type is None and d.find('NoData') is not None)", "d.find('NoData') is not None"),
    'the last row wins (class)': (M, "row_dict['TSType'] != 'StdSeries':", "row_dict['TSType'] != 'StdSeries' and False:"),
    'the last row wins (function)': (W, "            rows.sort(key=lambda m: m['TSType'] == reply_type)\n", ''),
    'server error not logged': (M, "logger.warning('Site %r: the MeasurementList", "logger.debug('Site %r: the MeasurementList"),
    "server error's text dropped": (W, ": {tree1.find('Error').text}\")\n    data_sources", '")\n    data_sources'),
    "fallback: output='dict'": (W, 'measurement=measurement, timeout=timeout, **kwargs)\n            rows', "measurement=measurement, output='dict', timeout=timeout, **kwargs)\n            rows"),
    'fallback: kwargs dropped': (W, 'measurement=measurement, timeout=timeout, **kwargs)\n            rows', 'measurement=measurement, timeout=timeout)\n            rows'),
    'fallback: the frame iterated': (W, "ml.to_dict('records')", 'ml'),
    'not-found check removed': (W, "            if 'Item' not in ds_dict1:\n                raise", "            if False:\n                raise"),
}


def run(name, python, repo):
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(repo / 'hilltoppy', pathlib.Path(t, 'hilltoppy'), ignore=shutil.ignore_patterns('__pycache__'))
        if name:
            f, a, b = MUTANTS[name]
            p = pathlib.Path(t, 'hilltoppy', f); s = p.read_text()
            assert s.count(a) == 1, f'{name}: the text to replace occurs {s.count(a)} times'
            p.write_text(s.replace(a, b))
        r = subprocess.run([python, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'hilltoppy/tests/test_offline.py'], cwd=t, capture_output=True, text=True,
                           env=os.environ | {'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': t}, timeout=120)
        failed = [x.split('::')[1].split(' ')[0] for x in r.stdout.splitlines() if x.startswith('FAILED')]
        return name, r.returncode, failed, r.stdout.strip().splitlines()[-1]


if __name__ == '__main__':
    repo = pathlib.Path(sys.argv[1]).expanduser()
    for python in sys.argv[2:]:
        print('##', subprocess.run([python, '-c', "import pandas, pydantic; print('pandas', pandas.__version__, 'pydantic', pydantic.VERSION)"], capture_output=True, text=True).stdout.strip())
        with cf.ThreadPoolExecutor(6) as ex:
            res = list(ex.map(lambda n: run(n, python, repo), [None, *MUTANTS]))
        print('unmutated:', res[0][3])
        for n, code, failed, last in res[1:]:
            print('  killed  ' if code == 1 and failed else '  SURVIVED' if code == 0 else '  ERROR   ', n, '|', last if not failed else ', '.join(sorted(set(x.split('[')[0] for x in failed))))

"""Comparing the files that a test writes with expected files, found by the base name of the test case.

Nothing here names a repository or a test framework: any suite whose cases are files (a PDF that becomes HTML, a source file
that becomes a report) can use it. The test suite types call these functions; this module reads files and compares them, and
runs nothing but `git diff` to show a difference.

The idea is the one many suites already follow without saying so: a case is a file (`act1.pdf`), its *base name* is the name
without the file type (`act1`), and its results are files that begin with that base name (`act1.html`, `act1.bluebell`). The
expected files live in one folder and the files a run writes in another. A case passes when every expected file has a file of
the same name in the output that matches it, and the output has nothing the expected folder does not know.
"""
import csv
import difflib
import glob
import os
import re
import shlex

from hub import diffing

TEXT, BYTES = 'text', 'bytes'


# ---- which files belong to a case ----------------------------------------------------------------------------

def claims(base, filename):
    """True when the file `filename` (a name, without a folder) belongs to the case `base`.

    Its name without the last file type is `base` itself, or begins with `base` followed by a character that is not a letter
    or a digit: `act1` owns `act1.html`, `act1.bluebell` and `act1_scanned.html`, and does not own `act10.html`."""
    stem = os.path.splitext(filename)[0]
    if stem == base:
        return True
    return stem.startswith(base) and len(stem) > len(base) and not stem[len(base)].isalnum()


def files_of(folder, base):
    """The names of the files directly inside `folder` that belong to the case `base`, in order. A folder that is not there
    has none."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(name for name in names if claims(base, name) and os.path.isfile(os.path.join(folder, name)))


def read_all(folder, names):
    """{name: bytes} of those files."""
    found = {}
    for name in names:
        with open(os.path.join(folder, name), 'rb') as handle:
            found[name] = handle.read()
    return found


def clear(folder, base):
    """Remove the files of the case `base` from `folder`, so that what is found there after a run was written by that run."""
    for name in files_of(folder, base):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


# ---- the list of cases ----------------------------------------------------------------------------------------

def read_csv_cases(path):
    """[(case, base)] from a CSV file: the first row is a header, the first column of every other row names a case such as
    `act1.pdf`. Blank rows and rows that start with # are skipped. A name that several rows use is one case (the command
    gets the base name and decides what to do with it)."""
    cases, seen = [], set()
    with open(path, encoding = 'utf-8-sig', newline = '') as handle:
        rows = list(csv.reader(handle))
    for row in rows[1:]:
        name = os.path.basename(row[0].strip()) if row and row[0].strip() else ''
        if not name or name.startswith('#'):
            continue
        base = os.path.splitext(name)[0]
        if base and base not in seen:
            seen.add(base)
            cases.append((name, base))
    return cases


def glob_cases(pattern, tree):
    """[(case, base)] for the files of the checkout that match a pattern such as `test/pdfs/*.pdf`."""
    cases, seen = [], set()
    for path in sorted(glob.glob(os.path.join(tree, pattern))):
        if os.path.isfile(path):
            name = os.path.basename(path)
            base = os.path.splitext(name)[0]
            if base not in seen:
                seen.add(base)
                cases.append((name, base))
    return cases


def read_cases(line, tree):
    """The cases of one line of the list: a CSV file when it ends in .csv, otherwise a pattern of input files. Raises
    RuntimeError, with the line in the message, when there is nothing to read."""
    if line.lower().endswith('.csv'):
        path = os.path.join(tree, line)
        if not os.path.isfile(path):
            raise RuntimeError('The list of cases %s is not in this checkout.' % line)
        found = read_csv_cases(path)
    else:
        found = glob_cases(line, tree)
    if not found:
        raise RuntimeError('The list of cases %s has no case in it.' % line)
    return found


def safe_name(text, taken = (), dots = True):
    """A name made of letters, digits, dash and underscore (and dot, unless `dots` is False: a module name has none, because
    the module of a test is what comes before the first dot of its identifier), different from every name in `taken`."""
    name = re.sub(r'[^A-Za-z0-9%s_-]+' % ('.' if dots else ''), '_', text).strip('._-') or 'case'
    unique, number = name, 2
    while unique in taken:
        unique = '%s-%d' % (name, number)
        number += 1
    return unique


# ---- the command of a case ------------------------------------------------------------------------------------

PLACEHOLDERS = ('{file}', '{name}', '{list}')


def fill(template, case, base, source):
    """The command of one file of the list: `{file}` becomes its name in the list (act1.pdf), `{name}` the same without its type
    (act1) and `{list}` the list it came from (the file name of the CSV, or the pattern). Each value is quoted for the shell, so
    a name from a file in the repository cannot add a command of its own."""
    return (template.replace('{file}', shlex.quote(case)).replace('{name}', shlex.quote(base))
            .replace('{list}', shlex.quote(os.path.basename(source) if source.lower().endswith('.csv') else source)))


# ---- comparing -------------------------------------------------------------------------------------------------

def same(expected, actual, how = TEXT):
    """Whether two files (as bytes) match. `text`: their text is the same, ignoring blank space at the start and the end (a file
    that is not text is compared byte for byte). `bytes`: every byte is the same."""
    if how == BYTES:
        return expected == actual
    try:
        return expected.decode('utf-8').strip() == actual.decode('utf-8').strip()
    except UnicodeDecodeError:
        return expected == actual


def compare(expected, actual, how = TEXT):
    """Match {name: bytes} of expected files with {name: bytes} of written files, by name. Returns
    {'equal': [...], 'differ': [...], 'missing': [...] (expected, not written), 'extra': [...] (written, not expected)}."""
    result = {'equal': [], 'differ': [], 'missing': [], 'extra': []}
    for name in sorted(set(expected) | set(actual)):
        if name not in actual:
            result['missing'].append(name)
        elif name not in expected:
            result['extra'].append(name)
        elif same(expected[name], actual[name], how):
            result['equal'].append(name)
        else:
            result['differ'].append(name)
    return result


def describe(result):
    """One sentence on what did not match."""
    parts = []
    if result['differ']:
        parts.append('%s differ%s from the expected file%s' % (', '.join(result['differ']), '' if len(result['differ']) > 1 else 's',
                                                                's' if len(result['differ']) > 1 else ''))
    if result['missing']:
        parts.append('%s %s expected but not written' % (', '.join(result['missing']), 'were' if len(result['missing']) > 1 else 'was'))
    if result['extra']:
        parts.append('%s %s written but has no expected file' % (', '.join(result['extra']), 'were' if len(result['extra']) > 1 else 'was'))
    if result['equal']:
        parts.append('%d file%s match%s' % (len(result['equal']), 's' if len(result['equal']) > 1 else '', '' if len(result['equal']) > 1 else 'es'))
    return '; '.join(parts)


def _section(name, content):
    return b'=== %s ===\n' % name.encode('utf-8', 'replace') + (content if content is not None else b'(no such file)\n') + b'\n'


def explain(result, expected, actual, scratch, label = 'case'):
    """For a case that did not match: write `expected` and `actual` into `scratch` and make the difference between them.
    Returns (expected path, actual path, diff text, stats, hunks). One file that differs is compared as it is; several are put
    one after the other under `=== name ===` lines, so that a single diff shows all of them."""
    names = result['differ'] + result['missing'] + result['extra']
    names = sorted(names)
    expected_path = os.path.join(scratch, 'expected')
    actual_path   = os.path.join(scratch, 'actual')
    with open(expected_path, 'wb') as one, open(actual_path, 'wb') as two:
        if len(names) == 1:
            one.write(expected.get(names[0], b''))
            two.write(actual.get(names[0], b''))
            labels = ('expected/%s' % names[0], 'actual/%s' % names[0])
        else:
            for name in names:
                one.write(_section(name, expected.get(name)))
                two.write(_section(name, actual.get(name)))
            labels = ('expected/%s' % label, 'actual/%s' % label)
    text = diffing.histogram_diff(expected_path, actual_path, labels, scratch)
    if text is None:                                           # git could not make it: the plain unified diff is still a diff
        with open(expected_path, encoding = 'utf-8', errors = 'replace') as one, open(actual_path, encoding = 'utf-8', errors = 'replace') as two:
            text = ''.join(difflib.unified_diff(one.readlines(), two.readlines(), labels[0], labels[1])) or None
    if text is None:
        return expected_path, actual_path, None, None, []
    diff, stats, hunks = diffing.analyze_failure(text, expected_path, [], None)
    return expected_path, actual_path, diff, stats, hunks


def bundle(files, path):
    """Write {name: bytes} to `path` for a person to read: the file itself when there is one, else the files one after the other
    under `=== name ===` lines. Returns the path."""
    with open(path, 'wb') as handle:
        names = sorted(files)
        if len(names) == 1:
            handle.write(files[names[0]])
        else:
            for name in names:
                handle.write(_section(name, files[name]))
    return path

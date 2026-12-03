import os
import re
import stat
import tempfile

LINE = re.compile(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$')


def parse(text):
    settings = {}
    for raw in text.splitlines():
        if raw.lstrip().startswith('#'):
            continue
        match = LINE.match(raw)
        if match:
            settings[match.group(1)] = match.group(2).strip()
    return settings


def merge(existing, overrides):
    wanted  = parse(overrides)
    found   = set()
    applied = []
    lines   = []
    for raw in existing.splitlines():
        match = None if raw.lstrip().startswith('#') else LINE.match(raw)
        if match and match.group(1) in wanted:
            name = match.group(1)
            lines.append('%s=%s' % (name, wanted[name]))
            if name not in found and match.group(2).strip() != wanted[name]:
                applied.append(name)
            found.add(name)
        else:
            lines.append(raw)
    for name, value in wanted.items():
        if name not in found:
            lines.append('%s=%s' % (name, value))
            applied.append(name)
    return '\n'.join(lines) + '\n', applied


def invalid_lines(text):
    """The numbers of the lines of `text` that are neither blank, nor a comment, nor NAME=value."""
    return [number for number, raw in enumerate((text or '').splitlines(), 1)
            if raw.strip() and not raw.lstrip().startswith('#') and not LINE.match(raw)]


def save(path, contents):
    """Put the settings in `contents` into the file `path`: a new file is created (and its folder), and an existing file gets the
    settings added, or changed where the name is already there, with every other line left as it is. The file is replaced in
    one step, so several workers doing this at once never leave half a file. Returns ('created' | 'updated' | 'unchanged',
    the names of the settings that were added or changed)."""
    exists   = os.path.isfile(path)
    existing = ''
    if exists:
        with open(path, 'r', encoding = 'utf8') as handle:
            existing = handle.read()
    merged, applied = merge(existing, contents)
    if exists and not applied:
        return 'unchanged', []
    folder = os.path.dirname(path) or '.'
    os.makedirs(folder, mode = 0o700, exist_ok = True)
    mode = stat.S_IMODE(os.stat(path).st_mode) if exists else 0o600
    fd, tmp = tempfile.mkstemp(dir = folder, prefix = '.tmp-')
    try:
        with os.fdopen(fd, 'w', encoding = 'utf8') as handle:
            handle.write(merged)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return ('updated' if exists else 'created'), applied

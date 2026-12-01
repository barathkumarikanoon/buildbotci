import os
import re

CONFLICTS = []
LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")


def parse(text):
    values = {}
    for raw in text.splitlines():
        if raw.lstrip().startswith('#'):
            continue
        match = LINE.match(raw)
        if not match:
            continue
        name, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] == "'":
            value = value[1:-1]
        elif len(value) >= 2 and value[0] == value[-1] and value[0] == '"':
            value = os.path.expandvars(value[1:-1])
        else:
            value = os.path.expanduser(os.path.expandvars(value))
        values[name] = value
    return values


class SettingsFileNotNamed(RuntimeError):
    pass


def load(path = None):
    """Read the settings file: the path given, or the one `CI_ENV` names. There is no default file name."""
    del CONFLICTS[:]
    path = path or os.environ.get('CI_ENV')
    if not path:
        raise SettingsFileNotNamed('CI_ENV is not set. Name the settings file, for example: export CI_ENV=/path/to/bb-master.env')
    path = os.path.expanduser(os.path.expandvars(path))
    try:
        with open(path, 'r', encoding = 'utf8') as handle:
            values = parse(handle.read())
    except OSError:
        return {}
    for name, value in values.items():
        current = os.environ.get(name)
        if current is None:
            os.environ[name] = value
        elif current != value:
            CONFLICTS.append(name)
    return values

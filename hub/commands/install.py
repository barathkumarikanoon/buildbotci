"""The step that installs the dependencies of a repo profile into its Python environment before tests run."""
import hashlib
import os
import subprocess
import sys
import tempfile

from hub.commands.context import Context

try:
    import fcntl
except ImportError:                                  # not on Windows; the CI runs on Linux
    fcntl = None


def lock_path(python):
    """One lock for each Python environment on this machine, so workers that start at the same moment install one after the other
    (two pip processes writing into one environment can corrupt it)."""
    name = hashlib.sha256(os.path.abspath(python).encode('utf8')).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), 'ci-install-%s.lock' % name)


def cmd_install(args):
    ctx = Context(args)
    paths = ctx.repo.requirements_paths(ctx.tree)
    if not paths:
        print('no dependencies file is set for %s; nothing to install' % ctx.repo.key)
        return 0
    missing = [path for path in paths if not os.path.isfile(path)]
    for path in missing:
        print('dependencies file not found: %s' % path)
    paths = [path for path in paths if path not in missing]
    if not paths:
        return 1
    # One pip run for all files, so that pip works out one set of versions that suits every file.
    command = [ctx.repo.python, '-m', 'pip', 'install'] + [part for path in paths for part in ('-r', path)]
    print('$ %s' % ' '.join(command))
    sys.stdout.flush()
    env = dict(os.environ, **ctx.repo.env, PIP_DISABLE_PIP_VERSION_CHECK = '1')
    with open(lock_path(ctx.repo.python), 'a') as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            code = subprocess.call(command, cwd = ctx.tree, env = env)
        finally:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_UN)
    print('pip install finished with exit code %d' % code)
    return 0 if code == 0 and not missing else 1

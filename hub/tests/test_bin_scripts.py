"""Scripts in bin/ run against stand-ins.

The real scripts run against a stand-in Python (and pip, buildbot, ...) that only writes down how it was called, so
nothing real is started, changed or deleted.
"""
import os
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STUB = '#!/bin/sh\necho "$(basename "$0") $*" >> "$STUB_LOG"\nexit 0\n'


class BinScriptsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.venv = os.path.join(self.tmp.name, 'venv')
        os.makedirs(os.path.join(self.venv, 'bin'))
        os.makedirs(os.path.join(self.venv, 'master'))
        for name in ('python', 'pip', 'buildbot', 'buildbot-worker', 'gunicorn'):
            path = os.path.join(self.venv, 'bin', name)
            with open(path, 'w') as handle:
                handle.write(STUB)
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.env_file = os.path.join(self.tmp.name, 'settings.env')
        open(self.env_file, 'w').close()
        self.log = os.path.join(self.tmp.name, 'calls.log')
        self.env = dict(os.environ, CI_UI_VENV = self.venv, CI_ENV = self.env_file, STUB_LOG = self.log, HOME = self.tmp.name,
                        CI_UI_PID_FILE = os.path.join(self.tmp.name, 'ui.pid'),
                        CI_MASTER_DIR = os.path.join(self.venv, 'master'), CI_UI_BIND = '127.0.0.1:8020', CI_UI_WORKERS = '2')

    def calls(self):
        try:
            with open(self.log) as handle:
                return handle.read()
        except OSError:
            return ''

    def run_master(self, *args, running = True):
        """bin/master against the stand-in programs; `running` makes the master look alive (its pid file holds our own pid)."""
        pid_file = os.path.join(self.venv, 'master', 'twistd.pid')
        if running:
            with open(pid_file, 'w') as handle:
                handle.write(str(os.getpid()))
        elif os.path.exists(pid_file):
            os.remove(pid_file)
        with open(os.path.join(self.venv, 'master', 'master.cfg'), 'w') as handle:
            handle.write('# mine\n')
        subprocess.run([os.path.join(ROOT, 'bin', 'master'), *args, '--direct'], env = self.env, cwd = ROOT,
                       stdout = subprocess.PIPE, stderr = subprocess.PIPE)
        return [line.split()[0:2] for line in self.calls().strip().splitlines()]

    def test_stopping_the_master_then_removes_every_checkout(self):
        calls = self.run_master('stop')
        self.assertIn(['buildbot', 'stop'], calls)
        sweep = [c for c in self.calls().splitlines() if 'runner.py sweep' in c]
        self.assertEqual(len(sweep), 1)
        self.assertIn('--all', sweep[0])
        self.assertLess(self.calls().index('buildbot stop'), self.calls().index('runner.py sweep'))     # only after it has stopped

    def test_an_already_stopped_master_still_gets_its_leftovers_removed(self):
        self.run_master('stop', running = False)
        self.assertNotIn('buildbot stop', self.calls())
        self.assertIn('runner.py sweep --all', self.calls())

    def test_restarting_removes_the_checkouts_between_the_stop_and_the_start(self):
        self.run_master('restart')
        text = self.calls()
        self.assertLess(text.index('buildbot stop'), text.index('runner.py sweep --all'))
        self.assertLess(text.index('runner.py sweep --all'), text.index('buildbot start'))

    def test_reloading_keeps_the_checkouts_of_the_builds_that_go_on(self):
        self.run_master('reconfig')
        self.run_master('update')
        self.assertIn('buildbot reconfig', self.calls())
        self.assertNotIn('sweep', self.calls())

    def test_start_installs_master_cfg_when_the_folder_has_none(self):
        target = os.path.join(self.venv, 'master', 'master.cfg')
        self.assertFalse(os.path.exists(target))
        done = subprocess.run([os.path.join(ROOT, 'bin', 'master'), 'start', '--direct'], env = self.env, cwd = ROOT,
                              stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertTrue(os.path.exists(target), done.stdout + done.stderr)
        self.assertIn('installed master.cfg', done.stdout)
        self.assertIn('checkconfig', self.calls())
        self.assertIn('start', self.calls())

    def test_start_leaves_an_existing_master_cfg_alone(self):
        target = os.path.join(self.venv, 'master', 'master.cfg')
        with open(target, 'w') as handle:
            handle.write('# mine\n')
        subprocess.run([os.path.join(ROOT, 'bin', 'master'), 'start', '--direct'], env = self.env, cwd = ROOT,
                       stdout = subprocess.PIPE, stderr = subprocess.PIPE)
        with open(target) as handle:
            self.assertEqual(handle.read(), '# mine\n')

    def test_every_script_refuses_to_start_without_ci_env(self):
        """There is no default settings file: a script without CI_ENV stops and says so, before it does anything."""
        env = {k: v for k, v in self.env.items() if k != 'CI_ENV'}
        for script, args in (('master', ['status']), ('workers', ['status']), ('create-workers', []), ('delete-workers', []),
                             ('clean-worktrees', ['--dry-run']), ('prune-runs', ['--days', '1']), ('clear-queue', []),
                             ('run-ui', []), ('apply-update', [])):
            done = subprocess.run([os.path.join(ROOT, 'bin', script), *args], env = env, cwd = ROOT,
                                  stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
            self.assertNotEqual(done.returncode, 0, script)
            self.assertIn('CI_ENV is not set', done.stderr, script)
        self.assertEqual(self.calls(), '')


if __name__ == '__main__':
    unittest.main()

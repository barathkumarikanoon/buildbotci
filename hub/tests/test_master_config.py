import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from hub import repos
from hub.tests import fixtures

CI_DIR  = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILDBOT = os.path.join(os.path.dirname(sys.executable), 'buildbot')


@unittest.skipUnless(os.path.exists(BUILDBOT), 'Buildbot is not installed in this Python')
class MasterConfigTest(unittest.TestCase):
    """The real master.cfg, read by Buildbot's own checker: every repo profile becomes valid builders and schedulers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = os.path.join(self.tmp.name, 'results')
        os.makedirs(self.results)
        self.master = os.path.join(self.tmp.name, 'master')
        os.makedirs(self.master)
        shutil.copy(os.path.join(CI_DIR, 'hub', 'buildbot', 'master.cfg'), self.master)

    def environment(self):
        return dict(os.environ, BUILDBOT_DB_URL = 'sqlite:///' + os.path.join(self.tmp.name, 'bb.sqlite'),
                    BUILDBOT_WORKER_PASSWORD = 'w', BUILDBOT_ADMIN_PASSWORD = 'a', BUILDBOT_URL = 'http://localhost:8010/',
                    CI_BUILDBOT_USER = 'web', CI_BUILDBOT_PASSWORD = 'one',
                    BUILDBOT_WWW_PORT = '8010', BUILDBOT_WORKER_PORT = '9989', BUILDBOT_WWW_INTERFACE = '127.0.0.1',
                    BUILDBOT_WORKER_INTERFACE = '127.0.0.1', BUILDBOT_ADMIN_USER = 'admin', CI_UI_SITE_NAME = 'Test CI',
                    CI_UI_URL = 'http://localhost:8020',
                    CI_BUILDBOT_URL = 'http://localhost:8010/', CI_DIR = CI_DIR, CI_RESULTS_DIR = self.results,
                    CI_WORKERS_DIR = os.path.join(self.tmp.name, 'workers'))

    def check(self, *configs):
        repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), list(configs))
        env = dict(os.environ, BUILDBOT_DB_URL = 'sqlite:///' + os.path.join(self.tmp.name, 'bb.sqlite'),
                   BUILDBOT_WORKER_PASSWORD = 'w', BUILDBOT_ADMIN_PASSWORD = 'a', BUILDBOT_URL = 'http://localhost:8010/',
                    CI_BUILDBOT_USER = 'web', CI_BUILDBOT_PASSWORD = 'one',
                    BUILDBOT_WWW_PORT = '8010', BUILDBOT_WORKER_PORT = '9989', BUILDBOT_WWW_INTERFACE = '127.0.0.1',
                    BUILDBOT_WORKER_INTERFACE = '127.0.0.1', BUILDBOT_ADMIN_USER = 'admin', CI_UI_SITE_NAME = 'Test CI',
                    CI_UI_URL = 'http://localhost:8020',
                   CI_BUILDBOT_URL = 'http://localhost:8010/', CI_DIR = CI_DIR, CI_RESULTS_DIR = self.results,
                   CI_WORKERS_DIR = os.path.join(self.tmp.name, 'workers'))
        done = subprocess.run([BUILDBOT, 'checkconfig', self.master], env = env, cwd = self.tmp.name,
                              stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        return done.returncode, done.stdout.decode()

    def test_the_ui_account_may_cancel_a_queued_build_request(self):
        """Buildbot sends the cancelling of a queued request as `cancel`; its own stop rule only knows `stop`, which
        left the web UI's account (role forcers) refused with "you need to have role 'admins'"."""
        probe = ("ns = {'__file__': 'master.cfg'}\n"
                 "exec(compile(open('%s').read(), 'master.cfg', 'exec'), ns)\n"
                 "rules = ns['BuildmasterConfig']['www']['authz'].allowRules\n"
                 "stop = [r for r in rules if hasattr(r, 'match_BuildRequestEndpoint_stop')][0]\n"
                 "assert stop.role == 'forcers', stop.role\n"
                 "assert stop.match_BuildRequestEndpoint_cancel.__func__ is stop.match_BuildRequestEndpoint_stop.__func__\n"
                 "print('ok')\n") % os.path.join(self.master, 'master.cfg')
        repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), [])
        done = subprocess.run([sys.executable, '-c', probe], env = self.environment(), cwd = self.tmp.name,
                              stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout.decode())

    def test_the_website_account_is_required_and_has_its_own_name_and_password(self):
        """The website signs in with CI_BUILDBOT_USER and CI_BUILDBOT_PASSWORD; nothing stands in for them, and the
        account cannot take the administrator's name."""
        probe = ("ns = {'__file__': 'master.cfg'}\n"
                 "exec(compile(open('%s').read(), 'master.cfg', 'exec'), ns)\n"
                 "print(sorted(ns['users'].items()))\n") % os.path.join(self.master, 'master.cfg')
        repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), [])

        def accounts(**extra):
            env = self.environment()
            for name in ('CI_BUILDBOT_USER', 'CI_BUILDBOT_PASSWORD'):
                env.pop(name, None)
            env.update(extra)
            done = subprocess.run([sys.executable, '-c', probe], env = env, cwd = self.tmp.name,
                                  stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
            return done.returncode, done.stdout.decode().strip()

        self.assertEqual(accounts(CI_BUILDBOT_USER = 'web', CI_BUILDBOT_PASSWORD = 'one'),
                         (0, "[('admin', 'a'), ('web', 'one')]"))
        code, text = accounts(CI_BUILDBOT_USER = 'web')
        self.assertNotEqual(code, 0)
        self.assertIn('CI_BUILDBOT_PASSWORD is not set', text)
        code, text = accounts(CI_BUILDBOT_PASSWORD = 'one')
        self.assertNotEqual(code, 0)
        self.assertIn('CI_BUILDBOT_USER is not set', text)
        code, text = accounts(CI_BUILDBOT_USER = 'admin', CI_BUILDBOT_PASSWORD = 'one')
        self.assertNotEqual(code, 0)
        self.assertIn('needs an account of its own', text)

    def test_every_branch_gets_its_own_nightly_and_force_scheduler(self):
        config = fixtures.repo_config(self.tmp.name, key = 'egazette', adapter = 'command', options = {'checks': 'a.b | true'},
                                      workers = ['e1'], cron_hour = '21', cron_minute = '0', max_shards = 2, branches = [
            repos.BranchConfig('main'), repos.BranchConfig('release/1.0', cron_hour = '3', cron_minute = '30'),
            repos.BranchConfig('dev', scheduled = False)])
        repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), [config])
        probe = ("ns = {'__file__': 'master.cfg'}\n"
                 "exec(compile(open('%s').read(), 'master.cfg', 'exec'), ns)\n"
                 "import json\n"
                 "out = {}\n"
                 "for s in ns['BuildmasterConfig']['schedulers']:\n"
                 "    out[s.name] = [s._config_kwargs.get('hour'), s._config_kwargs.get('minute')] if 'nightly' in s.name else s.__class__.__name__\n"
                 "print(json.dumps(out))\n") % os.path.join(self.master, 'master.cfg')
        done = subprocess.run([sys.executable, '-c', probe], env = self.environment(), cwd = self.tmp.name,
                              stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout.decode())
        found = __import__('json').loads(done.stdout.decode().strip().splitlines()[-1])
        self.assertEqual(found['egazette-nightly-main'], [21, 0])
        self.assertEqual(found['egazette-nightly-release_1_0'], [3, 30])
        self.assertNotIn('egazette-nightly-dev', found)
        for branch in ('main', 'release_1_0', 'dev'):
            self.assertEqual(found['force-egazette-' + branch], 'ForceScheduler')
        self.assertNotIn('force-egazette', found)

    def test_dependencies_are_installed_in_the_run_and_in_every_module_build_before_the_tests(self):
        """With a dependencies file set, the run build installs after its checkout (and only when the run goes on), each module
        build installs before its tests, and a failed install only warns. Without the setting there is no such step."""
        probe = ("ns = {'__file__': 'master.cfg'}\n"
                 "exec(compile(open('%s').read(), 'master.cfg', 'exec'), ns)\n"
                 "import json\n"
                 "out = {}\n"
                 "for b in ns['BuildmasterConfig']['builders']:\n"
                 "    names = [sf.kwargs['name'] for sf in b.factory.steps if 'name' in sf.kwargs]\n"
                 "    step = [sf for sf in b.factory.steps if sf.kwargs.get('name') == 'install dependencies']\n"
                 "    out[b.name] = [names, [[sf.kwargs.get('haltOnFailure'), sf.kwargs.get('flunkOnFailure'), 'doStepIf' in sf.kwargs] for sf in step]]\n"
                 "print(json.dumps(out))\n") % os.path.join(self.master, 'master.cfg')

        def steps(**overrides):
            config = fixtures.repo_config(self.tmp.name, key = 'egazette', adapter = 'command', options = {'checks': 'a.b | true'},
                                          workers = ['e1'], **overrides)
            repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), [config])
            done = subprocess.run([sys.executable, '-c', probe], env = self.environment(), cwd = self.tmp.name,
                                  stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
            self.assertEqual(done.returncode, 0, done.stdout.decode())
            return __import__('json').loads(done.stdout.decode().strip().splitlines()[-1])

        found = steps(requirements_files = ['requirements.txt', 'deploy/dev.txt'])
        run, shard = found['egazette-run'], found['egazette-shard']
        self.assertEqual(run[0].index('install dependencies'), run[0].index('checkout') + 1)
        self.assertEqual(run[0].index('plan'), run[0].index('install dependencies') + 1)
        self.assertEqual(run[1], [[False, False, True]])                       # does not stop the run, and only when the run goes on
        self.assertEqual(shard[0][:2], ['checkout', 'install dependencies'])
        self.assertLess(shard[0].index('install dependencies'), shard[0].index('module'))
        self.assertEqual(shard[1], [[False, False, True]])
        none = steps()
        self.assertNotIn('install dependencies', none['egazette-run'][0] + none['egazette-shard'][0])

    def test_a_builds_checkout_is_released_whatever_happened(self):
        """A run stopped while `git fetch origin` was still going never got to say what it would do (`sync_action`), and
        its checkout and folder were then left behind. The steps that remove them must not wait for that."""
        config = fixtures.repo_config(self.tmp.name, key = 'egazette', adapter = 'command', options = {'checks': 'a.b | true'},
                                      workers = ['e1'])
        repos.save_snapshot(os.path.join(self.results, repos.SNAPSHOT_NAME), [config])
        probe = ("ns = {'__file__': 'master.cfg'}\n"
                 "exec(compile(open('%s').read(), 'master.cfg', 'exec'), ns)\n"
                 "import json\n"
                 "out = {}\n"
                 "for b in ns['BuildmasterConfig']['builders']:\n"
                 "    out[b.name] = {sf.kwargs['name']: [bool(sf.kwargs.get('alwaysRun')), 'doStepIf' in sf.kwargs]\n"
                 "                   for sf in b.factory.steps if sf.kwargs.get('name') in ('release checkout', 'clean up')}\n"
                 "print(json.dumps(out))\n") % os.path.join(self.master, 'master.cfg')
        done = subprocess.run([sys.executable, '-c', probe], env = self.environment(), cwd = self.tmp.name,
                              stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout.decode())
        found = __import__('json').loads(done.stdout.decode().strip().splitlines()[-1])
        self.assertEqual(found['egazette-run'], {'release checkout': [True, False], 'clean up': [True, False]})   # always runs, no condition
        self.assertEqual(found['egazette-shard'], {'release checkout': [True, False]})

    def test_an_empty_installation_still_starts(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_repos_of_every_suite_type_and_their_own_workers_load_together(self):
        code, out = self.check(
            fixtures.repo_config(self.tmp.name, options = {'env_profile': 'local', 'profile_file': '/x/y.env'}, max_parallel = 2),
            fixtures.repo_config(self.tmp.name, key = 'egazette', adapter = 'command', options = {'checks': 'a.b | true'}, workers = ['eg-1', 'eg-2', 'eg-3'],
                                 cron_hour = '3,15', cron_minute = '*/20', branches = [repos.BranchConfig('master'), repos.BranchConfig('release/1.0', scheduled = False)]),
            fixtures.repo_config(self.tmp.name, key = 'legal-chatbot', adapter = 'pytest', options = {'paths': 'tests'}, workers = ['lc-1'], schedule = False, max_shards = 4))
        self.assertEqual(code, 0, out)

    def test_a_worker_shared_by_two_repos_is_refused(self):
        code, out = self.check(fixtures.repo_config(self.tmp.name, workers = ['w1']),
                               fixtures.repo_config(self.tmp.name, key = 'egazette', adapter = 'command', workers = ['w1']))
        self.assertNotEqual(code, 0)
        self.assertIn('used by two repository profiles', out)


if __name__ == '__main__':
    unittest.main()

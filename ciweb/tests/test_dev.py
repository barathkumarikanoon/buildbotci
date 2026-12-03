import os
import subprocess
import sys
import tempfile
from unittest import mock

from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from ciweb import envfile
from ciweb.management.commands.runserver import Command, is_loopback


class EnvFileTest(SimpleTestCase):
    def test_it_reads_exports_quotes_comments_and_blank_lines(self):
        values = envfile.parse("# a comment\n\nexport A='one two'\nB=\"three\"\nexport C=four\n  export D = nope\nnot a setting\n")
        self.assertEqual(values, {'A': 'one two', 'B': 'three', 'C': 'four'})

    def test_it_expands_variables_the_way_a_shell_does(self):
        with mock.patch.dict(os.environ, {'HOME': '/home/me', 'WHO': 'x'}):
            values = envfile.parse("export A=\"$HOME/results\"\nexport B='$HOME/results'\nexport C=$HOME/results\nexport D=~/results\n")
        self.assertEqual(values, {'A': '/home/me/results', 'B': '$HOME/results', 'C': '/home/me/results', 'D': '/home/me/results'})

    def test_passwords_with_special_characters_survive(self):
        values = envfile.parse("export P='a$b!c d#e&f'\n")
        self.assertEqual(values['P'], 'a$b!c d#e&f')

    def test_loading_never_overrides_what_is_already_set_and_never_runs_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'env')
            with open(path, 'w') as handle:
                handle.write("export CIWEB_T_ONE='from file'\nexport CIWEB_T_TWO='from file'\nexport CIWEB_T_THREE=$(touch %s/ran)\n" % tmp)
            with mock.patch.dict(os.environ, {'CIWEB_T_ONE': 'already set'}):
                envfile.load(path)
                self.assertEqual(os.environ['CIWEB_T_ONE'], 'already set')
                self.assertEqual(os.environ['CIWEB_T_TWO'], 'from file')
                self.assertFalse(os.path.exists(os.path.join(tmp, 'ran')))
            os.environ.pop('CIWEB_T_TWO', None)
            os.environ.pop('CIWEB_T_THREE', None)

    def test_settings_already_set_in_the_terminal_that_differ_from_the_file_are_reported_by_name_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'env')
            with open(path, 'w') as handle:
                handle.write("export CIWEB_T_SAME='1'\nexport CIWEB_T_DIFF='from file'\nexport CIWEB_T_NEW='x'\n")
            with mock.patch.dict(os.environ, {'CIWEB_T_SAME': '1', 'CIWEB_T_DIFF': 'from terminal'}):
                envfile.load(path)
                self.assertEqual(envfile.CONFLICTS, ['CIWEB_T_DIFF'])
                self.assertEqual(os.environ['CIWEB_T_DIFF'], 'from terminal')
            os.environ.pop('CIWEB_T_NEW', None)
            envfile.load('/nonexistent/file.env')
            self.assertEqual(envfile.CONFLICTS, [])

    def test_a_missing_file_is_fine(self):
        self.assertEqual(envfile.load('/nonexistent/file.env'), {})

    def test_the_settings_file_has_no_default_name(self):
        with mock.patch.dict(os.environ, clear = True):
            with self.assertRaises(envfile.SettingsFileNotNamed) as caught:
                envfile.load()
        self.assertIn('CI_ENV is not set', str(caught.exception))
        with mock.patch.dict(os.environ, {'CI_ENV': '/nonexistent/file.env'}):
            self.assertEqual(envfile.load(), {})


class RunserverTest(SimpleTestCase):
    def test_only_local_addresses_count_as_local(self):
        for addr in ('127.0.0.1', 'localhost', '::1', '[::1]', ''):
            self.assertTrue(is_loopback(addr), addr)
        for addr in ('0.0.0.0', '192.168.0.160', '10.1.2.3', 'example.com'):
            self.assertFalse(is_loopback(addr), addr)

    def command(self, addrport):
        with mock.patch('django.contrib.staticfiles.management.commands.runserver.Command.handle', return_value = 'started') as parent:
            return Command().handle(addrport = addrport), parent

    @override_settings(DEBUG = True)
    def test_debug_pages_are_never_exposed_beyond_this_machine(self):
        for addrport in ('0.0.0.0:8020', '192.168.0.160:8020', '0.0.0.0'):
            with self.assertRaisesMessage(CommandError, 'must not be exposed'):
                self.command(addrport)
        for addrport in ('127.0.0.1:8020', '8020', None, 'localhost:9000', '[::1]:8020'):
            result, parent = self.command(addrport)
            self.assertEqual(result, 'started')

    @override_settings(DEBUG = True, BRANCHES = ('main', '2026', 'buildbotci'))
    def test_it_says_which_repos_it_serves_and_warns_about_stale_terminal_settings(self):
        import io
        out = io.StringIO()
        with mock.patch.object(envfile, 'CONFLICTS', ['CI_BRANCHES', 'CI_UI_SECRET']), \
                mock.patch('django.contrib.staticfiles.management.commands.runserver.Command.inner_run', return_value = None):
            command = Command(stdout = out)
            command.inner_run(addrport = '127.0.0.1:8020')
        text = out.getvalue()
        self.assertIn('Repository profiles:', text)
        self.assertIn('CI_BRANCHES, CI_UI_SECRET', text)
        self.assertIn('unset CI_BRANCHES CI_UI_SECRET', text)

    @override_settings(DEBUG = False)
    def test_without_debug_any_address_is_allowed(self):
        self.assertEqual(self.command('0.0.0.0:8020')[0], 'started')


# Every setting the website needs; the ones the test varies are changed per call.
WEBSITE_SETTINGS = dict(
    CI_UI_SECRET = 'x', CI_UI_DB_URL = 'sqlite://', CI_UI_DB_SCHEMA = '', CI_RESULTS_DIR = '/tmp/results',
    CI_WORKERS_DIR = '/tmp/workers', CI_BUILDBOT_URL = 'http://127.0.0.1:8010/', CI_BUILDBOT_USER = 'web',
    CI_BUILDBOT_PASSWORD = 'p', CI_UI_URL = 'http://127.0.0.1:8020', CI_UI_ALLOWED_HOSTS = '', CI_UI_DEBUG = '0',
    CI_UI_SITE_NAME = 'Test CI', CI_UI_LOG_LEVEL = 'INFO', TZ = 'UTC', CI_UI_SECURE_COOKIES = '0',
    CI_UI_BEHIND_PROXY = '0', CI_UI_HSTS_SECONDS = '0', CI_UI_SSL_REDIRECT = '0', CI_SMTP_HOST = '', CI_SMTP_PORT = '587',
    CI_SMTP_USER = '', CI_SMTP_PASSWORD = '', CI_SMTP_FROM = '', CI_SMTP_SECURITY = 'starttls',
    CI_AUTO_START_WORKERS = '1', CI_AUTO_CREATE_WORKERS = '1')


class SettingsTest(SimpleTestCase):
    def settings_for(self, argv = ('gunicorn',), drop = (), **extra):
        code = ("import sys; sys.argv = %r\nfrom ciweb import settings\n"
                "print(settings.DEBUG, settings.TESTING)" % (list(argv),))
        env = {k: v for k, v in os.environ.items() if not k.startswith(('CI_', 'BUILDBOT_'))}
        env.update(WEBSITE_SETTINGS, CI_ENV = '/nonexistent', PYTHONPATH = os.getcwd(), **extra)
        for name in drop:
            env.pop(name, None)
        return subprocess.run([sys.executable, '-c', code], env = env, stdout = subprocess.PIPE, stderr = subprocess.PIPE)

    def values(self, *args, **kwargs):
        done = self.settings_for(*args, **kwargs)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done.stdout.decode().split()

    def test_debug_is_set_by_the_settings_file_and_never_by_the_command(self):
        for argv in (['manage.py', 'runserver'], ['gunicorn'], ['manage.py', 'migrate']):
            self.assertEqual(self.values(argv, CI_UI_DEBUG = '0'), ['False', 'False'])
            self.assertEqual(self.values(argv, CI_UI_DEBUG = '1'), ['True', 'False'])

    def test_a_missing_setting_stops_the_website_and_names_the_setting(self):
        for name in sorted(WEBSITE_SETTINGS):
            done = self.settings_for(drop = [name])
            self.assertNotEqual(done.returncode, 0, name)
            self.assertIn('%s is not set' % name, done.stderr.decode(), name)

    def test_a_setting_that_switches_a_feature_off_may_be_empty_but_not_missing(self):
        for name in ('CI_UI_ALLOWED_HOSTS', 'CI_UI_DB_SCHEMA', 'CI_SMTP_HOST', 'CI_SMTP_USER', 'CI_SMTP_PASSWORD', 'CI_SMTP_FROM'):
            self.assertEqual(self.values(**{name: ''}), ['False', 'False'], name)
        for name in ('CI_UI_URL', 'CI_UI_DEBUG', 'CI_SMTP_PORT', 'TZ'):
            self.assertNotEqual(self.settings_for(**{name: ''}).returncode, 0, name)

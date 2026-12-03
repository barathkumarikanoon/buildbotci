import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest

from hub import repos
from hub.commands import install
from hub.tests import fixtures


class RequirementsPathTest(unittest.TestCase):
    def test_several_files_are_read_inside_the_checkout_in_the_order_given(self):
        config = fixtures.repo_config('/x', requirements_files = 'requirements.txt\n./deps//dev.txt, extra.txt\n# not this\nrequirements.txt\n')
        self.assertEqual(config.requirements_files, ['requirements.txt', './deps//dev.txt', 'extra.txt'])
        self.assertEqual(config.requirements_paths('/work/tree'), ['/work/tree/requirements.txt', '/work/tree/deps/dev.txt', '/work/tree/extra.txt'])

    def test_a_list_is_cleaned_the_same_way(self):
        self.assertEqual(fixtures.repo_config('/x', requirements_files = [' a.txt ', '', 'a.txt', 'b.txt']).requirements_files, ['a.txt', 'b.txt'])

    def test_only_paths_inside_the_repository_are_allowed(self):
        for good in ('', 'requirements.txt', 'deploy/requirements.txt', './requirements.txt'):
            self.assertIsNone(repos.requirements_problem(good), good)
        for bad in ('/srv/deps.txt', '~/deps.txt', '$HOME/deps.txt', '../deps.txt', 'a/../../deps.txt'):
            self.assertIn('inside the repository', repos.requirements_problem(bad), bad)
            problems = repos.validate(fixtures.repo_config('/x', requirements_files = ['requirements.txt', bad]))
            self.assertEqual([name for name, _ in problems if name == 'requirements_files'], ['requirements_files'], bad)

    def test_nothing_set_means_no_paths(self):
        self.assertEqual(fixtures.repo_config('/x').requirements_paths('/work/tree'), [])
        data = fixtures.repo_config('/x').to_dict()
        del data['requirements_files']
        self.assertEqual(repos.RepoConfig.from_dict(data).requirements_files, [])


class InstallCommandTest(unittest.TestCase):
    """The real pip, offline: an empty file installs nothing and succeeds; a package that cannot be found fails."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = os.path.join(self.tmp.name, 'results')
        os.makedirs(self.results)
        self.tree = os.path.join(self.tmp.name, 'tree')
        os.makedirs(self.tree)

    def run_install(self, **overrides):
        config = fixtures.repo_config(self.tmp.name, python = sys.executable, **overrides)
        path = fixtures.write_profiles(self.results, config)
        args = argparse.Namespace(repo = config.key, profiles_file = path, tree = self.tree, results_dir = self.results)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            from unittest import mock
            with mock.patch('hub.commands.context.Context.verify'):
                code = install.cmd_install(args)
        return code, out.getvalue()

    def write(self, name, text):
        with open(os.path.join(self.tree, name), 'w') as handle:
            handle.write(text)

    def test_without_a_setting_nothing_is_installed(self):
        code, out = self.run_install()
        self.assertEqual(code, 0)
        self.assertIn('nothing to install', out)

    def test_a_missing_file_fails_and_names_it(self):
        code, out = self.run_install(requirements_files = 'requirements.txt')
        self.assertEqual(code, 1)
        self.assertIn(os.path.join(self.tree, 'requirements.txt'), out)

    def test_an_empty_file_installs_nothing_and_succeeds(self):
        self.write('requirements.txt', '# nothing needed\n')
        code, out = self.run_install(requirements_files = 'requirements.txt')
        self.assertEqual(code, 0, out)
        self.assertIn('pip install finished with exit code 0', out)

    def test_every_file_goes_to_one_pip_run_and_a_missing_one_is_named_but_does_not_stop_the_others(self):
        self.write('a.txt', '# nothing\n')
        self.write('b.txt', '# nothing\n')
        code, out = self.run_install(requirements_files = 'a.txt\nmissing.txt\nb.txt')
        self.assertEqual(out.count('$ '), 1, out)
        self.assertIn('-r %s -r %s' % (os.path.join(self.tree, 'a.txt'), os.path.join(self.tree, 'b.txt')), out)
        self.assertIn('dependencies file not found: %s' % os.path.join(self.tree, 'missing.txt'), out)
        self.assertIn('exit code 0', out)                                     # pip itself was fine ...
        self.assertEqual(code, 1)                                             # ... but the step still warns about the missing file

    def test_when_no_file_exists_pip_is_not_run(self):
        code, out = self.run_install(requirements_files = 'one.txt\ntwo.txt')
        self.assertEqual(code, 1)
        self.assertNotIn('$ ', out)

    def test_a_package_that_cannot_be_found_fails(self):
        self.write('requirements.txt', '--no-index\nno-such-package-for-the-ci-tests\n')
        code, out = self.run_install(requirements_files = 'requirements.txt')
        self.assertEqual(code, 1)
        self.assertIn('exit code', out)

    def test_each_environment_has_its_own_lock_file(self):
        self.assertEqual(install.lock_path('/a/bin/python'), install.lock_path('/a/bin/python'))
        self.assertNotEqual(install.lock_path('/a/bin/python'), install.lock_path('/b/bin/python'))


if __name__ == '__main__':
    unittest.main()

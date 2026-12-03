import contextlib
import io
import os
import sys
import tempfile
import unittest

from hub.adapters import ADAPTERS, adapter_class, make_adapter
from hub.adapters.command import CommandAdapter, parse_checks
from hub.adapters.pytest_suite import test_id
from hub.execution import execute_test
from hub.tests import fixtures


def read(path):
    with open(path) as handle:
        return handle.read()


def repo_with(kind, options, root):
    return fixtures.repo_config(root, key = kind, adapter = kind, options = options, python = sys.executable,
                                repo_dir = os.path.join(root, 'clone'))


class RegistryTest(unittest.TestCase):
    def test_an_unknown_kind_is_explained(self):
        with self.assertRaises(SystemExit) as caught:
            adapter_class('nope')
        self.assertIn('command', str(caught.exception))

    def test_every_adapter_describes_itself_for_the_form(self):
        for kind, cls in ADAPTERS.items():
            self.assertEqual(cls.kind, kind)
            self.assertTrue(cls.label and cls.summary, kind)
            self.assertEqual(len({f.name for f in cls.fields}), len(cls.fields), kind)


class OptionsTest(unittest.TestCase):
    def test_defaults_fill_what_is_missing_and_unknown_settings_are_dropped(self):
        options = CommandAdapter.with_defaults({'compare': 'golden', 'bogus': 1})
        self.assertEqual((options['compare'], options['cwd'], options['timeout']), ('golden', '.', 1800))
        self.assertNotIn('bogus', options)

    def test_required_numbers_and_choices_are_checked(self):
        options, problems = CommandAdapter.clean_options({'checks': '', 'compare': 'magic', 'timeout': 'ten', 'expected_exit': '0'})
        self.assertEqual(sorted(problems), ['checks', 'compare', 'timeout'])
        options, problems = CommandAdapter.clean_options({'checks': 'a | true', 'compare': 'exit', 'timeout': '60', 'expected_exit': '2'})
        self.assertEqual(problems, {})
        self.assertEqual((options['timeout'], options['expected_exit']), (60, 2))

    def test_folders_cannot_leave_the_checkout(self):
        _, problems = CommandAdapter.clean_options({'checks': 'a | true', 'cwd': '../x'})
        self.assertIn('cwd', problems)
        _, problems = CommandAdapter.clean_options({'checks': 'a | true', 'golden_dir': '/etc'})
        self.assertIn('golden_dir', problems)

    def test_a_bad_check_line_is_reported_on_the_checks_field(self):
        _, problems = CommandAdapter.clean_options({'checks': 'no separator here'})
        self.assertIn('line 1', problems['checks'])

    def test_the_environment_profile_is_optional_and_empty_means_local(self):
        options, problems = ADAPTERS['comparison'].clean_options({'env_profile': ''})
        self.assertNotIn('env_profile', problems)                       # it is optional
        self.assertEqual(options['env_profile'], 'local')               # empty means the default, never an empty name
        self.assertEqual(ADAPTERS['comparison'].clean_options({'env_profile': ' staging '})[0]['env_profile'], 'staging')


class ParseChecksTest(unittest.TestCase):
    def test_lines_make_checks(self):
        self.assertEqual(parse_checks('# c\nsmoke.import | python -c "a | b"\n\nlint | ruff .\n'),
                         [('smoke.import', 'python -c "a | b"'), ('lint', 'ruff .')])

    def test_bad_lines_and_duplicates_are_refused(self):
        for text in ('onlyname', '| cmd', 'name |', 'bad name | x', '../x | y', 'a | x\na | y'):
            with self.assertRaises(ValueError, msg = text):
                parse_checks(text)


class CommandSuiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tree = os.path.join(self.tmp.name, 'clone')
        os.makedirs(os.path.join(self.tree, 'expected'))
        with open(os.path.join(self.tree, 'expected', 'g.same.txt'), 'w') as handle:
            handle.write('hello\nworld\n')
        with open(os.path.join(self.tree, 'expected', 'g.differs.txt'), 'w') as handle:
            handle.write('one\ntwo\nthree\n')

    def adapter(self, **options):
        base = {'checks': 'smoke.ok | echo fine\nsmoke.bad | exit 3\nsmoke.slow | sleep 5', 'timeout': 1}
        base.update(options)
        return make_adapter(repo_with('command', base, self.tmp.name), self.tree)

    def run_one(self, adapter, test_id):
        entry = {t['id']: t for t in adapter.catalog()['tests']}[test_id]
        tdir = os.path.join(self.tmp.name, 'out', test_id)
        with contextlib.redirect_stdout(io.StringIO()):
            return execute_test(adapter, adapter.open(), entry, tdir), tdir

    def test_the_catalog_groups_checks_into_modules(self):
        catalog = self.adapter(checks = 'a.x | true\na.y | true\nplain | true').catalog()
        self.assertEqual(sorted(catalog['modules']), ['a', 'checks'])
        self.assertEqual([(t['id'], t['module'], t['name']) for t in catalog['tests']], [('a.x', 'a', 'x'), ('a.y', 'a', 'y'), ('plain', 'checks', 'plain')])

    def test_a_check_passes_on_the_expected_exit_code(self):
        result, tdir = self.run_one(self.adapter(), 'smoke.ok')
        self.assertEqual(result['status'], 'passed')
        self.assertIn('fine', read(os.path.join(tdir, 'log.txt')))
        self.assertFalse(os.path.exists(os.path.join(tdir, 'actual')))

    def test_another_exit_code_fails_and_keeps_the_output(self):
        result, tdir = self.run_one(self.adapter(), 'smoke.bad')
        self.assertEqual((result['status'], result['reason']), ('failed', 'Exited with code 3 instead of 0'))
        self.assertTrue(os.path.exists(os.path.join(tdir, 'actual')))

    def test_the_expected_exit_code_can_be_changed(self):
        result, _ = self.run_one(self.adapter(expected_exit = 3), 'smoke.bad')
        self.assertEqual(result['status'], 'passed')

    def test_a_check_that_takes_too_long_is_an_error_and_is_stopped(self):
        result, _ = self.run_one(self.adapter(), 'smoke.slow')
        self.assertEqual(result['status'], 'error')
        self.assertIn('Timed out', result['reason'])

    def test_checks_run_in_the_environment_of_the_repo(self):
        adapter = make_adapter(fixtures.repo_config(self.tmp.name, key = 'command', adapter = 'command', python = sys.executable,
                               repo_dir = self.tree, env = {'MY_SETTING': 'from-the-profile'},
                               options = {'checks': 'env | echo $MY_SETTING $CI_REPO'}), self.tree)
        result, tdir = self.run_one(adapter, 'env')
        self.assertIn('from-the-profile command', read(os.path.join(tdir, 'log.txt')))

    def golden(self, **kw):
        return self.adapter(compare = 'golden', checks = 'g.same | printf "hello\\nworld\\n"\ng.differs | printf "one\\nTWO\\nthree\\n"\ng.new | echo x', **kw)

    def test_golden_mode_passes_when_the_output_equals_the_file(self):
        result, _ = self.run_one(self.golden(), 'g.same')
        self.assertEqual(result['status'], 'passed')

    def test_golden_mode_shows_a_diff_like_a_diff_based_suite(self):
        result, tdir = self.run_one(self.golden(), 'g.differs')
        self.assertEqual((result['status'], result['diff']['hunks']), ('failed', 1))
        self.assertIn('+TWO', read(os.path.join(tdir, 'diff.txt')))
        self.assertEqual(read(os.path.join(tdir, 'expected')), 'one\ntwo\nthree\n')
        self.assertEqual(read(os.path.join(tdir, 'actual')), 'one\nTWO\nthree\n')

    def test_golden_mode_without_a_file_has_no_baseline_and_says_how_to_make_one(self):
        result, _ = self.run_one(self.golden(), 'g.new')
        self.assertEqual(result['status'], 'no_expected')
        self.assertIn('expected/g.new.txt', result['baseline'][0])

    def test_it_can_say_how_to_run_a_check_by_hand(self):
        result, _ = self.run_one(self.adapter(), 'smoke.ok')
        self.assertEqual(result['reproduce'], 'cd .\necho fine')


class PytestSuiteTest(unittest.TestCase):
    def test_ids_are_safe_folder_names_and_unique(self):
        taken = set()
        first = test_id('tests/test_chat.py::TestBot::test_a[x y/z]', taken)
        again = test_id('tests/test_chat.py::TestBot::test_a[x y/z]', taken)
        self.assertEqual(first[1:], ('tests.test_chat', 'TestBot.test_a_x_y_z_'))
        self.assertRegex(first[0], r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
        self.assertNotEqual(first[0], again[0])

    def test_very_long_names_are_shortened(self):
        ident, _, _ = test_id('tests/t.py::' + 'x' * 400, set())
        self.assertLessEqual(len(ident), 128)

    def test_collecting_and_running_real_pytest_tests(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest('pytest is not installed in this Python')
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, 'clone')
            os.makedirs(os.path.join(tree, 'tests'))
            with open(os.path.join(tree, 'tests', 'test_a.py'), 'w') as handle:
                handle.write('def test_good():\n    assert 1\n\ndef test_bad():\n    assert 1 == 2, "nope"\n')
            adapter = make_adapter(repo_with('pytest', {'paths': 'tests'}, tmp), tree)
            catalog = adapter.catalog()
            self.assertEqual(sorted(t['id'] for t in catalog['tests']), ['tests.test_a.test_bad', 'tests.test_a.test_good'])
            statuses = {}
            for entry in catalog['tests']:
                with contextlib.redirect_stdout(io.StringIO()):
                    statuses[entry['id']] = execute_test(adapter, adapter.open(), entry, os.path.join(tmp, 'o', entry['id']))
            self.assertEqual(statuses['tests.test_a.test_good']['status'], 'passed')
            self.assertEqual(statuses['tests.test_a.test_bad']['status'], 'failed')
            self.assertIn('nope', statuses['tests.test_a.test_bad']['reason'])

    def test_a_suite_pytest_cannot_collect_is_an_error_with_the_reason(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest('pytest is not installed in this Python')
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, 'clone')
            os.makedirs(os.path.join(tree, 'tests'))
            with open(os.path.join(tree, 'tests', 'test_broken.py'), 'w') as handle:
                handle.write('import module_that_does_not_exist\n')
            with self.assertRaises(RuntimeError) as caught:
                make_adapter(repo_with('pytest', {'paths': 'tests'}, tmp), tree).catalog()
            self.assertIn('could not list', str(caught.exception))


class AdapterAliasTest(unittest.TestCase):
    def test_the_old_name_still_leads_to_the_renamed_type(self):
        from hub import repos
        from hub.adapters import adapter_class
        from hub.tests import fixtures
        self.assertIs(adapter_class('indianlaw'), adapter_class('comparison'))
        old = repos.RepoConfig.from_dict(dict(fixtures.repo_config('/tmp').to_dict(), adapter = 'indianlaw'))
        self.assertEqual(old.adapter, 'comparison')


if __name__ == '__main__':
    unittest.main()


FAKE_CONVERTER = '''
import json, os, sys, time
base = sys.argv[1]
plan = json.load(open(os.path.join('plans', base + '.json')))
os.makedirs('out', exist_ok = True)
for name, text in plan.get('write', {}).items():
    with open(os.path.join('out', name), 'w') as handle:
        handle.write(text)
for name, text in plan.get('baseline', {}).items():          # a tool that writes a missing baseline itself, as some do
    with open(os.path.join('expected', name), 'w') as handle:
        handle.write(text)
time.sleep(plan.get('sleep', 0))
print('converted', base, sys.argv[2:])
sys.exit(plan.get('exit', 0))
'''


class FilesModeTest(unittest.TestCase):
    """Command checks in the files mode: each case of a list is a test, and the files its command writes are compared with the
    expected files that have the case's base name."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tree = os.path.join(self.tmp.name, 'clone')
        for folder in ('expected', 'plans', 'out'):
            os.makedirs(os.path.join(self.tree, folder))
        self.put('convert.py', FAKE_CONVERTER)
        self.put('cases.csv', 'filename,kind\nact1.pdf,acts\nsebi1.pdf,sebi\nplain.pdf,x\n')

    def put(self, name, text):
        path = os.path.join(self.tree, name)
        os.makedirs(os.path.dirname(path), exist_ok = True)
        with open(path, 'w') as handle:
            handle.write(text)

    def plan(self, base, **plan):
        import json
        self.put('plans/%s.json' % base, json.dumps(plan))

    def adapter(self, **options):
        import shlex
        base = {'compare': 'files', 'cases': 'cases.csv', 'case_command': '%s convert.py {name} {file} {list}' % shlex.quote(sys.executable),
                'output_dir': 'out', 'golden_dir': 'expected', 'timeout': 20}
        base.update(options)
        return make_adapter(repo_with('command', base, self.tmp.name), self.tree)

    def run_case(self, test_id, **options):
        adapter = self.adapter(**options)
        entry = {t['id']: t for t in adapter.catalog()['tests']}[test_id]
        tdir = os.path.join(self.tmp.name, 'out', test_id)
        with contextlib.redirect_stdout(io.StringIO()):
            return execute_test(adapter, adapter.open(), entry, tdir), tdir

    # ---- the list ----

    def test_each_row_of_the_csv_is_a_test_and_the_csv_is_its_module(self):
        catalog = self.adapter().catalog()
        self.assertEqual(sorted(catalog['modules']), ['cases'])
        self.assertEqual(catalog['modules']['cases']['source'], 'cases.csv')
        self.assertEqual([(t['id'], t['module'], t['name'], t['base']) for t in catalog['tests']],
                         [('cases.act1', 'cases', 'act1', 'act1'), ('cases.sebi1', 'cases', 'sebi1', 'sebi1'), ('cases.plain', 'cases', 'plain', 'plain')])
        self.assertEqual(catalog['tests'][0]['case'], 'act1.pdf')

    def test_several_lists_are_several_modules_that_run_on_their_own_workers(self):
        self.put('more/judgments.csv', 'filename\nj1.pdf\nj2.pdf\n')
        self.put('inputs/x.pdf', 'x')
        catalog = self.adapter(cases = 'cases.csv\nmore/judgments.csv\ninputs/*.pdf').catalog()
        self.assertEqual(sorted(catalog['modules']), ['cases', 'inputs', 'judgments'])
        self.assertEqual({t['id'] for t in catalog['tests'] if t['module'] != 'cases'}, {'judgments.j1', 'judgments.j2', 'inputs.x'})

    def test_a_module_name_never_has_a_dot_in_it(self):
        self.put('test.cases.csv', 'filename\na.pdf\n')
        catalog = self.adapter(cases = 'test.cases.csv').catalog()
        self.assertEqual([(t['id'], t['module']) for t in catalog['tests']], [('test_cases.a', 'test_cases')])

    def test_a_name_that_is_not_a_safe_identifier_is_made_one_and_the_real_name_is_kept(self):
        self.put('odd.csv', 'filename\nmy file (1).pdf\nmy file [1].pdf\n')
        tests = self.adapter(cases = 'odd.csv').catalog()['tests']
        self.assertEqual([t['id'] for t in tests], ['odd.my_file_1', 'odd.my_file_1-2'])
        self.assertEqual(tests[0]['base'], 'my file (1)')

    def test_the_catalog_says_which_cases_have_an_expected_file(self):
        self.put('expected/act1.html', 'x')
        self.put('expected/sebi1_scanned.html', 'x')
        has = {t['id']: t['has_expected'] for t in self.adapter().catalog()['tests']}
        self.assertEqual(has, {'cases.act1': True, 'cases.sebi1': True, 'cases.plain': False})

    def test_a_missing_list_is_said_in_plain_words(self):
        with self.assertRaisesRegex(RuntimeError, 'nope.csv is not in this checkout'):
            self.adapter(cases = 'nope.csv').catalog()

    # ---- the results ----

    def test_a_case_passes_when_every_expected_file_is_written_and_equal(self):
        self.put('expected/act1.html', '<p>a</p>\n')
        self.put('expected/act1.bluebell', 'B\n')
        self.plan('act1', write = {'act1.html': '<p>a</p>\n', 'act1.bluebell': 'B\n'})
        result, tdir = self.run_case('cases.act1')
        self.assertEqual((result['status'], result['reason']), ('passed', None))
        self.assertIn('converted act1 [\'act1.pdf\', \'cases.csv\']', read(os.path.join(tdir, 'log.txt')))   # {file} and {list} were filled in

    def test_one_file_that_differs_is_shown_as_a_difference(self):
        self.put('expected/act1.html', 'one\ntwo\nthree\n')
        self.plan('act1', write = {'act1.html': 'one\nTWO\nthree\n'})
        result, tdir = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('act1.html differs from the expected file', result['reason'])
        self.assertIn('1 hunk', result['reason'])
        self.assertIn('+TWO', read(os.path.join(tdir, 'diff.txt')))
        self.assertEqual(read(os.path.join(tdir, 'expected')), 'one\ntwo\nthree\n')
        self.assertEqual(read(os.path.join(tdir, 'actual')), 'one\nTWO\nthree\n')

    def test_when_several_files_differ_one_page_shows_them_all_and_names_the_ones_that_match(self):
        self.put('expected/act1.html', 'h1\n')
        self.put('expected/act1.bluebell', 'b1\n')
        self.put('expected/act1_scanned.html', 's1\n')
        self.plan('act1', write = {'act1.html': 'h2\n', 'act1.bluebell': 'b2\n', 'act1_scanned.html': 's1\n'})
        result, tdir = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('act1.bluebell, act1.html differ from the expected files', result['reason'])
        self.assertIn('1 file matches', result['reason'])
        text = read(os.path.join(tdir, 'diff.txt'))
        self.assertIn('+h2', text)
        self.assertIn('+b2', text)
        self.assertNotIn('s1', read(os.path.join(tdir, 'actual')))              # a file that matches is not repeated

    def test_a_case_without_an_expected_file_is_a_missing_baseline_even_if_the_command_writes_one(self):
        """Some tools create a missing baseline themselves and pass. That must not make the case pass in the CI: the expected
        files are read before the command runs."""
        self.plan('plain', write = {'plain.html': 'new\n'}, baseline = {'plain.html': 'new\n'})
        result, tdir = self.run_case('cases.plain')
        self.assertEqual(result['status'], 'no_expected')
        self.assertIn('No expected file for plain in expected; the command wrote plain.html', result['reason'])
        self.assertEqual(read(os.path.join(tdir, 'actual')), 'new\n')

    def test_a_file_written_that_has_no_expected_file_is_a_missing_baseline_for_that_file(self):
        self.put('expected/act1.html', 'a\n')
        self.plan('act1', write = {'act1.html': 'a\n', 'act1.bluebell': 'new\n'})
        result, _ = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'no_expected')
        self.assertIn('act1.bluebell was written but has no expected file', result['reason'])

    def test_an_expected_file_that_is_not_written_is_a_failure(self):
        self.put('expected/act1.html', 'a\n')
        self.put('expected/act1.bluebell', 'b\n')
        self.plan('act1', write = {'act1.html': 'a\n'})
        result, tdir = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('act1.bluebell was expected but not written', result['reason'])
        self.assertEqual(read(os.path.join(tdir, 'expected')), 'b\n')          # the one file involved, as it is
        self.assertEqual(read(os.path.join(tdir, 'actual')), '')                # and nothing was written in its place

    def test_a_command_that_writes_nothing_says_so_and_what_was_expected(self):
        self.put('expected/act1.html', 'a\n')
        self.plan('act1')
        result, _ = self.run_case('cases.act1')
        self.assertEqual((result['status'], result['reason']), ('failed', 'The command wrote no file for act1 in out (expected: act1.html)'))

    def test_a_failing_command_that_writes_nothing_reports_its_exit_code_too(self):
        self.plan('act1', exit = 2)
        result, _ = self.run_case('cases.act1')
        self.assertEqual((result['status'], result['reason']), ('failed', 'Exited with code 2 instead of 0, and wrote no file for act1 in out'))

    def test_a_command_that_exits_badly_when_it_finds_a_difference_still_shows_the_difference(self):
        """A test tool that compares by itself exits 1 on a difference: what the person needs is the difference, not the exit code."""
        self.put('expected/act1.html', 'old\n')
        self.plan('act1', write = {'act1.html': 'new\n'}, exit = 1)
        result, tdir = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('act1.html differs', result['reason'])
        self.assertIn('also exited with code 1 instead of 0', result['reason'])
        self.assertIn('+new', read(os.path.join(tdir, 'diff.txt')))

    def test_matching_files_do_not_hide_a_bad_exit_code(self):
        self.put('expected/act1.html', 'a\n')
        self.plan('act1', write = {'act1.html': 'a\n'}, exit = 3)
        result, _ = self.run_case('cases.act1')
        self.assertEqual((result['status'], result['reason']), ('failed', 'The files match, but the command exited with code 3 instead of 0'))

    def test_a_file_left_by_an_earlier_run_is_not_taken_for_this_ones(self):
        self.put('expected/act1.html', 'a\n')
        self.put('out/act1.html', 'a\n')                                           # stale: the command writes nothing this time
        self.plan('act1')
        result, _ = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('wrote no file', result['reason'])

    def test_a_file_of_another_case_with_a_similar_name_is_not_this_cases(self):
        self.put('expected/act1.html', 'a\n')
        self.put('expected/act10.html', 'other\n')
        self.plan('act1', write = {'act1.html': 'a\n', 'act10.html': 'DIFFERENT\n'})
        result, _ = self.run_case('cases.act1')
        self.assertEqual(result['status'], 'passed')

    def test_text_ignores_blank_space_at_the_ends_and_bytes_does_not(self):
        self.put('expected/act1.html', '<p>a</p>\n')
        self.plan('act1', write = {'act1.html': '\n<p>a</p>   '})
        self.assertEqual(self.run_case('cases.act1')[0]['status'], 'passed')
        self.assertEqual(self.run_case('cases.act1', match = 'bytes')[0]['status'], 'failed')

    def test_a_case_that_takes_too_long_is_an_error_and_is_stopped(self):
        self.plan('act1', sleep = 30)
        result, _ = self.run_case('cases.act1', timeout = 1)
        self.assertEqual(result['status'], 'error')
        self.assertIn('Timed out after 1 seconds', result['reason'])

    def test_a_name_from_the_csv_cannot_run_a_command(self):
        self.put('evil.csv', 'filename\nx; touch HACKED.pdf\n')
        self.plan('x; touch HACKED')
        self.run_case('evil.x_touch_HACKED', cases = 'evil.csv')
        self.assertFalse(os.path.exists(os.path.join(self.tree, 'HACKED')))
        self.assertFalse(os.path.exists(os.path.join(self.tree, 'out', 'HACKED')))

    def test_the_command_runs_in_the_folder_that_was_asked_for(self):
        self.put('sub/convert.py', FAKE_CONVERTER)
        self.put('sub/plans/act1.json', '{"write": {"act1.html": "in sub"}}')
        self.put('expected/act1.html', 'in sub')
        result, _ = self.run_case('cases.act1', cwd = 'sub', output_dir = 'sub/out')
        self.assertEqual(result['status'], 'passed')

    # ---- how to repeat a case, and how to make its baseline ----

    def test_the_case_can_be_repeated_by_hand_and_its_baseline_made(self):
        adapter = self.adapter()
        entry = {t['id']: t for t in adapter.catalog()['tests']}['cases.act1']
        self.assertIn('convert.py act1 act1.pdf cases.csv', adapter.reproduce(entry))
        self.assertTrue(adapter.reproduce(entry).startswith('cd .\n'))
        command, note = adapter.baseline_note(entry)
        self.assertIn('cp out/act1[!A-Za-z0-9]* expected/', command)
        self.assertIn('Review them before committing', note)

    def test_an_entry_without_its_case_is_read_from_the_list_again(self):
        adapter = self.adapter()
        self.assertEqual(adapter.case_of({'id': 'cases.sebi1'}), ('sebi1.pdf', 'sebi1', 'cases.csv'))
        with self.assertRaisesRegex(RuntimeError, 'no longer in the list'):
            adapter.case_of({'id': 'cases.gone'})


class FilesModeSettingsTest(unittest.TestCase):
    """What the form asks for depends on how a check passes."""

    def clean(self, **raw):
        return CommandAdapter.clean_options(raw)

    FILES = {'compare': 'files', 'cases': 'cases.csv', 'case_command': 'tool {name}', 'output_dir': 'out'}

    def test_the_checks_are_needed_unless_files_are_compared(self):
        self.assertEqual(self.clean()[1], {'checks': 'This setting is required.'})
        self.assertEqual(self.clean(compare = 'golden')[1], {'checks': 'This setting is required.'})
        self.assertEqual(self.clean(**self.FILES)[1], {})

    def test_comparing_files_needs_the_list_the_command_and_the_folder(self):
        _, problems = self.clean(compare = 'files')
        self.assertEqual(problems, {'cases': 'This setting is required.', 'case_command': 'This setting is required.', 'output_dir': 'This setting is required.'})

    def test_the_command_must_use_the_case_or_every_case_runs_the_same_thing(self):
        _, problems = self.clean(**dict(self.FILES, case_command = 'tool --all'))
        self.assertEqual(list(problems), ['case_command'])
        self.assertIn('{file} or {name}', problems['case_command'])
        self.assertEqual(self.clean(**dict(self.FILES, case_command = 'tool {file}'))[1], {})

    def test_every_path_has_to_stay_inside_the_checkout(self):
        for name, value in (('cases', '/etc/cases.csv'), ('cases', '../cases.csv'), ('output_dir', '/tmp/out'), ('output_dir', 'a/../../b'),
                            ('golden_dir', '/expected'), ('cwd', '../x')):
            _, problems = self.clean(**dict(self.FILES, **{name: value}))
            self.assertIn(name, problems, (name, value))

    def test_a_comment_line_in_the_list_is_not_a_case_and_a_list_of_only_comments_is_empty(self):
        _, problems = self.clean(**dict(self.FILES, cases = '# only a note'))
        self.assertEqual(problems, {'cases': 'This setting is required.'})

    def test_the_way_files_match_is_one_of_two(self):
        self.assertEqual(self.clean(**dict(self.FILES, match = 'bytes'))[0]['match'], 'bytes')
        self.assertIn('match', self.clean(**dict(self.FILES, match = 'fuzzy'))[1])
        self.assertEqual(self.clean(**self.FILES)[0]['match'], 'text')

    def test_the_old_settings_still_mean_what_they_meant(self):
        options, problems = self.clean(checks = 'a.b | true')
        self.assertEqual((problems, options['compare'], options['golden_dir']), ({}, 'exit', 'expected'))


class ModuleTestsTest(unittest.TestCase):
    """The type that was called Output comparison: renamed, and it finds an expected file by base name when the exact name is not there."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.here = os.path.join(self.tmp.name, 'regressions')
        os.makedirs(os.path.join(self.here, 'expected'))
        previous = os.getcwd()
        os.chdir(self.here)
        self.addCleanup(os.chdir, previous)
        from hub.adapters.comparison import OutputComparisonAdapter
        self.adapter = OutputComparisonAdapter(fixtures.repo_config(self.tmp.name), self.tmp.name, {})

    def expected(self, *names):
        for name in names:
            with open(os.path.join('expected', name), 'w') as handle:
                handle.write('x')

    def test_the_type_is_called_module_tests_and_keeps_its_key(self):
        from hub.adapters.comparison import OutputComparisonAdapter
        self.assertEqual((OutputComparisonAdapter.kind, OutputComparisonAdapter.label), ('comparison', 'Module tests'))
        self.assertEqual(ADAPTERS['comparison'].label, 'Module tests')

    def test_the_exact_name_is_used_when_it_is_there(self):
        self.expected('header.out', 'header.txt')
        self.assertEqual(self.adapter.expected_file('header.out'), os.path.join('expected', 'header.out'))

    def test_a_file_with_the_base_name_is_found_when_the_exact_name_is_not_there(self):
        self.expected('header.txt', 'other.txt')
        self.assertEqual(self.adapter.expected_file('header.out'), os.path.join('expected', 'header.txt'))

    def test_two_candidates_are_never_guessed_between(self):
        self.expected('header.txt', 'header.html')
        self.assertEqual(self.adapter.expected_file('header.out'), os.path.join('expected', 'header.out'))      # the exact name: reported missing

    def test_a_variant_is_not_mistaken_for_the_file(self):
        self.expected('header_scanned.txt', 'header2.txt')
        self.assertEqual(self.adapter.expected_file('header.out'), os.path.join('expected', 'header.out'))

    def test_nothing_with_the_base_name_keeps_the_exact_name(self):
        self.assertEqual(self.adapter.expected_file('header.out'), os.path.join('expected', 'header.out'))

    def test_a_test_is_judged_against_the_file_found_by_base_name(self):
        import types
        self.expected('header.txt')
        with open(os.path.join('expected', 'header.txt'), 'w') as handle:
            handle.write('same\n')
        seen = {}

        def compare_files(expected, actual, labels = None):
            seen['labels'] = labels
            with open(expected) as one, open(actual) as two:
                return ('passed', '') if one.read() == two.read() else ('failed', '')

        class Obj:
            def header(self, outhandle):
                outhandle.write('same\n')
        regression = types.SimpleNamespace(compare_files = compare_files, FAILED = 'failed', NO_EXPECTED = 'no_expected')
        session = types.SimpleNamespace(regression = regression, get_obj = lambda module: Obj())
        entry = {'module': 'm', 'name': 'header', 'output': 'header.out'}
        outcome = self.adapter.run_test(session, entry, self.tmp.name)
        self.assertEqual(outcome.status, 'passed')
        self.assertEqual(seen['labels'], ('expected/header.txt', 'actual/header.out'))               # the file that was really used

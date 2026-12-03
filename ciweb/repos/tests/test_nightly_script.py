"""What the repository form says about nightly runs, run for real under node (skipped where node is not installed).

The rules are the master's (hub/repos.py: scheduled_branches and branch_cron): a branch is tested by itself only when the
repository's nightly switch AND the branch's Every night are on, at its own time or else the repository's default, each of
hour and minute on its own. The form must say exactly that, so nobody has to work it out from three controls."""
import json
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')


@unittest.skipUnless(NODE, 'node is not installed')
class NightlyWordsTest(unittest.TestCase):
    def describe(self, on = True, hour = '21', minute = '0', **branches):
        """branches: name = (nightly, own hour, own minute)."""
        state = {'on': on, 'hour': hour, 'minute': minute,
                 'branches': [{'name': n, 'nightly': v[0], 'hour': v[1] if len(v) > 1 else '', 'minute': v[2] if len(v) > 2 else ''}
                              for n, v in branches.items()]}
        code = "const a = require(process.argv[1]); console.log(JSON.stringify(a.describe(JSON.parse(process.argv[2]))));"
        done = subprocess.run([NODE, '-e', code, finders.find('repos/nightly.js'), json.dumps(state)],
                              stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_branch_with_every_night_on_uses_the_default_time_when_it_has_none(self):
        out = self.describe(main = (True,))
        self.assertEqual(out['notes'], ['Tested by itself at 21:00 (the default time).'])
        self.assertEqual(out['summary'], 'Tested by itself, when they have new commits: main at 21:00.')

    def test_a_branch_with_every_night_off_never_uses_the_default_time(self):
        """The question this form raised: off does not mean "use the setting below"; it means only when someone runs it."""
        out = self.describe(main = (True,), dev = (False,))
        self.assertEqual(out['notes'][1], 'Tested only when someone runs it.')
        self.assertNotIn('21:00', out['notes'][1])
        self.assertEqual(out['summary'], 'Tested by itself, when they have new commits: main at 21:00. Tested only when someone runs them: dev.')

    def test_the_main_switch_off_stops_every_branch_whatever_its_own_switch_says(self):
        out = self.describe(on = False, main = (True,), dev = (True, '6', '30'))
        self.assertEqual(out['notes'], ['Nightly runs are switched off for this repository.'] * 2)
        self.assertIn('so no branch is tested by itself', out['summary'])
        self.assertIn('People can still run tests on any branch', out['summary'])

    def test_a_branch_with_its_own_time_uses_it_and_each_part_falls_back_on_its_own(self):
        out = self.describe(main = (True, '6', '30'), release = (True, '', '45'), late = (True, '23', ''))
        self.assertEqual(out['notes'], ['Tested by itself at 06:30.', 'Tested by itself at 21:45.', 'Tested by itself at 23:00.'])
        self.assertIn('main at 06:30; release at 21:45; late at 23:00', out['summary'])

    def test_cron_syntax_is_shown_as_typed(self):
        out = self.describe(hour = '6,18', minute = '*/20', main = (True,))
        self.assertEqual(out['notes'], ['Tested by itself at hour 6,18, minute */20 (the default time).'])

    def test_no_branch_with_every_night_says_that_nothing_runs_by_itself(self):
        out = self.describe(main = (False,), dev = (False,))
        self.assertIn('No branch has Every night switched on, so nothing is tested by itself', out['summary'])

    def test_without_branches_there_is_nothing_to_say(self):
        self.assertEqual(self.describe()['summary'], '')

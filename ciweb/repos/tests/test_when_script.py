"""The script that shows a setting only while the choice it depends on has the right value, run under node (skipped without it)."""
import json
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')

HARNESS = r'''
const scenario = JSON.parse(process.argv[1]);
const listeners = {};
const item = name => ({dataset: {when: name}, hidden: false});
const items = scenario.items.map(item);
const choice = {name: 'opt_command_compare', type: scenario.radio ? 'radio' : 'select-one', value: scenario.value, checked: true};
global.document = {
  querySelectorAll: () => items,
  getElementsByName: name => name === 'opt_command_compare' ? [choice] : [],
  addEventListener: (name, fn) => { listeners[name] = fn; }};
global.window = {};
require(process.argv[2]);
const states = () => items.map(i => i.hidden);
const out = {start: states()};
choice.value = scenario.then;
if (listeners.change) { listeners.change({}); }
out.after = states();
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(NODE, 'node is not installed')
class WhenScriptTest(unittest.TestCase):
    def run_script(self, **scenario):
        done = subprocess.run([NODE, '-e', HARNESS, json.dumps(scenario), finders.find('repos/when.js')], stdout = subprocess.PIPE,
                              stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    ITEMS = ['opt_command_compare=exit|golden', 'opt_command_compare=files', 'opt_command_compare=golden|files']

    def test_a_setting_is_shown_only_while_the_choice_has_one_of_its_values(self):
        out = self.run_script(items = self.ITEMS, value = 'exit', then = 'files')
        self.assertEqual(out['start'], [False, True, True])                      # exit: the first shows, the others do not
        self.assertEqual(out['after'], [True, False, False])                     # files: the first is hidden, the others show

    def test_a_value_shared_by_two_settings_shows_both(self):
        out = self.run_script(items = self.ITEMS, value = 'golden', then = 'golden')
        self.assertEqual(out['start'], [False, True, False])

    def test_a_radio_choice_is_read_from_the_one_that_is_ticked(self):
        out = self.run_script(items = self.ITEMS, value = 'files', then = 'exit', radio = True)
        self.assertEqual((out['start'], out['after']), ([True, False, False], [False, True, True]))

    def test_a_page_without_such_settings_is_left_alone(self):
        self.assertEqual(self.run_script(items = [], value = 'exit', then = 'files'), {'start': [], 'after': []})

    def test_the_rule_on_its_own(self):
        code = "const w = require(process.argv[1]); console.log(JSON.stringify([w.shows('a=x|y', 'y'), w.shows('a=x|y', 'z'), w.shows('broken', 'x'), w.shows('a=x', '')]));"
        done = subprocess.run([NODE, '-e', code, finders.find('repos/when.js')], stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(json.loads(done.stdout), [True, False, False, False])

"""The script that opens the warning dialog when saving would change the workers, run for real under node against a minimal
stand-in of the page (there is no browser in the tests). It is skipped where node is not installed."""
import json
import os
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')

HARNESS = r'''
const fs = require('fs');
const scenario = JSON.parse(process.argv[1]);
const log = {asked: null, ticked: false, submitted: 0};
const element = (text, extra) => Object.assign({textContent: text, dataset: {}, children: []}, extra || {});
const form = {requestSubmit() { log.submitted += 1; }};
const tick = {checked: false, form};
const nodes = scenario.box ? {
  'worker-change': element('', {dataset: {ok: 'Delete 2 workers', tone: 'danger'}}),
  'confirm-workers': tick,
  'worker-change-title': element('Delete 2 workers?'),
  'worker-change-text': element('Saving deletes their folders.'),
  'worker-change-items': element('', {children: [element('w4: folder deleted'), element('w5: folder deleted')]}),
} : {};
const handlers = {};
global.document = {getElementById: id => nodes[id] || null};
global.window = {addEventListener: (name, fn) => { handlers[name] = fn; }};
if (scenario.dialog) { window.ciConfirm = (options, done) => { log.asked = options; log.done = done; }; }
eval(fs.readFileSync(scenario.script, 'utf8'));
if (handlers.load) { handlers.load(); }
if (log.done && scenario.answer === 'yes') { log.done(); }
log.ticked = tick.checked;
console.log(JSON.stringify({asked: log.asked, ticked: log.ticked, submitted: log.submitted, registered: !!handlers.load}));
'''


@unittest.skipUnless(NODE, 'node is not installed')
class WorkerChangeScriptTest(unittest.TestCase):
    def run_script(self, **scenario):
        scenario['script'] = finders.find('repos/worker_change.js')
        done = subprocess.run([NODE, '-e', HARNESS, json.dumps(scenario)], stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_it_opens_the_dialog_with_the_text_of_the_box(self):
        out = self.run_script(box = True, dialog = True)
        self.assertEqual(out['asked'], {'title': 'Delete 2 workers?', 'text': 'Saving deletes their folders.',
                                        'items': ['w4: folder deleted', 'w5: folder deleted'], 'ok': 'Delete 2 workers', 'tone': 'danger'})
        self.assertEqual((out['ticked'], out['submitted']), (False, 0))                      # nothing is sent until somebody says yes

    def test_yes_ticks_the_box_and_sends_the_form_again(self):
        out = self.run_script(box = True, dialog = True, answer = 'yes')
        self.assertEqual((out['ticked'], out['submitted']), (True, 1))

    def test_no_leaves_the_box_unticked_and_sends_nothing(self):
        out = self.run_script(box = True, dialog = True, answer = 'no')
        self.assertEqual((out['ticked'], out['submitted']), (False, 0))

    def test_without_the_dialog_the_box_alone_does_the_job(self):
        out = self.run_script(box = True, dialog = False, answer = 'yes')
        self.assertEqual((out['asked'], out['ticked'], out['submitted']), (None, False, 0))

    def test_on_a_page_without_the_box_it_does_nothing_at_all(self):
        out = self.run_script(box = False, dialog = True)
        self.assertEqual((out['asked'], out['registered']), (None, False))

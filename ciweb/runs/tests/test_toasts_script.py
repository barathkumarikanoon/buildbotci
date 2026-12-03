"""The script that shows notifications as pop-ups, run for real under node against a minimal stand-in of the page (there is no
browser in the tests). It is skipped where node is not installed."""
import json
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')

HARNESS = r'''
const fs = require('fs');
const scenario = JSON.parse(process.argv[1]);
const timers = [];
global.setTimeout = (fn, ms) => { timers.push({fn, ms, live: true}); return timers.length; };
global.clearTimeout = id => { if (timers[id - 1]) { timers[id - 1].live = false; } };
function element(tag, className) {
  const el = {tag, className: className || '', children: [], attributes: {}, listeners: {}, parentNode: null, textContent: ''};
  el.classList = {add: name => { if (!el.className.split(' ').includes(name)) { el.className = (el.className + ' ' + name).trim(); } },
                  contains: name => el.className.split(' ').includes(name)};
  el.setAttribute = (k, v) => { el.attributes[k] = v; };
  el.addEventListener = (name, fn) => { el.listeners[name] = fn; };
  el.appendChild = child => { child.parentNode = el; el.children.push(child); return child; };
  el.removeChild = child => { el.children = el.children.filter(c => c !== child); child.parentNode = null; };
  return el;
}
const body = element('body');
const main = element('main');
let source = null;
if (scenario.flashes) {
  source = element('div'); source.id = 'messages';
  scenario.flashes.forEach(([kind, text]) => { const f = element('div', 'flash ' + kind); f.textContent = text; source.appendChild(f); });
  main.appendChild(source);
}
global.document = {getElementById: id => id === 'messages' ? (source && source.parentNode ? source : null) : null,
                   createElement: tag => element(tag), body};
eval(fs.readFileSync(scenario.script, 'utf8'));
const stack = body.children[0] || null;
const toasts = stack ? stack.children : [];
if (scenario.close !== undefined) { toasts[scenario.close].children.slice(-1)[0].listeners.click(); }
if (scenario.hover !== undefined) { toasts[scenario.hover].listeners.mouseenter(); }
if (scenario.leave !== undefined) { toasts[scenario.leave].listeners.mouseleave(); }
if (scenario.wait) { timers.filter(t => t.live).forEach(t => t.fn()); }
console.log(JSON.stringify({
  stacked: stack ? stack.id : null,
  stackRole: stack ? stack.attributes.role : null,
  toasts: toasts.map(t => ({className: t.className, role: t.attributes.role, text: t.textContent, buttons: t.children.length,
                            label: t.children[t.children.length - 1].attributes['aria-label']})),
  sourceStillThere: !!(source && source.parentNode),
  timers: timers.map(t => ({ms: t.ms, live: t.live})),
}));
'''


@unittest.skipUnless(NODE, 'node is not installed')
class ToastsScriptTest(unittest.TestCase):
    def run_script(self, **scenario):
        scenario['script'] = finders.find('runs/toasts.js')
        done = subprocess.run([NODE, '-e', HARNESS, json.dumps(scenario)], stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_messages_move_into_a_stack_over_the_page_and_the_inline_copy_goes(self):
        out = self.run_script(flashes = [['ok', 'Saved eGazette.'], ['error', 'Nothing was saved.']])
        self.assertEqual((out['stacked'], out['stackRole']), ('toasts', 'region'))
        self.assertEqual([t['text'] for t in out['toasts']], ['Saved eGazette.', 'Nothing was saved.'])
        self.assertTrue(all('toast' in t['className'].split() for t in out['toasts']))
        self.assertFalse(out['sourceStillThere'])

    def test_every_pop_up_has_a_close_button_that_says_what_it_does(self):
        out = self.run_script(flashes = [['ok', 'Saved.']])
        self.assertEqual(out['toasts'][0]['label'], 'Close this message')

    def test_errors_and_warnings_are_announced_at_once_and_stay_until_closed(self):
        out = self.run_script(flashes = [['error', 'A'], ['warning', 'B'], ['ok', 'C'], ['info', 'D']])
        self.assertEqual([t['role'] for t in out['toasts']], ['alert', 'alert', 'status', 'status'])
        self.assertEqual(len(out['timers']), 2)                                     # only the good news is timed
        self.assertEqual({t['ms'] for t in out['timers']}, {8000})

    def test_good_news_fades_after_eight_seconds(self):
        out = self.run_script(flashes = [['ok', 'Saved.']], wait = True)
        self.assertIn('leaving', out['toasts'][0]['className'])

    def test_an_error_is_still_there_when_the_time_is_up(self):
        out = self.run_script(flashes = [['error', 'Failed.']], wait = True)
        self.assertNotIn('leaving', out['toasts'][0]['className'])

    def test_pointing_at_a_pop_up_holds_it_open_and_leaving_starts_the_time_again(self):
        held = self.run_script(flashes = [['ok', 'Saved.']], hover = 0)
        self.assertEqual([t['live'] for t in held['timers']], [False])
        again = self.run_script(flashes = [['ok', 'Saved.']], hover = 0, leave = 0)
        self.assertEqual([t['live'] for t in again['timers']], [False, True])

    def test_the_close_button_hides_it_at_once(self):
        out = self.run_script(flashes = [['ok', 'Saved.']], close = 0)
        self.assertIn('leaving', out['toasts'][0]['className'])

    def test_a_page_without_messages_is_left_alone(self):
        out = self.run_script()
        self.assertIsNone(out['stacked'])

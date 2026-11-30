"""Leaving the repository form with unsaved changes, run for real under node against a minimal stand-in of the page (there is no
browser in the tests). Skipped where node is not installed."""
import json
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')

PRELUDE = r'''
const path = process.argv[1];
const scenario = JSON.parse(process.argv[2]);
const listeners = {doc: {}, win: {}, form: {}};
const log = {confirm: null, navigated: null, submitted: 0};
const elements = scenario.elements.map(e => ({
  name: e.name, type: e.type || 'text', value: e.value, checked: !!e.checked,
  closest: () => e.label ? {querySelector: () => ({textContent: e.label})} : null}));
const form = {elements, dataset: scenario.unsaved ? {unsaved: '1'} : {},
  addEventListener: (name, fn) => { listeners.form[name] = fn; },
  requestSubmit() { log.submitted += 1; if (listeners.form.submit) { listeners.form.submit({}); } }};
global.document = {
  getElementById: id => id === 'repo-form' ? form : (id === 'worker-change' && scenario.workerChange ? {} : null),
  addEventListener: (name, fn) => { listeners.doc[name] = fn; }};
global.window = {
  addEventListener: (name, fn) => { listeners.win[name] = fn; },
  location: {set href(value) { log.navigated = value; }},
  ciConfirm: scenario.noDialog ? undefined : (options, done) => { log.confirm = options; log.done = done; }};
require(path);
const result = {};
const edit = (name, value) => { elements.find(e => e.name === name).value = value; };
const tick = (name, on) => { elements.find(e => e.name === name).checked = on; };
const click = (href, extra) => {
  const link = Object.assign({getAttribute: () => href, target: '', hasAttribute: () => false, href: 'http://site' + href}, extra || {});
  const event = Object.assign({target: {closest: () => link}, defaultPrevented: false, button: 0}, (extra && extra.event) || {});
  event.preventDefault = () => { event.prevented = true; };
  log.confirm = null;
  listeners.doc.click(event);
  return !!event.prevented;
};
const unload = () => { const event = {preventDefault() { this.prevented = true; }}; listeners.win.beforeunload(event); return !!event.prevented; };
'''


@unittest.skipUnless(NODE, 'node is not installed')
class UnsavedScriptTest(unittest.TestCase):
    ELEMENTS = [
        {'name': 'csrfmiddlewaretoken', 'value': 'abc'},
        {'name': 'name', 'value': 'Indian Law', 'label': 'Name'},
        {'name': 'python', 'value': '/py', 'label': 'Python'},
        {'name': 'schedule', 'type': 'checkbox', 'checked': True, 'value': 'on', 'label': 'Nightly'},
        {'name': 'branch-TOTAL_FORMS', 'value': '1'}, {'name': 'branch-INITIAL_FORMS', 'value': '1'},
        {'name': 'branch-0-id', 'type': 'hidden', 'value': '7'}, {'name': 'branch-0-name', 'value': '2026'},
        {'name': 'branch-0-scheduled', 'type': 'checkbox', 'checked': True, 'value': 'on'},
    ]

    def run_js(self, steps, **scenario):
        scenario.setdefault('elements', self.ELEMENTS)
        code = PRELUDE + steps + '\nconsole.log(JSON.stringify(Object.assign(result, {log: {confirm: log.confirm, navigated: log.navigated, submitted: log.submitted}})));'
        done = subprocess.run([NODE, '-e', code, finders.find('repos/unsaved.js'), json.dumps(scenario)],
                              stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    # ---- what counts as a change ----

    def test_an_untouched_form_has_no_changes_and_the_browser_is_not_asked(self):
        out = self.run_js("result.cancel = click('/settings/repos'); result.unload = unload();")
        self.assertEqual((out['cancel'], out['unload']), (False, False))
        self.assertIsNone(out['log']['confirm'])

    def test_a_changed_value_is_named_in_the_dialog(self):
        out = self.run_js("edit('python', '/other'); result.cancel = click('/settings/repos');")
        self.assertTrue(out['cancel'])                                                          # the link is held back
        dialog = out['log']['confirm']
        self.assertEqual(dialog['title'], 'Leave without saving?')
        self.assertEqual(dialog['items'], ['Changed: Python'])
        self.assertEqual((dialog['ok'], dialog['cancel'], dialog['alt']['text'], dialog['tone']),
                         ('Discard changes', 'Keep editing', 'Save changes', 'danger'))

    def test_every_changed_field_is_named_once_and_all_branch_fields_count_as_branches(self):
        out = self.run_js("edit('name', 'Law'); edit('branch-0-name', 'main'); tick('branch-0-scheduled', false); tick('schedule', false);"
                          " click('/');")
        self.assertEqual(out['log']['confirm']['items'], ['Changed: Name, Nightly, Branches'])

    def test_a_value_put_back_is_no_change(self):
        out = self.run_js("edit('python', '/other'); edit('python', '/py'); result.cancel = click('/settings/repos');")
        self.assertFalse(out['cancel'])

    def test_what_moves_by_itself_is_not_a_change(self):
        """The security token, the confirmation of workers, the counters of the branch table, and a new branch row nobody filled in."""
        extra = [{'name': 'confirm_workers', 'type': 'checkbox', 'checked': False, 'value': 'tok'},
                 {'name': 'branch-1-name', 'value': ''}, {'name': 'branch-1-scheduled', 'type': 'checkbox', 'checked': False, 'value': 'on'}]
        out = self.run_js("edit('csrfmiddlewaretoken', 'xyz'); edit('branch-TOTAL_FORMS', '2'); tick('confirm_workers', true);"
                          " tick('branch-1-scheduled', true); result.cancel = click('/settings/repos');", elements = self.ELEMENTS + extra)
        self.assertFalse(out['cancel'])

    def test_a_new_branch_row_that_was_filled_in_is_a_change(self):
        extra = [{'name': 'branch-1-name', 'value': ''}, {'name': 'branch-1-scheduled', 'type': 'checkbox', 'checked': True, 'value': 'on'}]
        out = self.run_js("edit('branch-1-name', 'dev'); result.cancel = click('/');", elements = self.ELEMENTS + extra)
        self.assertEqual(out['log']['confirm']['items'], ['Changed: Branches'])

    def test_a_form_that_comes_back_unsaved_starts_as_changed(self):
        for scenario in ({'unsaved': True}, {'workerChange': True}):
            out = self.run_js("result.cancel = click('/settings/repos'); result.unload = unload();", **scenario)
            self.assertTrue(out['cancel'], scenario)
            self.assertTrue(out['unload'], scenario)
            self.assertEqual(out['log']['confirm']['items'], ['Changed: the values shown, which were not saved'])

    # ---- the three answers ----

    def test_discard_leaves_for_the_link_and_stops_asking(self):
        out = self.run_js("edit('python', '/other'); click('/settings/repos'); log.done(); result.unload = unload();")
        self.assertEqual(out['log']['navigated'], 'http://site/settings/repos')
        self.assertFalse(out['unload'])                                                         # no second question on the way out

    def test_save_sends_the_form_and_does_not_leave_by_itself(self):
        out = self.run_js("edit('python', '/other'); click('/settings/repos'); log.confirm.alt.run(); result.unload = unload();")
        self.assertEqual(out['log']['submitted'], 1)
        self.assertIsNone(out['log']['navigated'])
        self.assertFalse(out['unload'])                                                         # the page is leaving by the form

    def test_keep_editing_changes_nothing(self):
        out = self.run_js("edit('python', '/other'); click('/settings/repos'); result.unload = unload();")
        self.assertEqual((out['log']['navigated'], out['log']['submitted']), (None, 0))
        self.assertTrue(out['unload'])                                                          # still unsaved: the browser would ask

    # ---- the browser's own question, and the links that must be left alone ----

    def test_the_browsers_question_is_asked_only_when_something_changed(self):
        out = self.run_js("result.before = unload(); edit('name', 'Law'); result.after = unload();")
        self.assertEqual((out['before'], out['after']), (False, True))

    def test_sending_the_form_does_not_ask(self):
        out = self.run_js("edit('name', 'Law'); listeners.form.submit({}); result.unload = unload();")
        self.assertFalse(out['unload'])

    def test_links_that_do_not_leave_the_page_are_left_alone(self):
        out = self.run_js("edit('name', 'Law'); result.hash = click('#step-code'); result.blank = click('/x', {target: '_blank'});"
                          " result.download = click('/x', {hasAttribute: () => true}); result.ctrl = click('/x', {event: {ctrlKey: true}});"
                          " result.middle = click('/x', {event: {button: 1}}); result.js = click('javascript:void(0)');"
                          " result.handled = click('/x', {event: {defaultPrevented: true}});")
        self.assertEqual([out[k] for k in ('hash', 'blank', 'download', 'ctrl', 'middle', 'js', 'handled')], [False] * 7)

    def test_without_the_dialog_the_link_goes_ahead_and_the_browser_question_remains(self):
        out = self.run_js("edit('name', 'Law'); result.cancel = click('/settings/repos'); result.unload = unload();", noDialog = True)
        self.assertFalse(out['cancel'])
        self.assertTrue(out['unload'])

"""The rule that decides whether the folder check may put its suggested Python into the form, run under node (skipped without it)."""
import json
import shutil
import subprocess
import unittest

from django.contrib.staticfiles import finders

NODE = shutil.which('node')


@unittest.skipUnless(NODE, 'node is not installed')
class AdoptPythonTest(unittest.TestCase):
    def adopt(self, current, auto, suggestion):
        code = "const r = require(process.argv[1]); console.log(JSON.stringify(r.adoptPython(...JSON.parse(process.argv[2]))));"
        done = subprocess.run([NODE, '-e', code, finders.find('repos/probe_rules.js'), json.dumps([current, auto, suggestion])],
                              stdout = subprocess.PIPE, stderr = subprocess.PIPE, universal_newlines = True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_suggestion_replaces_an_empty_box_and_a_value_the_form_put_there_itself(self):
        self.assertEqual(self.adopt('', 'python3', '/home/x/.egazette/bin/python'), '/home/x/.egazette/bin/python')
        self.assertEqual(self.adopt('python3', 'python3', '/home/x/.egazette/bin/python'), '/home/x/.egazette/bin/python')

    def test_a_value_somebody_typed_is_never_replaced(self):
        self.assertIsNone(self.adopt('/my/python', 'python3', '/home/x/.egazette/bin/python'))

    def test_a_box_that_already_holds_the_suggestion_is_left_alone_so_the_check_does_not_ask_for_ever(self):
        """After the suggestion went in, the box equals `auto`: without this rule the next answer would replace it again, ask
        again, and so on for as long as the page was open (53 requests in two seconds against a fast server)."""
        first = self.adopt('python3', 'python3', '/home/x/.egazette/bin/python')
        self.assertIsNotNone(first)
        self.assertIsNone(self.adopt(first, first, '/home/x/.egazette/bin/python'))

    def test_no_suggestion_changes_nothing(self):
        self.assertIsNone(self.adopt('', 'python3', ''))
        self.assertIsNone(self.adopt('python3', 'python3', None))

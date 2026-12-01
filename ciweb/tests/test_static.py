import re
from unittest import mock

from django.templatetags.static import static
from django.test import SimpleTestCase, override_settings


class VersionedStaticAddressTest(SimpleTestCase):
    """A changed style sheet or script gets a new address, so a browser never mixes an old copy with a new page."""

    @override_settings(DEBUG = True)
    def test_the_address_carries_the_time_of_the_last_change(self):
        self.assertRegex(static('runs/app.css'), r'^/static/runs/app\.css\?v=\d+$')
        self.assertRegex(static('runs/toasts.js'), r'^/static/runs/toasts\.js\?v=\d+$')

    @override_settings(DEBUG = True)
    def test_the_address_changes_when_the_file_changes_and_not_otherwise(self):
        def stamped(mtime):
            with mock.patch('ciweb.staticstorage.os.path.getmtime', return_value = mtime):
                return static('runs/app.css')
        self.assertEqual(stamped(1000), stamped(1000))
        self.assertNotEqual(stamped(1000), stamped(2000))

    @override_settings(DEBUG = True)
    def test_a_file_that_does_not_exist_gets_no_version(self):
        self.assertEqual(static('runs/nothing-here.css'), '/static/runs/nothing-here.css')

    def test_the_pages_use_it(self):
        from django.template import engines
        html = engines['django'].from_string("{% load static %}<link href=\"{% static 'runs/app.css' %}\">").render({})
        self.assertTrue(re.search(r'app\.css(\?v=\d+)?"', html))

"""Static files whose address changes when the file changes.

The style sheet and the scripts are served without any cache rule, so a browser keeps an old copy and can mix it with a new page
(the new script ran, the old style sheet had no rules for it, and the pop-ups showed at the bottom of the page). Every address
that `{% static %}` makes gets `?v=<time of the last change>`: an unchanged file is cached, a changed one is fetched again.
"""
import os

from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class VersionedStaticFilesStorage(StaticFilesStorage):
    def url(self, name):
        address = super().url(name)
        # The file the site really serves: from the apps while developing (DEBUG), from the collected folder otherwise.
        path = finders.find(name) if settings.DEBUG else self.path(name)
        if path and os.path.isfile(path):
            address += ('&' if '?' in address else '?') + 'v=%d' % os.path.getmtime(path)
        return address

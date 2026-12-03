"""What saving a repository does to a settings file that a test suite type writes on each worker, worked out before anything is saved.

The suite type (`Adapter.file_plan`) says which file it would write and which of its settings would be added or changed. A file
that does not exist is simply created later, by the build that prepares the checkout. A file that exists is somebody's: the
administrator is told which settings would go into it, and the server only goes on when the confirmation belongs to exactly this
change (`token`), like the confirmation of a change of workers.

Nothing here writes: `describe` only reads.
"""
import hashlib
import json

from hub.adapters import ADAPTERS


def token(plan):
    return hashlib.sha256(json.dumps([plan['path'], sorted(plan['changes']), plan['fingerprint']]).encode()).hexdigest()[:16]


def describe(kind, options):
    """None when the suite type writes no file for these settings. Otherwise a dict: path, exists, changes, problem, token,
    needs_confirm (an existing file would be changed), and for the page: title, text, items, ok, and `note` (what to tell
    the administrator after the save)."""
    cls = ADAPTERS.get(kind)
    plan = cls.file_plan(options) if cls else None
    if not plan:
        return None
    plan = dict(plan)
    plan['token'] = token(plan)
    plan['needs_confirm'] = bool(plan['exists'] and plan['changes'] and not plan['problem'])
    plan['title'] = 'Add these settings to a file that already exists?'
    plan['text'] = ('The file %s already exists on this machine. Saving adds %d setting%s to it, or changes them where the name is '
                    'already there. Every other line stays as it is.' % (plan['path'], len(plan['changes']), '' if len(plan['changes']) == 1 else 's'))
    plan['items'] = list(plan['changes'])
    plan['ok'] = 'Add the settings'
    if not plan['exists']:
        plan['note'] = 'The file %s does not exist yet. It is created with these settings when the next build prepares a checkout.' % plan['path']
    elif plan['changes']:
        plan['note'] = 'The settings %s are added to %s when the next build prepares a checkout.' % (', '.join(plan['changes']), plan['path'])
    else:
        plan['note'] = 'The file %s already has these settings; it is left as it is.' % plan['path']
    return plan

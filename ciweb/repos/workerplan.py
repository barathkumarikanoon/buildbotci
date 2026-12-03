"""What saving a repository does to its workers, worked out before anything is saved.

Raising the number of workers creates folders and starts processes; lowering it deletes folders. The administrator is told
exactly which, in a dialog, before it happens, and the server only goes on when the confirmation belongs to that very
change (`token`): an approval of "3 -> 5" does not carry over to "5 -> 2" after the form was edited again.

Nothing here touches the disk or Buildbot beyond asking: `describe` reads, `delete_removed` is the one function that deletes.
"""
import hashlib
import json
import os

from django.conf import settings

from ciweb.repos import decommission, workerctl


def token(key, old, new):
    """Names one change of the list of workers. The form carries it back only when the administrator confirmed this change."""
    return hashlib.sha256(json.dumps([key, list(old), list(new)]).encode()).hexdigest()[:16]


def folder_of(name):
    return os.path.join(settings.WORKERS_DIR, name) if settings.WORKERS_DIR else ''


def plural(count, word = 'worker'):
    return '%d %s%s' % (count, word, '' if count == 1 else 's')


def describe(key, old, new, enabled, states):
    """What changing the workers of `key` from `old` to `new` does, or None when the list does not change.

    `states` is {worker name: {'connected': bool, 'busy': number of builds}} from Buildbot, or None when Buildbot cannot be
    asked. Returns a dict for the dialog and the page: token, kind ('up', 'down' or 'both'), title, text, items, ok, tone,
    added and removed (names), and `blockers`: removed workers that are running a build right now (saving is refused)."""
    old, new = list(old), list(new)
    added   = [n for n in new if n not in old]
    removed = [n for n in old if n not in new]
    if not added and not removed:
        return None
    installed = set(decommission.installed_workers())
    busy      = [n for n in removed if states and (states.get(n) or {}).get('busy')]
    items     = []
    for name in added:
        folder = folder_of(name)
        if not enabled:
            items.append('%s: the repository is disabled, so the worker is created when you enable it' % name)
        elif name in installed:
            items.append('%s: its folder %s already exists and is kept; the worker is started' % (name, folder))
        else:
            items.append('%s: the folder %s is created and the worker is started' % (name, folder))
    for name in removed:
        folder = folder_of(name)
        if name not in installed:
            items.append('%s: it has no folder on this machine, so nothing is deleted here; Buildbot just stops using it' % name)
        elif name in busy:
            items.append('%s: it is running a build, so it cannot be removed now' % name)
        elif decommission.systemd_unit_active(name):
            items.append('%s: systemd runs it and would start it again, so its folder is kept; run  sudo systemctl disable --now '
                         'buildbot-worker@%s  and then  bin/delete-workers --orphans --yes' % (name, name))
        elif states is None:
            items.append('%s: Buildbot cannot be asked whether it is busy, so its folder %s is kept; bin/delete-workers --orphans --yes '
                         'deletes it later' % (name, folder))
        else:
            items.append('%s: the worker is stopped and its folder %s is deleted, with the checkouts inside it' % (name, folder))

    counts  = 'This repository has %s and will have %s.' % (plural(len(old)), plural(len(new)))
    results = ('The test results are not touched: they are kept in the results folder, not in the worker folders. '
               'A worker that is running a build is never removed.')
    if removed and not added:
        kind, tone = 'down', 'danger'
        title = 'Delete %s?' % plural(len(removed))
        text  = '%s Saving stops the workers below and deletes their folders, with the checkouts inside them. %s' % (counts, results)
        ok    = 'Delete %s' % plural(len(removed))
    elif added and not removed:
        kind, tone = 'up', 'warn'
        title = 'Add %s?' % plural(len(added))
        text  = '%s Saving creates the new worker folders and starts the workers, so up to %d modules of a run can run at the same time.' % (counts, len(new))
        if enabled and workerctl.systemd_installed():
            text += (' Workers run by systemd are started with one command you are shown after saving (sudo systemctl enable --now ...), '
                     'so that they also start after a reboot.')
        ok = 'Add %s' % plural(len(added))
    else:
        kind, tone = 'both', 'danger'
        title = 'Change the workers?'
        text  = '%s Saving creates the new workers and deletes the ones that are no longer listed, with their folders and the checkouts inside them. %s' % (counts, results)
        ok    = 'Apply the change'
    return {'token': token(key, old, new), 'kind': kind, 'title': title, 'text': text, 'items': items, 'ok': ok, 'tone': tone,
            'added': added, 'removed': removed, 'blockers': busy, 'old_count': len(old), 'new_count': len(new)}


def blocked_text(change):
    names = ', '.join(change['blockers'])
    return ('The workers were not changed: %s %s running a build. Wait until the build ends, or stop its run, and save again. '
            'Nothing was saved.' % (names, 'is' if len(change['blockers']) == 1 else 'are'))


def delete_removed(names):
    """Stop and delete the folders of workers that a saved repository no longer lists. Returns [(level, text)] for the page.

    It goes through the same rules as `bin/delete-workers`: a worker that is running a build, one that systemd runs, and one
    whose state Buildbot cannot tell are left alone and said so. Only folders directly inside the workers folder are touched,
    and never the results of any repository."""
    if not names:
        return []
    report, removed = decommission.remove_named_workers(list(names), '')
    notes = []
    for line in report:
        if 'left alone' in line or 'systemd runs' in line:
            notes.append(('warning', line))
        elif 'folder deleted' in line:
            notes.append(('success', line))
        else:
            notes.append(('info', line))
    if removed:
        notes.append(('success', 'Deleted %s and their folders. The test results were not touched.' % ', '.join(removed)))
    return notes

import os
import tempfile
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ciweb.repos import workerplan


class DescribeTest(SimpleTestCase):
    """What a change of the workers of one repository would do, worked out before anything is saved."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = override_settings(WORKERS_DIR = self.tmp.name)
        patch.enable()
        self.addCleanup(patch.disable)
        for target, value in (('ciweb.repos.workerplan.decommission.systemd_unit_active', False),
                              ('ciweb.repos.workerplan.workerctl.systemd_installed', False)):
            started = mock.patch(target, return_value = value)
            started.start()
            self.addCleanup(started.stop)

    def make(self, *names):
        for name in names:
            os.makedirs(os.path.join(self.tmp.name, name))
            with open(os.path.join(self.tmp.name, name, 'buildbot.tac'), 'w') as handle:
                handle.write("workername = '%s'\n" % name)

    def describe(self, old, new, enabled = True, states = None):
        return workerplan.describe('eg', ['eg-w%d' % i for i in range(1, old + 1)], ['eg-w%d' % i for i in range(1, new + 1)],
                                   enabled, {} if states is None else states)

    def test_nothing_changes_when_the_list_is_the_same_or_only_reordered(self):
        self.assertIsNone(self.describe(3, 3))
        self.assertIsNone(workerplan.describe('eg', ['a', 'b'], ['b', 'a'], True, {}))

    def test_raising_the_number_says_which_workers_and_which_folders_are_made(self):
        self.make('eg-w1', 'eg-w2', 'eg-w3')
        change = self.describe(3, 5)
        self.assertEqual((change['kind'], change['tone'], change['added'], change['removed']), ('up', 'warn', ['eg-w4', 'eg-w5'], []))
        self.assertEqual(change['title'], 'Add 2 workers?')
        self.assertIn('has 3 workers and will have 5', change['text'])
        self.assertIn('up to 5 modules', change['text'])
        self.assertEqual(change['items'], ['eg-w4: the folder %s is created and the worker is started' % os.path.join(self.tmp.name, 'eg-w4'),
                                           'eg-w5: the folder %s is created and the worker is started' % os.path.join(self.tmp.name, 'eg-w5')])

    def test_a_folder_that_exists_is_kept_and_a_disabled_repository_creates_nothing_yet(self):
        self.make('eg-w1', 'eg-w2')
        self.assertIn('already exists and is kept', self.describe(1, 2)['items'][0])
        self.assertIn('disabled, so the worker is created when you enable it', self.describe(1, 2, enabled = False)['items'][0])

    def test_one_worker_is_not_written_in_the_plural(self):
        self.assertEqual(self.describe(2, 3)['title'], 'Add 1 worker?')
        self.assertEqual(self.describe(3, 2)['title'], 'Delete 1 worker?')

    def test_lowering_the_number_says_the_folders_go_and_the_results_stay(self):
        self.make('eg-w1', 'eg-w2', 'eg-w3', 'eg-w4', 'eg-w5')
        change = self.describe(5, 3)
        self.assertEqual((change['kind'], change['tone'], change['removed'], change['added']), ('down', 'danger', ['eg-w4', 'eg-w5'], []))
        self.assertEqual(change['title'], 'Delete 2 workers?')
        self.assertIn('deletes their folders, with the checkouts inside them', change['text'])
        self.assertIn('The test results are not touched', change['text'])
        self.assertIn('never removed', change['text'])                                    # a busy worker
        self.assertIn('eg-w4: the worker is stopped and its folder %s is deleted' % os.path.join(self.tmp.name, 'eg-w4'), change['items'][0])
        self.assertEqual(change['blockers'], [])

    def test_a_removed_worker_without_a_folder_here_has_nothing_to_delete(self):
        self.make('eg-w1')
        self.assertIn('no folder on this machine, so nothing is deleted here', self.describe(2, 1)['items'][0])

    def test_adding_and_removing_together_is_one_change_with_both_in_it(self):
        self.make('a', 'b')
        change = workerplan.describe('eg', ['a', 'b'], ['b', 'c'], True, {})
        self.assertEqual((change['kind'], change['added'], change['removed']), ('both', ['c'], ['a']))
        self.assertEqual(change['title'], 'Change the workers?')
        self.assertEqual(len(change['items']), 2)

    def test_a_removed_worker_that_runs_a_build_blocks_the_change(self):
        self.make('eg-w1', 'eg-w2')
        change = self.describe(2, 1, states = {'eg-w2': {'connected': True, 'busy': 1}})
        self.assertEqual(change['blockers'], ['eg-w2'])
        self.assertIn('eg-w2 is running a build', workerplan.blocked_text(change))
        self.assertIn('Nothing was saved', workerplan.blocked_text(change))
        idle = self.describe(2, 1, states = {'eg-w2': {'connected': True, 'busy': 0}})
        self.assertEqual(idle['blockers'], [])

    def test_a_worker_that_systemd_runs_keeps_its_folder_and_the_command_is_shown(self):
        self.make('eg-w1', 'eg-w2')
        with mock.patch('ciweb.repos.workerplan.decommission.systemd_unit_active', return_value = True):
            item = self.describe(2, 1)['items'][0]
        self.assertIn('systemd runs it', item)
        self.assertIn('sudo systemctl disable --now buildbot-worker@eg-w2', item)

    def test_when_buildbot_cannot_be_asked_the_folder_is_kept(self):
        self.make('eg-w1', 'eg-w2')
        item = workerplan.describe('eg', ['eg-w1', 'eg-w2'], ['eg-w1'], True, None)['items'][0]
        self.assertIn('Buildbot cannot be asked whether it is busy, so its folder', item)
        self.assertIn('is kept', item)

    def test_the_systemd_remark_appears_only_where_systemd_is_installed(self):
        with mock.patch('ciweb.repos.workerplan.workerctl.systemd_installed', return_value = True):
            self.assertIn('sudo systemctl enable --now', self.describe(1, 2)['text'])
            self.assertNotIn('systemctl', self.describe(1, 2, enabled = False)['text'])
        self.assertNotIn('systemctl', self.describe(1, 2)['text'])

    def test_the_token_belongs_to_exactly_one_change(self):
        a = workerplan.token('eg', ['w1', 'w2', 'w3'], ['w1', 'w2', 'w3', 'w4', 'w5'])
        self.assertEqual(a, workerplan.token('eg', ['w1', 'w2', 'w3'], ['w1', 'w2', 'w3', 'w4', 'w5']))
        self.assertNotEqual(a, workerplan.token('eg', ['w1', 'w2', 'w3'], ['w1']))
        self.assertNotEqual(a, workerplan.token('eg', ['w1', 'w2'], ['w1', 'w2', 'w3', 'w4', 'w5']))
        self.assertNotEqual(a, workerplan.token('other', ['w1', 'w2', 'w3'], ['w1', 'w2', 'w3', 'w4', 'w5']))


class DeleteRemovedTest(SimpleTestCase):
    """The one function that deletes: it reports in the website's levels and never claims more than was done."""

    def test_nothing_to_delete_says_nothing(self):
        self.assertEqual(workerplan.delete_removed([]), [])

    def test_deleted_left_alone_and_missing_workers_are_reported_at_the_right_level(self):
        report = ['Worker a: stopped, folder deleted.', 'Worker b: is running a build, left alone (stop the run first, or use --force).',
                  'Worker c: systemd runs it and would start it again. Run  sudo systemctl disable --now buildbot-worker@c  first.',
                  'Worker d: no folder on this machine, nothing to delete.']
        with mock.patch('ciweb.repos.workerplan.decommission.remove_named_workers', return_value = (report, ['a'])) as removing:
            notes = workerplan.delete_removed(['a', 'b', 'c', 'd'])
        removing.assert_called_once_with(['a', 'b', 'c', 'd'], '')                      # the repository no longer lists them
        self.assertEqual([level for level, _ in notes], ['success', 'warning', 'warning', 'info', 'success'])
        self.assertIn('Deleted a and their folders. The test results were not touched.', notes[-1][1])

    def test_nothing_deleted_means_no_success_message(self):
        with mock.patch('ciweb.repos.workerplan.decommission.remove_named_workers',
                        return_value = (['Worker b: is running a build, left alone (stop the run first, or use --force).'], [])):
            notes = workerplan.delete_removed(['b'])
        self.assertEqual([level for level, _ in notes], ['warning'])

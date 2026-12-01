import contextlib
import io
import os
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client, TestCase, override_settings

from ciweb.repos.models import Branch, RepoProfile
from ciweb.runs import buildbot_client, views
from hub.store import Store
from hub.tests import fixtures

PASSWORD = 'blue-tractor-77x'

from ciweb.runs import views as run_views
REAL_CONNECTED_WORKERS = run_views.connected_workers          # the tests below replace it for the pages; this one is the real function


def make_user(name, **extra):
    values = dict(is_active = True, approved = True, email_verified = True)
    values.update(extra)
    return get_user_model().objects.create_user(name, '%s@example.com' % name, PASSWORD, **values)


def make_repo(key = 'indianlaw', branches = ('main', '2026', 'testbranch'), **extra):
    values = dict(key = key, name = 'Indian Law', adapter = 'comparison', repo_dir = '/srv/%s' % key,
                  options = {'env_profile': 'local'}, python = 'python3')
    values.update(extra)
    repo = RepoProfile.objects.create(**values)
    for position, name in enumerate(branches):
        Branch.objects.create(repo = repo, name = name, position = position)
    return repo


class ResultsMixin:
    @classmethod
    def build_results(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.work = os.path.join(cls.tmp.name, 'work')
        cls.results = os.path.join(cls.tmp.name, 'results')
        os.makedirs(cls.work)
        fixtures.write_expected(cls.work)
        cls.store = Store(os.path.join(cls.results, 'indianlaw'))
        cls.settings = override_settings(RESULTS_DIR = cls.results, BUILDBOT_URL = 'http://bb.example/')
        cls.settings.enable()
        cls.workers = mock.patch('ciweb.runs.views.connected_workers', return_value = {'indianlaw-w1': {'connected': True, 'busy': 0}})
        cls.workers.start()
        cls.live = mock.patch('ciweb.runs.activity.buildbot_live', return_value = None)       # Buildbot cannot be asked: records are shown as they are
        cls.live.start()
        make_repo()

    @classmethod
    def drop_results(cls):
        cls.live.stop()
        cls.workers.stop()
        cls.settings.disable()
        cls.tmp.cleanup()


class RunPagesTest(ResultsMixin, TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.build_results()
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.run_with_fake(cls.results, cls.work, trigger = 'push')
        cls.store.save_catalog(cls.store.catalog('testbranch'), 'main')
        cls.store.set_last_tested('testbranch', 'abcdef1234567890', 'r1')

    @classmethod
    def tearDownClass(cls):
        cls.drop_results()
        super().tearDownClass()

    def setUp(self):
        self.client.force_login(make_user('alice'))

    def get(self, path, status = 200):
        reply = self.client.get(path)
        self.assertEqual(reply.status_code, status, path)
        return reply.content.decode()

    def test_runs_list(self):
        html = self.get('/r/indianlaw/')
        self.assertIn('r1', html)
        self.assertIn('Nightly at 21:00', html)
        self.assertIn('branch-card failed', html)

    def test_a_disabled_repository_still_shows_its_runs_but_offers_no_rerun_of_failing_tests(self):
        self.assertIn('Re-run 5 failing', self.get('/r/indianlaw/run/r1'))
        RepoProfile.objects.filter(key = 'indianlaw').update(enabled = False)
        html = self.get('/r/indianlaw/run/r1')
        self.assertIn('failing', html)                          # the results are still readable
        self.assertNotIn('Re-run', html)
        self.assertNotIn('/r/indianlaw/new', html)

    def test_run_page_lists_failures_first_with_reasons(self):
        html = self.get('/r/indianlaw/run/r1')
        self.assertLess(html.index('fake.boom'), html.index('fake.same'))
        self.assertIn('bad thing happened', html)
        self.assertIn('Re-run 5 failing', html)

    def test_run_page_filters(self):
        html = self.get('/r/indianlaw/run/r1?status=failing&partial=1')
        self.assertIn('fake.differs', html)
        self.assertNotIn('fake.same', html)
        html = self.get('/r/indianlaw/run/r1?q=other')
        self.assertIn('other.only', html)
        self.assertNotIn('/r/indianlaw/run/r1/test/fake.boom', html)

    def test_diff_page_split_view_pinpoints_the_change(self):
        html = self.get('/r/indianlaw/run/r1/test/fake.differs')
        self.assertIn('Why it failed', html)
        self.assertIn('doc/3', html)
        self.assertIn('doc/18', html)
        self.assertIn('<td class="code del">', html)

    def test_the_runner_writes_the_document_of_each_region_into_the_diff(self):
        text = open(os.path.join(self.store.test_path('r1', 'fake.differs'), 'diff.txt'), encoding = 'utf8').read()
        self.assertRegex(text, r'(?m)^@@ -\d+,\d+ \+\d+,\d+ @@ doc/3$')
        self.assertRegex(text, r'(?m)^@@ -\d+,\d+ \+\d+,\d+ @@ doc/18$')

    def edit_diff(self, change):
        path = os.path.join(self.store.test_path('r1', 'fake.differs'), 'diff.txt')
        with open(path, encoding = 'utf8', newline = '') as handle:
            original = handle.read()
        with open(path, 'w', encoding = 'utf8', newline = '') as handle:
            handle.write(change(original))
        self.addCleanup(lambda: open(path, 'w', encoding = 'utf8', newline = '').write(original))

    def test_regions_of_one_document_are_one_number(self):
        self.edit_diff(lambda t: t.replace('@@ doc/18', '@@ doc/3'))
        html = self.get('/r/indianlaw/run/r1/test/fake.differs')
        self.assertEqual(html.count('class="hunk" id="h'), 1)
        self.assertIn('<strong>#1</strong>', html)
        self.assertNotIn('<strong>#2</strong>', html)
        self.assertIn('2 regions', html)
        self.assertEqual(html.count('<table class="diff split">'), 2)
        self.assertIn('Differences <span class="pill">1</span>', html)

    def test_a_diff_saved_before_labels_were_written_into_it_still_shows_every_region(self):
        import re
        self.edit_diff(lambda t: re.sub(r'(?m)^(@@ [^@]*@@).*$', r'\1', t))
        html = self.get('/r/indianlaw/run/r1/test/fake.differs')
        self.assertIn('<strong>#1</strong>', html)
        self.assertIn('<strong>#2</strong>', html)
        self.assertIn('doc/18', html)

    def test_diff_page_escapes_output(self):
        html = self.get('/r/indianlaw/run/r1/test/fake.differs')
        self.assertNotIn('<b>EIGHTEEN', html)
        self.assertIn('&lt;b&gt;', html)

    def test_diff_page_unified_view_and_paging(self):
        html = self.get('/r/indianlaw/run/r1/test/fake.differs?view=unified&page=1')
        self.assertIn('class="diff unified"', html)
        self.assertIn('class="del"', html)

    def test_error_page_shows_traceback_and_frames(self):
        html = self.get('/r/indianlaw/run/r1/test/fake.boom')
        self.assertIn('ValueError: bad thing happened', html)
        self.assertIn('Full traceback', html)
        self.assertIn('boom', html)

    def test_a_failed_test_offers_the_complete_files_with_sizes_but_no_server_paths(self):
        html = self.get('/r/indianlaw/run/r1/test/fake.differs')
        self.assertIn('Full files', html)
        self.assertIn('/r/indianlaw/run/r1/test/fake.differs/raw/diff?download=1', html)
        self.assertIn('/r/indianlaw/run/r1/test/fake.differs/raw/expected?download=1', html)
        self.assertIn('/r/indianlaw/run/r1/test/fake.differs/raw/actual?download=1', html)
        self.assertNotIn(self.results, html)
        self.assertNotIn('tests/fake.differs/diff.txt', html)
        self.assertRegex(html, r'<span class="kind">Full differences</span>\s*<span class="sz">\d+ bytes</span>')
        reply = self.client.get('/r/indianlaw/run/r1/test/fake.differs/raw/diff?download=1')
        self.assertEqual(b''.join(reply.streaming_content), open(os.path.join(self.store.test_path('r1', 'fake.differs'), 'diff.txt'), 'rb').read())
        self.assertNotIn('Full files', self.get('/r/indianlaw/run/r1/test/fake.same'))

    def test_missing_baseline_page_gives_populate_command(self):
        self.assertIn('python regression.py -P local -m fake -t nobaseline -p', self.get('/r/indianlaw/run/r1/test/fake.nobaseline'))

    def test_passing_page(self):
        self.assertIn('matched the expected file exactly', self.get('/r/indianlaw/run/r1/test/fake.same'))

    def test_raw_files(self):
        self.assertIn('body THREE', self.get('/r/indianlaw/run/r1/test/fake.differs/raw/actual'))
        self.assertIn('RELURL: doc/3', self.get('/r/indianlaw/run/r1/test/fake.differs/raw/expected'))
        self.assertIn('@@', self.get('/r/indianlaw/run/r1/test/fake.differs/raw/diff'))
        self.assertIn('about to fail', self.get('/r/indianlaw/run/r1/test/fake.boom/raw/log'))
        download = self.client.get('/r/indianlaw/run/r1/test/fake.differs/raw/diff?download=1')
        self.assertIn('attachment', download.headers['Content-Disposition'])

    def test_raw_rejects_unknown_kinds_and_missing_files(self):
        self.get('/r/indianlaw/run/r1/test/fake.same/raw/actual', 404)
        self.get('/r/indianlaw/run/r1/test/fake.same/raw/result.json', 404)
        self.get('/r/indianlaw/run/r1/test/fake.same/raw/..', 404)

    def test_path_traversal_ids_are_rejected(self):
        self.get('/r/indianlaw/run/..%2f..%2fetc/test/x', 404)
        self.get('/r/indianlaw/run/r1/test/..', 404)
        self.get('/r/indianlaw/api/run/r1/tail?test=..%2f..', 404)

    def test_unknown_run_and_test(self):
        self.get('/r/indianlaw/run/nope', 404)
        self.get('/r/indianlaw/run/r1/test/fake.nope', 404)

    def test_tail_api_is_incremental(self):
        first = self.client.get('/r/indianlaw/api/run/r1/tail?test=fake.boom').json()
        self.assertIn('about to fail', first['text'])
        again = self.client.get('/r/indianlaw/api/run/r1/tail?test=fake.boom&offset=%d' % first['offset']).json()
        self.assertEqual(again['text'], '')
        self.assertIn('summary:', self.client.get('/r/indianlaw/api/run/r1/tail').json()['text'])

    def test_a_bad_page_number_does_not_crash(self):
        self.get('/r/indianlaw/?page=abc')
        self.get('/r/indianlaw/run/r1/test/fake.differs?page=abc')

    def test_the_health_check_answers_without_signing_in_and_only_reads(self):
        self.assertEqual(self.get('/healthz'), 'ok')
        self.assertEqual(self.client.head('/healthz').status_code, 200)
        self.assertEqual(self.client.post('/healthz').status_code, 405)

    def test_new_run_form_lists_the_catalog_without_failing_shortcuts(self):
        html = self.get('/r/indianlaw/new?tests=fake.same')
        self.assertIn('fake.differs', html)
        self.assertNotIn('Select 5 failing', html)
        self.assertNotIn('sel-failing', html)
        self.assertNotIn('mod-failing', html)
        self.assertIn('value="fake.same" checked', html)

    def test_the_picker_can_expand_and_collapse_every_module(self):
        html = self.get('/r/indianlaw/new')
        self.assertIn('id="toggle-modules"', html)
        self.assertIn('Expand all', html)


class TriggerTest(ResultsMixin, TestCase):
    def setUp(self):
        self.build_results()
        self.store.save_catalog({
            'modules': {'m': {'class': 'M', 'source': 'x.py'}, 'n': {'class': 'N', 'source': 'y.py'}},
            'tests': [{'id': 'm.a', 'module': 'm', 'name': 'a', 'output': 'a', 'has_expected': True},
                      {'id': 'm.b', 'module': 'm', 'name': 'b', 'output': 'b', 'has_expected': True},
                      {'id': 'n.c', 'module': 'n', 'name': 'c', 'output': 'c', 'has_expected': True}]}, 'main')
        self.alice = self.client
        self.alice.force_login(make_user('alice'))
        self.bob = self.client_class()
        self.bob.force_login(make_user('bob'))

    def tearDown(self):
        self.drop_results()

    def submit(self, data, client = None, **patch):
        with mock.patch.object(buildbot_client, 'force_build', **patch) as force:
            reply = (client or self.alice).post('/r/indianlaw/new', data)
        return reply, force

    def newest(self):
        return self.store.list_runs()[0][0]

    def test_explicit_selection_queues_run_and_calls_buildbot(self):
        reply, force = self.submit({'mode': 'explicit', 'tests': ['m.a', 'm.b', 'n.c'], 'branch': 'main',
                                    'reason': 'check', 'requested_by': 'someone else'}, return_value = [1, {}])
        run = self.newest()
        self.assertEqual(reply.status_code, 302)
        self.assertTrue(reply['Location'].endswith('/r/indianlaw/run/%s' % run['id']))
        self.assertEqual((run['state'], run['trigger'], run['requested_by']), ('queued', 'manual', 'alice'))
        self.assertEqual([t['id'] for t in run['tests']], ['m.a', 'm.b', 'n.c'])
        params = force.call_args[0][4]
        self.assertEqual(params['tests'], 'm n')
        self.assertEqual((params['branch'], params['run_id']), ('main', run['id']))

    def test_latest_commit_of_the_branch_is_always_requested(self):
        reply, force = self.submit({'mode': 'explicit', 'tests': ['m.a'], 'branch': 'main', 'revision': 'abc1234'}, return_value = None)
        params = force.call_args[0][4]
        self.assertEqual(params['branch'], 'main')
        self.assertNotIn('revision', params)
        self.assertIsNone(self.newest()['revision'])

    def test_every_watched_branch_can_be_requested(self):
        for branch in ('main', '2026'):
            reply, force = self.submit({'mode': 'all', 'branch': branch}, return_value = None)
            self.assertEqual(force.call_args[0][4]['branch'], branch)

    def test_each_branch_has_its_own_test_list(self):
        self.store.save_catalog({'modules': {'z': {'class': 'Z', 'source': 'z.py'}},
                                 'tests': [{'id': 'z.only2026', 'module': 'z', 'name': 'only2026', 'output': 'o', 'has_expected': True}],
                                 'revision': 'abcdef1234567890', 'generated': 'then'}, '2026')
        main_page = self.alice.get('/r/indianlaw/new?branch=main').content.decode()
        page_2026 = self.alice.get('/r/indianlaw/new?branch=2026').content.decode()
        self.assertIn('m.a', main_page)
        self.assertNotIn('z.only2026', main_page)
        self.assertIn('z.only2026', page_2026)
        self.assertIn('abcdef12', page_2026)
        reply, force = self.submit({'mode': 'explicit', 'tests': ['m.a'], 'branch': '2026'}, return_value = None)
        force.assert_not_called()
        reply, force = self.submit({'mode': 'explicit', 'tests': ['z.only2026'], 'branch': '2026'}, return_value = None)
        self.assertEqual(force.call_args[0][4]['tests'], 'z')

    def test_a_branch_without_a_test_list_explains_what_to_do_and_hides_the_empty_picker(self):
        html = self.alice.get('/r/indianlaw/new?branch=2026').content.decode()
        self.assertIn('No test list for <strong>2026</strong> yet', html)
        self.assertIn('Refresh test list', html)
        self.assertIn('Still empty after a minute?', html)
        self.assertNotIn('id="picker"', html)
        self.assertNotIn('0 selected', html)
        self.assertIn('Run everything on 2026', html)
        self.assertIn('/r/indianlaw/new?branch=main', html)
        self.assertIn('branch-tab', html)
        self.assertIn('no list yet', html)

    def test_the_empty_page_can_still_start_a_run_of_everything(self):
        reply, force = self.submit({'mode': 'all', 'branch': '2026', 'reason': 'no list yet'}, return_value = None)
        self.assertEqual(force.call_args[0][4]['tests'], 'all')
        self.assertEqual(force.call_args[0][4]['branch'], '2026')

    def test_a_failed_refresh_shows_why_and_a_good_refresh_clears_it(self):
        self.store.save_catalog_error('2026', '2026: This branch has no regression.MODULES')
        html = self.alice.get('/r/indianlaw/new?branch=2026').content.decode()
        self.assertIn('The last refresh failed', html)
        self.assertIn('This branch has no regression.MODULES', html)
        self.store.save_catalog({'modules': {'z': {'class': 'Z', 'source': 'z.py'}}, 'tests': [
            {'id': 'z.t', 'module': 'z', 'name': 't', 'output': 'o', 'has_expected': True}], 'revision': 'abc', 'generated': 'now'}, '2026')
        html = self.alice.get('/r/indianlaw/new?branch=2026').content.decode()
        self.assertNotIn('The last refresh failed', html)
        self.assertIn('1 module, 1 test,', html)

    def test_counts_use_the_right_plural(self):
        html = self.alice.get('/r/indianlaw/new?branch=main').content.decode()
        self.assertIn('3 tests', html)
        self.assertNotIn('1 tests', html)

    def test_refresh_asks_buildbot_to_read_the_branch_and_needs_a_login(self):
        with mock.patch.object(buildbot_client, 'force_build', return_value = None) as force:
            reply = self.bob.post('/r/indianlaw/catalog/refresh', {'branch': '2026'})
            self.assertEqual(reply.status_code, 302)
            self.assertEqual(force.call_args[0][3], 'catalog-indianlaw')
            self.assertEqual(force.call_args[0][4], {'branch': '2026', 'reason': 'bob: refresh test list'})
            force.reset_mock()
            reply = self.client_class().post('/r/indianlaw/catalog/refresh', {'branch': '2026'})
            self.assertIn('/login', reply['Location'])
            self.alice.post('/r/indianlaw/catalog/refresh', {'branch': 'feature'})
            force.assert_not_called()
            self.assertEqual(self.alice.get('/r/indianlaw/catalog/refresh').status_code, 405)

    def test_unknown_mode_is_treated_as_explicit_selection(self):
        reply, force = self.submit({'mode': 'impact', 'tests': ['m.a'], 'branch': 'main'}, return_value = None)
        self.assertEqual(force.call_args[0][4]['tests'], 'm.a')

    def test_all_mode(self):
        reply, force = self.submit({'mode': 'all', 'branch': 'main'}, return_value = None)
        self.assertEqual(force.call_args[0][4]['tests'], 'all')
        self.assertEqual(len(self.newest()['tests']), 3)

    def test_buildbot_failure_is_recorded_on_the_run(self):
        reply, force = self.submit({'mode': 'explicit', 'tests': ['m.a'], 'branch': 'main'},
                                   side_effect = buildbot_client.BuildbotError('down'))
        run = self.newest()
        self.assertEqual((run['state'], run['result']), ('finished', 'error'))
        self.assertIn('down', run['message'])
        self.assertEqual({t['status'] for t in run['tests']}, {'aborted'})      # nothing is left "pending"
        self.assertEqual(run['counts']['pending'], 0)
        self.assertIn('Could not queue the run', self.alice.get('/r/indianlaw/run/%s' % run['id']).content.decode())

    def test_validation(self):
        for data in ({'mode': 'explicit', 'branch': 'main'},
                     {'mode': 'explicit', 'tests': ['m.a'], 'branch': 'bad branch;rm'},
                     {'mode': 'explicit', 'tests': ['m.a'], 'branch': 'feature/xyz'},
                     {'mode': 'explicit', 'tests': ['not.real'], 'branch': 'main'}):
            reply, force = self.submit(data)
            self.assertEqual(reply.status_code, 302)
            force.assert_not_called()
        self.assertEqual(self.store.list_runs()[1], 0)

    def test_runs_are_recorded_under_the_logged_in_developer_not_a_typed_name(self):
        self.submit({'mode': 'all', 'branch': 'main', 'requested_by': 'bob'}, return_value = None)
        self.submit({'mode': 'all', 'branch': 'main'}, client = self.bob, return_value = None)
        self.assertEqual(sorted(r['requested_by'] for r in self.store.list_runs()[0]), ['alice', 'bob'])

    def test_buildbot_reason_starts_with_the_developer_name(self):
        reply, force = self.submit({'mode': 'all', 'branch': 'main', 'reason': 'header fix'}, return_value = None)
        params = force.call_args[0][4]
        self.assertEqual((params['requested_by'], params['reason']), ('alice', 'alice: header fix'))
        reply, force = self.submit({'mode': 'all', 'branch': 'main'}, return_value = None)
        self.assertEqual(force.call_args[0][4]['reason'], 'alice: manual run')

    def test_the_start_page_and_starting_a_run_need_a_login(self):
        stranger = self.client_class()
        reply = stranger.get('/r/indianlaw/new')
        self.assertEqual(reply.status_code, 302)
        self.assertIn('/login?next=/r/indianlaw/new', reply['Location'])
        reply, force = self.submit({'mode': 'all', 'branch': 'main'}, client = stranger, return_value = None)
        self.assertIn('/login', reply['Location'])
        force.assert_not_called()
        self.assertEqual(stranger.get('/r/indianlaw/').status_code, 200)
        self.assertEqual(self.store.list_runs()[1], 0)

    def test_a_form_without_the_right_token_is_refused(self):
        strict = self.client_class(enforce_csrf_checks = True)
        strict.force_login(get_user_model().objects.get(username = 'alice'))
        with mock.patch.object(buildbot_client, 'force_build', return_value = None) as force:
            self.assertEqual(strict.post('/r/indianlaw/new', {'mode': 'all', 'branch': 'main'}).status_code, 403)
            self.assertEqual(strict.post('/r/indianlaw/catalog/refresh', {'branch': 'main'}).status_code, 403)
            force.assert_not_called()

    def test_new_page_says_who_the_run_will_be_recorded_as(self):
        html = self.bob.get('/r/indianlaw/new').content.decode()
        self.assertIn('<strong>bob</strong>', html)
        self.assertNotIn('name="requested_by"', html)


class RequesterFilterTest(ResultsMixin, TestCase):
    def setUp(self):
        self.build_results()
        for run_id, who in (('20260101-000001-a', 'alice'), ('20260101-000002-b', 'Auto'), ('20260101-000003-c', 'bob'),
                            ('20260101-000004-d', 'alice')):
            self.store.save_run(run_id, {'id': run_id, 'state': 'finished', 'result': 'passed', 'requested_by': who,
                                         'trigger': 'push' if who == 'Auto' else 'manual', 'tests': [], 'counts': {'total': 0}})

    def tearDown(self):
        self.drop_results()

    def test_runs_can_be_filtered_by_who_requested_them(self):
        self.assertEqual([r['id'] for r in self.store.list_runs(requested_by = 'alice')[0]],
                         ['20260101-000004-d', '20260101-000001-a'])
        html = self.client.get('/r/indianlaw/?by=Auto').content.decode()
        self.assertIn('20260101-000002-b', html)
        self.assertNotIn('20260101-000001-a', html)
        page = self.client.get('/r/indianlaw/').content.decode()
        self.assertLess(page.index('<option value="Auto"'), page.index('<option value="alice"'))


class ShardedRunPageTest(ResultsMixin, TestCase):
    def setUp(self):
        self.build_results()
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.call_with_fake('cmd_plan', self.results, self.work)
            fixtures.call_with_fake('cmd_shard', self.results, self.work, shard_index = 2, worker = 'w-other')

    def tearDown(self):
        self.drop_results()

    def test_run_page_lists_each_shard_with_its_worker_and_state(self):
        html = self.client.get('/r/indianlaw/run/r1').content.decode()
        self.assertIn('Workers', html)
        self.assertIn('w-other', html)
        self.assertIn('badge passed', html)
        self.assertIn('badge pending', html)

    def test_live_partial_and_api_reflect_shard_progress(self):
        self.assertIn('other.only', self.client.get('/r/indianlaw/run/r1?partial=1').content.decode())
        data = self.client.get('/r/indianlaw/api/run/r1').json()
        self.assertEqual(data['counts']['passed'], 1)
        self.assertEqual(data['counts']['pending'], 7)
        self.assertEqual(data['state'], 'running')


class StopRunTest(ResultsMixin, TestCase):
    def setUp(self):
        self.build_results()
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.call_with_fake('cmd_plan', self.results, self.work)
        self.client.force_login(make_user('alice'))
        self.set_owner('alice')
        self.outcome = {'builds': [11, 12], 'requests': [], 'parent_started': True, 'errors': []}

    def set_owner(self, name):
        run = self.store.get_run('r1')
        run['requested_by'] = name
        self.store.save_run('r1', run)

    def stop_as(self, user, **post):
        self.client.force_login(user)
        with mock.patch.object(buildbot_client, 'stop_run', return_value = self.outcome) as stop:
            reply = self.client.post('/r/indianlaw/run/r1/stop', post)
        return reply, stop

    def tearDown(self):
        self.drop_results()

    def stop(self, **patch):
        patch.setdefault('return_value', self.outcome)
        with mock.patch.object(buildbot_client, 'stop_run', **patch) as stop:
            reply = self.client.post('/r/indianlaw/run/r1/stop')
        return reply, stop

    def test_a_running_run_shows_the_stop_button_to_a_signed_in_user(self):
        html = self.client.get('/r/indianlaw/run/r1').content.decode()
        self.assertIn('id="stop-run"', html)
        self.assertIn('action="/r/indianlaw/run/r1/stop"', html)
        self.assertNotIn('id="stop-run"', Client().get('/r/indianlaw/run/r1').content.decode())

    def test_stopping_asks_buildbot_and_keeps_the_run_record_for_the_runner(self):
        before = self.store.get_run('r1')
        reply, stop = self.stop()
        self.assertEqual(reply.status_code, 302)
        args = stop.call_args[0]
        self.assertEqual((args[0], args[3]), ('http://bb.example/', 'r1'))
        self.assertIn('alice', args[4])
        self.assertEqual(self.store.get_stop('r1')['by'], 'alice')
        after = self.store.get_run('r1')
        self.assertEqual((after['state'], after['counts']), (before['state'], before['counts']))
        html = self.client.get('/r/indianlaw/run/r1').content.decode()
        self.assertIn('Stop requested by alice', html)
        self.assertNotIn('id="stop-run"', html)

    def test_a_second_stop_does_not_ask_buildbot_again(self):
        self.stop()
        reply, stop = self.stop()
        stop.assert_not_called()
        self.assertIn('already requested', self.client.get(reply['Location']).content.decode())

    def test_a_run_that_never_started_is_closed_by_the_page_itself(self):
        reply, stop = self.stop(return_value = dict(self.outcome, builds = [], requests = [5], parent_started = False))
        run = self.store.get_run('r1')
        self.assertEqual((run['state'], run['result']), ('aborted', 'aborted'))
        self.assertTrue(all(t['status'] == 'aborted' for t in run['tests']))
        self.assertEqual(run['counts']['aborted'], run['counts']['total'])
        self.assertIn('Stopped by alice', run['message'])

    def test_nothing_to_stop_leaves_everything_alone(self):
        reply, stop = self.stop(return_value = dict(self.outcome, builds = [], requests = []))
        self.assertIsNone(self.store.get_stop('r1'))
        self.assertIn('nothing running', self.client.get(reply['Location']).content.decode())

    def test_a_buildbot_error_is_shown_and_nothing_is_recorded(self):
        reply, stop = self.stop(side_effect = buildbot_client.BuildbotError('refused'))
        self.assertIsNone(self.store.get_stop('r1'))
        self.assertIn('Could not stop the run: refused', self.client.get(reply['Location']).content.decode())

    def test_an_ended_run_has_no_button_and_is_not_stopped(self):
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.call_with_fake('cmd_finalize', self.results, self.work)
        self.assertNotIn('id="stop-run"', self.client.get('/r/indianlaw/run/r1').content.decode())
        reply, stop = self.stop()
        stop.assert_not_called()
        self.assertIn('already ended', self.client.get(reply['Location']).content.decode())

    def test_only_signed_in_users_can_stop_and_only_by_post(self):
        anonymous = Client()
        with mock.patch.object(buildbot_client, 'stop_run') as stop:
            reply = anonymous.post('/r/indianlaw/run/r1/stop')
            getting = anonymous.get('/r/indianlaw/run/r1/stop')
        self.assertIn('/login', reply['Location'])
        self.assertIn('/login', getting['Location'])
        stop.assert_not_called()

    def test_somebody_who_is_not_staff_cannot_stop_another_persons_run(self):
        self.set_owner('bob')
        html = self.client.get('/r/indianlaw/run/r1').content.decode()
        self.assertNotIn('id="stop-run"', html)
        reply, stop = self.stop_as(make_user('alice2'), confirm = 'yes')
        stop.assert_not_called()
        self.assertIsNone(self.store.get_stop('r1'))
        self.assertIn('Only bob or an administrator', self.client.get(reply['Location']).content.decode())
        self.assertEqual(self.client.get('/r/indianlaw/run/r1/stop').status_code, 302)

    def test_an_administrator_must_confirm_before_stopping_somebody_elses_run(self):
        self.set_owner('bob')
        admin = make_user('root')
        admin.is_staff = True
        admin.save()
        self.client.force_login(admin)
        page = self.client.get('/r/indianlaw/run/r1').content.decode()
        self.assertIn('id="stop-run"', page)
        self.assertIn('href="/r/indianlaw/run/r1/stop"', page)
        reply, stop = self.stop_as(admin)
        stop.assert_not_called()
        self.assertEqual(reply.status_code, 200)
        ask = reply.content.decode()
        self.assertIn('started by <strong>bob</strong>', ask)
        self.assertIn('name="confirm" value="yes"', ask)
        self.assertIsNone(self.store.get_stop('r1'))
        self.assertEqual(self.client.get('/r/indianlaw/run/r1/stop').status_code, 200)
        reply, stop = self.stop_as(admin, confirm = 'yes')
        stop.assert_called_once()
        self.assertEqual(self.store.get_stop('r1')['by'], 'root')

    def test_an_administrator_can_stop_an_automatic_run_after_confirming(self):
        self.set_owner('Auto')
        admin = make_user('root')
        admin.is_superuser = True
        admin.save()
        reply, stop = self.stop_as(admin)
        self.assertIn('started <strong>automatically</strong>', reply.content.decode())
        stop.assert_not_called()
        reply, stop = self.stop_as(admin, confirm = 'yes')
        stop.assert_called_once()

    def test_an_ordinary_user_cannot_stop_an_automatic_run(self):
        self.set_owner('Auto')
        reply, stop = self.stop_as(make_user('alice2'), confirm = 'yes')
        stop.assert_not_called()

    def test_a_partial_refusal_by_buildbot_is_shown(self):
        reply, stop = self.stop(return_value = dict(self.outcome, errors = ['no role']))
        self.assertIn('refused part of the request: no role', self.client.get(reply['Location']).content.decode())

    def test_finalize_names_who_stopped_the_run(self):
        self.stop()
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.call_with_fake('cmd_finalize', self.results, self.work)
        run = self.store.get_run('r1')
        self.assertEqual(run['result'], 'aborted')
        self.assertEqual(run['message'], 'Stopped by alice')


class FakeBuildbot:
    """Just enough of Buildbot's REST API for stop_run: a few builds and queued requests."""
    def __init__(self, builds, requests_, refuse = False):
        self.builds, self.queued, self.refuse, self.calls = builds, requests_, refuse, []

    def Session(self):
        return self

    class Reply:
        def __init__(self, body, status = 200):
            self.body, self.status_code = body, status

        def json(self):
            return self.body

    def get(self, url, params = None, **kw):
        path = url.split('/api/v2/')[-1] if '/api/v2/' in url else url
        if 'auth/login' in url:
            return self.Reply({})
        if path == 'builders':
            return self.Reply({'builders': [{'builderid': 1, 'name': 'indianlaw-run'}, {'builderid': 2, 'name': 'indianlaw-shard'}]})
        if path == 'builds':
            return self.Reply({'builds': [b for b in self.builds if not b.get('stopped')]})
        if path == 'buildrequests':
            return self.Reply({'buildrequests': [r for r in self.queued if not r.get('cancelled')]})
        if path.startswith('buildsets/'):
            bsid = int(path.split('/')[1])
            run = [r['run'] for r in self.queued if r['buildsetid'] == bsid][0]
            return self.Reply({'properties': [{'run_id': [run, 'Force Build Form']}]})
        raise AssertionError(url)

    def post(self, url, json = None, **kw):
        self.calls.append((url.split('/api/v2/')[-1], json['method']))
        if self.refuse:
            return self.Reply({'error': {'message': 'not allowed'}}, 403)
        kind, number = url.split('/api/v2/')[-1].split('/')
        pool, key = (self.builds, 'buildid') if kind == 'builds' else (self.queued, 'buildrequestid')
        for item in pool:
            if item[key] == int(number):
                item['stopped' if kind == 'builds' else 'cancelled'] = True
        return self.Reply({'result': None})


class StopRunClientTest(TestCase):
    def run_client(self, fake):
        with mock.patch.object(buildbot_client.requests, 'Session', fake.Session):
            return buildbot_client.stop_run('http://bb.example/', 'ui', 'pw', 'r1', 'why', parent_builder = 'indianlaw-run')

    def test_stops_the_parent_and_the_module_builds_and_cancels_queued_requests_of_that_run_only(self):
        fake = FakeBuildbot(
            [{'buildid': 10, 'builderid': 1, 'properties': {'run_id': ['r1', 'x']}},
             {'buildid': 11, 'builderid': 2, 'properties': {'run_id': ['r1', 'x']}},
             {'buildid': 99, 'builderid': 2, 'properties': {'run_id': ['other', 'x']}}],
            [{'buildrequestid': 5, 'buildsetid': 50, 'run': 'r1'}, {'buildrequestid': 6, 'buildsetid': 60, 'run': 'other'}])
        outcome = self.run_client(fake)
        self.assertEqual(sorted(outcome['builds']), [10, 11])
        self.assertEqual(len(fake.calls), len(set(fake.calls)))
        self.assertEqual(outcome['requests'], [5])
        self.assertTrue(outcome['parent_started'])
        self.assertNotIn(('builds/99', 'stop'), fake.calls)
        self.assertNotIn(('buildrequests/6', 'cancel'), fake.calls)

    def test_a_run_whose_own_build_never_started_is_reported_as_such(self):
        fake = FakeBuildbot([], [{'buildrequestid': 5, 'buildsetid': 50, 'run': 'r1'}])
        outcome = self.run_client(fake)
        self.assertEqual((outcome['builds'], outcome['requests'], outcome['parent_started']), ([], [5], False))

    def test_a_refusal_from_buildbot_is_an_error(self):
        fake = FakeBuildbot([{'buildid': 10, 'builderid': 1, 'properties': {'run_id': ['r1', 'x']}}], [], refuse = True)
        with self.assertRaises(buildbot_client.BuildbotError) as caught:
            self.run_client(fake)
        self.assertIn('not allowed', str(caught.exception))


class RunListPagingTest(ResultsMixin, TestCase):
    def setUp(self):
        self.build_results()
        for i in range(35):
            run_id = '20260101-%06d-ui-aaaa' % i
            self.store.save_run(run_id, {'id': run_id, 'state': 'finished', 'result': 'passed', 'branch': 'main',
                                         'requested_by': 'a', 'revision': 'abcdef12', 'tests': [],
                                         'counts': {'total': 0}, 'created': '2026-01-01T10:00:00+0000'})

    def tearDown(self):
        self.drop_results()

    def test_the_run_list_offers_older_runs_and_shows_the_real_total(self):
        html = self.client.get('/r/indianlaw/').content.decode()
        self.assertIn('35 runs', html)
        self.assertIn('page=2', html)
        self.assertIn('Older', html)
        second = self.client.get('/r/indianlaw/?page=2').content.decode()
        self.assertIn('Newer', second)
        self.assertNotIn('page=3', second)


class OverviewTest(ResultsMixin, TestCase):
    """The start page, the repo page with its branches, and old addresses."""

    def setUp(self):
        self.build_results()
        make_repo('egazette', branches = ('master',), name = 'eGazette', adapter = 'command',
                  options = {'checks': 'smoke.ok | true'})
        with contextlib.redirect_stdout(io.StringIO()):
            fixtures.run_with_fake(self.results, self.work, trigger = 'push')
        self.client.force_login(make_user('alice'))

    def tearDown(self):
        self.drop_results()

    def test_the_start_page_lists_every_repo_with_its_branches(self):
        html = self.client.get('/').content.decode()
        self.assertIn('Indian Law', html)
        self.assertIn('eGazette', html)
        self.assertIn('/r/egazette/', html)
        self.assertIn('Module tests', html)
        self.assertIn('Command checks', html)

    def test_the_start_page_is_one_card_per_repository_with_each_branch_history(self):
        html = self.client.get('/').content.decode()
        self.assertNotIn('class="stats', html)
        self.assertNotIn('health-hero', html)                # no headline over the cards
        self.assertNotIn('Everything is passing', html)
        self.assertNotIn('branch is failing', html)
        self.assertIn('class="pip failed"', html)
        self.assertIn('5 failing', html)

    def test_a_card_has_no_summary_label_or_coloured_stripe_only_the_result_of_each_branch(self):
        html = self.client.get('/').content.decode()
        self.assertNotIn('class="health', html)
        self.assertNotRegex(html, r'class="repo-card [a-z]')            # the card carries no state class
        for word in ('Failing', 'Passing', 'Stuck', 'No runs yet'):
            self.assertNotIn('>%s<' % word, html)
        cards = html.split('<article class="repo-card">')[1:]
        self.assertEqual(len(cards), 2)
        failing = [c for c in cards if '5 failing' in c]
        self.assertEqual(len(failing), 1)                                   # one repository failed, the other card is untouched
        self.assertIn('Run tests', failing[0])

    def test_a_branch_that_was_never_tested_says_so_on_its_row(self):
        for path in ('indianlaw', 'egazette'):
            RepoProfile.objects.filter(key = path).update(enabled = (path == 'egazette'))
        html = self.client.get('/').content.decode()
        self.assertIn('<article class="repo-card">', html)
        self.assertIn('no runs yet', html)
        self.assertNotIn('Nothing has been tested yet', html)

    def test_a_disabled_repository_keeps_its_card_and_its_results_but_is_blocked(self):
        RepoProfile.objects.filter(key = 'indianlaw').update(enabled = False)
        html = self.client.get('/').content.decode()
        card = html.split('<article class="repo-card blocked">')[1].split('</article>')[0]
        self.assertIn('Indian Law', card)
        self.assertIn('class="pip failed"', card)                                     # the results of its earlier runs are still shown
        self.assertIn('Indian Law is blocked. Please contact the administrator.', card)
        self.assertNotIn('Run tests', card)
        self.assertIn('Run tests', html.split('<article class="repo-card">')[1])      # the other repository is untouched
        self.assertEqual(self.client.get('/r/indianlaw/').status_code, 200)
        self.assertIn('/r/indianlaw/run/r1', self.client.get('/r/indianlaw/').content.decode())

    def test_an_administrator_is_told_how_to_turn_a_disabled_repository_on(self):
        RepoProfile.objects.filter(key = 'indianlaw').update(enabled = False)
        boss = self.client_class()
        boss.force_login(make_user('boss', is_staff = True))
        card = boss.get('/').content.decode().split('<article class="repo-card blocked">')[1].split('</article>')[0]
        self.assertIn('Indian Law is disabled. Enable it under Manage repositories to run tests.', card)

    def test_the_sidebar_still_lists_a_disabled_repository_marked_as_blocked(self):
        RepoProfile.objects.filter(key = 'egazette').update(enabled = False)
        html = self.client.get('/').content.decode()
        side = html.split('class="nav-title">Repositories')[1].split('</aside>')[0]
        self.assertIn('eGazette', side)
        self.assertIn('blocked', side)

    def test_each_repo_has_its_own_results(self):
        self.assertIn('/r/indianlaw/run/r1', self.client.get('/r/indianlaw/').content.decode())
        self.assertNotIn('/run/r1', self.client.get('/r/egazette/').content.decode())
        self.assertEqual(self.client.get('/r/egazette/run/r1').status_code, 404)

    def test_clicking_a_branch_shows_only_its_runs(self):
        html = self.client.get('/r/indianlaw/?branch=main').content.decode()
        self.assertNotIn('/r/indianlaw/run/r1', html.split('<tbody>')[1])
        self.assertIn('/r/indianlaw/run/r1', self.client.get('/r/indianlaw/?branch=testbranch').content.decode().split('<tbody>')[1])

    def test_the_branch_cards_come_from_the_repo_profile_in_its_order(self):
        html = self.client.get('/r/indianlaw/').content.decode()
        self.assertLess(html.index('?branch=main'), html.index('?branch=2026'))
        self.assertLess(html.index('?branch=2026'), html.index('?branch=testbranch'))

    def test_an_unknown_repo_is_a_404(self):
        self.assertEqual(self.client.get('/r/nope/').status_code, 404)
        self.assertEqual(self.client.get('/r/nope/new').status_code, 404)

    def test_an_old_run_address_leads_to_the_repo_that_has_the_run(self):
        reply = self.client.get('/run/r1')
        self.assertEqual((reply.status_code, reply['Location']), (302, '/r/indianlaw/run/r1'))
        self.assertEqual(self.client.get('/run/nope').status_code, 404)

    def test_a_disabled_repo_cannot_start_a_run_or_refresh_its_test_list(self):
        RepoProfile.objects.filter(key = 'indianlaw').update(enabled = False)
        with mock.patch.object(buildbot_client, 'force_build') as force:
            reply = self.client.post('/r/indianlaw/new', {'mode': 'all', 'branch': 'main'})
            self.assertEqual((reply.status_code, reply['Location']), (302, '/r/indianlaw/'))
            self.assertIn('blocked. Please contact the administrator', ' '.join(m.message for m in get_messages(reply.wsgi_request)))
            reply = self.client.get('/r/indianlaw/new')                                   # the page to pick tests is not offered either
            self.assertEqual((reply.status_code, reply['Location']), (302, '/r/indianlaw/'))
            reply = self.client.post('/r/indianlaw/catalog/refresh', {'branch': 'main'})
            self.assertEqual(reply.status_code, 302)
        force.assert_not_called()

    def test_each_repo_uses_its_own_buildbot_schedulers(self):
        self.store.save_catalog({'modules': {'m': {}}, 'tests': [{'id': 'm.a', 'module': 'm', 'name': 'a', 'output': None}]}, 'main')
        with mock.patch.object(buildbot_client, 'force_build', return_value = None) as force:
            self.client.post('/r/indianlaw/new', {'mode': 'all', 'branch': 'main'})
            self.client.post('/r/egazette/new', {'mode': 'all', 'branch': 'master'})
            self.client.post('/r/egazette/catalog/refresh', {'branch': 'master'})
        self.assertEqual([c[0][3] for c in force.call_args_list], ['force-indianlaw-main', 'force-egazette-master', 'catalog-egazette'])


class HelpersTest(TestCase):
    def test_whole_modules_collapse(self):
        catalog = {'tests': [{'id': 'm.a', 'module': 'm'}, {'id': 'm.b', 'module': 'm'}, {'id': 'n.c', 'module': 'n'}, {'id': 'n.d', 'module': 'n'}]}
        self.assertEqual(views.compact_specs(['m.a', 'm.b', 'n.c'], catalog), 'm n.c')
        self.assertEqual(views.compact_specs(['m.a', 'n.c', 'n.d'], catalog), 'n m.a')

    def test_buildbot_client_requires_a_url(self):
        with self.assertRaises(buildbot_client.BuildbotError):
            buildbot_client.force_build('', 'u', 'p', 's', {})


class RepositoryStatusTest(ResultsMixin, TestCase):
    """The repository page says whether a run can start, and what to do when it cannot."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.build_results()

    @classmethod
    def tearDownClass(cls):
        cls.drop_results()
        super().tearDownClass()

    def setUp(self):
        self.boss = self.client_class()
        self.boss.force_login(make_user('boss', is_staff = True))
        self.plain = self.client_class()
        self.plain.force_login(make_user('plain'))

    def page(self, client, workers):
        with mock.patch('ciweb.runs.views.connected_workers', return_value = workers):
            return client.get('/r/indianlaw/').content.decode()

    def test_the_strip_counts_the_connected_workers(self):
        html = self.page(self.boss, {'indianlaw-w1': {'connected': True, 'busy': 0}, 'indianlaw-w2': {'connected': True, 'busy': 1}})
        self.assertIn('class="status-strip"', html)
        self.assertIn('2 of 3 connected', html)
        self.assertIn('Nightly runs', html)
        self.assertNotIn('Up to date', html)
        self.assertNotIn('current settings', html)
        self.assertNotIn('class="alert', html)

    def test_with_no_worker_connected_an_administrator_is_offered_the_way_out(self):
        html = self.page(self.boss, {})
        self.assertIn('No worker is connected', html)
        self.assertIn('0 of 3 connected', html)
        self.assertIn('/settings/repos/indianlaw/workers', html)
        self.assertIn('Create and start workers', html)

    def test_the_alert_button_says_what_the_switches_allow(self):
        with override_settings(AUTO_CREATE_WORKERS = True, AUTO_START_WORKERS = False):
            html = self.page(self.boss, {})
            self.assertIn('>Create workers<', html)
            self.assertIn('Press &quot;Create workers&quot; to continue', html)
        with override_settings(AUTO_CREATE_WORKERS = False, AUTO_START_WORKERS = True):
            self.assertIn('>Start workers<', self.page(self.boss, {}))
        with override_settings(AUTO_CREATE_WORKERS = False, AUTO_START_WORKERS = False):
            html = self.page(self.boss, {})
            self.assertNotIn('/settings/repos/indianlaw/workers', html)
            self.assertIn('bin/create-workers indianlaw, then bin/workers start indianlaw', html)

    def test_other_people_are_told_whom_to_ask_and_get_no_button(self):
        html = self.page(self.plain, {})
        self.assertIn('No worker is connected', html)
        self.assertIn('Ask an administrator to start the workers', html)
        self.assertNotIn('Create and start workers', html)

    def test_waiting_runs_are_counted_in_the_alert(self):
        self.store.save_run('q1', {'id': 'q1', 'state': 'queued', 'branch': 'main', 'created': '2026-11-27T10:00:00+0530', 'tests': [], 'counts': {}})
        html = self.page(self.boss, {})
        self.assertIn('1 run is waiting for one', html)

    def test_when_buildbot_cannot_be_reached_the_page_says_so(self):
        html = self.page(self.boss, None)
        self.assertIn('Buildbot cannot be reached', html)
        self.assertIn('Unknown', html)

    def test_a_disabled_repository_says_so_and_offers_no_way_to_run_tests(self):
        from ciweb.repos.models import RepoProfile
        RepoProfile.objects.filter(key = 'indianlaw').update(enabled = False)
        try:
            workers = {'indianlaw-w1': {'connected': True, 'busy': 0}}
            admin = self.page(self.boss, workers)
            self.assertIn('This repository is disabled', admin)
            self.assertIn('Enable it under Manage repositories', admin)
            other = self.page(self.plain, workers)
            self.assertIn('This repository is blocked', other)
            self.assertIn('Please contact the administrator', other)
            for html in (admin, other):
                self.assertIn('status-strip', html)                                  # the page and its results stay readable
                self.assertNotIn('/r/indianlaw/new', html)                           # no Run tests button, no link to pick tests
        finally:
            RepoProfile.objects.filter(key = 'indianlaw').update(enabled = True)

    def test_add_branch_is_a_small_button_for_administrators_only(self):
        html = self.page(self.boss, {'indianlaw-w1': {'connected': True, 'busy': 0}})
        self.assertIn('data-open-dialog="add-branch-dialog"', html)
        self.assertNotIn('add-tile', html)
        self.assertNotIn('add-branch-dialog', self.page(self.plain, {'indianlaw-w1': {'connected': True, 'busy': 0}}))

    def test_a_page_never_waits_long_for_buildbot(self):
        with mock.patch.object(buildbot_client, 'worker_states', side_effect = buildbot_client.BuildbotError('down')) as asked:
            self.assertIsNone(REAL_CONNECTED_WORKERS())
        self.assertEqual(asked.call_args.kwargs.get('timeout'), 3)

from ciweb.repos.models import Branch, RepoProfile
from ciweb.repos.tests.test_settings import SettingsTestBase, post_data
from ciweb.runs.tests.test_views import make_repo, make_user
from hub import repos as hub_repos


class QuickAddTest(SettingsTestBase):
    def setUp(self):
        super().setUp()
        self.profile = make_repo('egazette', branches = ('master',))

    def add(self, **post):
        post.setdefault('name', 'release/1.0')
        return self.admin.post('/settings/repos/egazette/branches/add', post)

    def test_an_administrator_adds_a_branch_from_the_repo_page(self):
        reply = self.add(scheduled = 'on', cron_hour = '3', cron_minute = '30')
        self.assertEqual(reply.status_code, 302)
        branch = Branch.objects.get(name = 'release/1.0')
        self.assertEqual((branch.scheduled, branch.cron_hour, branch.cron_minute), (True, '3', '30'))
        config = self.snapshot_repos()['egazette']
        self.assertEqual(config.branch_cron('release/1.0'), ('3', '30'))
        self.assertEqual(config.force_scheduler_for('release/1.0'), 'force-egazette-release_1_0')
        self.assertIn('Added the branch release/1.0', self.admin.get(reply['Location']).content.decode())

    def test_the_branch_can_be_for_requests_only(self):
        self.add(name = 'dev')
        self.assertFalse(Branch.objects.get(name = 'dev').scheduled)
        self.assertNotIn('dev', self.snapshot_repos()['egazette'].scheduled_branches)

    def test_a_bad_name_a_bad_time_or_a_duplicate_adds_nothing(self):
        for post in ({'name': 'bad name!'}, {'name': 'ok', 'cron_hour': '99'}, {'name': 'master'}, {'name': 'a..b'}):
            reply = self.add(**post)
            self.assertEqual(reply.status_code, 302)
        self.assertEqual(Branch.objects.count(), 1)

    def test_only_administrators_can_add_a_branch(self):
        user = self.client_class()
        user.force_login(make_user('plain'))
        self.assertEqual(user.post('/settings/repos/egazette/branches/add', {'name': 'x'}).status_code, 403)
        self.assertEqual(Branch.objects.count(), 1)

    def test_only_administrators_see_the_add_button(self):
        page = '/r/egazette/'
        self.assertIn('id="add-branch-dialog"', self.admin.get(page).content.decode())
        user = self.client_class()
        user.force_login(make_user('plain'))
        self.assertNotIn('add-branch-dialog', user.get(page).content.decode())


class BranchFormTest(SettingsTestBase):
    def test_each_branch_keeps_its_own_time(self):
        self.admin.post('/settings/repos/new', post_data(**{
            'branch-0-cron_hour': '', 'branch-0-cron_minute': '',
            'branch-1-cron_hour': '5', 'branch-1-cron_minute': '*/20', 'branch-1-scheduled': 'on'}))
        config = self.snapshot_repos()['egazette']
        self.assertEqual(config.branch_cron('master'), ('3', '15'))          # the repo's own time
        self.assertEqual(config.branch_cron('dev'), ('5', '*/20'))
        self.assertEqual(sorted(config.scheduled_branches), ['dev', 'master'])

    def test_a_bad_time_is_reported_on_the_form_and_nothing_is_saved(self):
        reply = self.admin.post('/settings/repos/new', post_data(**{'branch-1-cron_hour': '31'}))
        self.assertEqual(reply.status_code, 200)
        self.assertFalse(RepoProfile.objects.exists())

    def test_the_form_has_an_add_branch_button_and_a_template_row(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertIn('id="add-branch"', html)
        self.assertIn('id="branch-template"', html)
        self.assertIn('__prefix__', html)
        self.assertIn('Every night', html)


class EmptyBranchRowTest(SettingsTestBase):
    """The edit page shows the saved branches and no extra empty row; a new repository starts with one to type in."""

    def rows(self, url):
        html = self.admin.get(url).content.decode()
        shown = html.split('<template id="branch-template">')[0]                      # the rows before the template for new ones
        management = html.split('name="branch-TOTAL_FORMS"')[1].split('value="')[1].split('"')[0]
        return shown.count('<tr class="branch-row"'), management

    def test_a_saved_repository_shows_exactly_its_branches(self):
        self.admin.post('/settings/repos/new', post_data())                              # two branches: master and dev
        self.assertEqual(self.rows('/settings/repos/egazette'), (2, '2'))

    def test_a_new_repository_starts_with_one_empty_row_to_type_in(self):
        self.assertEqual(self.rows('/settings/repos/new'), (1, '1'))

    def test_a_repository_that_lost_all_its_branches_still_gets_a_row_to_type_in(self):
        make_repo('egazette')
        Branch.objects.filter(repo__key = 'egazette').delete()
        self.assertEqual(self.rows('/settings/repos/egazette'), (1, '1'))

    def test_saving_the_page_again_without_changes_keeps_the_same_branches(self):
        self.admin.post('/settings/repos/new', post_data())
        html = self.admin.get('/settings/repos/egazette').content.decode()
        self.assertEqual(html.split('<template id="branch-template">')[0].count('value="master"'), 1)
        reply = self.admin.post('/settings/repos/egazette', post_data(**{
            'branch-INITIAL_FORMS': '2', 'branch-0-id': Branch.objects.get(name = 'master').pk,
            'branch-1-id': Branch.objects.get(name = 'dev').pk}))
        self.assertEqual(reply.status_code, 302)
        self.assertEqual(sorted(Branch.objects.values_list('name', flat = True)), ['dev', 'master'])


class NightlyWordingTest(SettingsTestBase):
    """Two switches decide whether a branch is tested by itself, so the page must name them differently and say how they combine."""

    def page(self):
        make_repo('egazette')
        return self.admin.get('/settings/repos/egazette').content.decode()

    def test_the_two_switches_have_different_names_and_the_page_says_how_they_combine(self):
        html = self.page()
        self.assertIn('Run nightly tests for this repository', html)                 # the main switch of the repository
        self.assertIn('<span>Every night</span>', html)                              # the switch of one branch
        self.assertIn('Nightly runs of this repository', html)
        self.assertIn('A branch with <strong>Every night</strong> off never uses this time', html)
        self.assertIn('it is tested only when someone runs it', html)
        self.assertNotIn('Test automatically', html)                                 # the old name of both switches

    def test_each_row_and_the_template_row_have_a_place_for_what_the_branch_will_do(self):
        html = self.page()
        before_template, template = html.split('<template id="branch-template">')
        self.assertEqual(before_template.count('class="row-note'), before_template.count('<tr class="branch-row"'))
        self.assertIn('class="row-note', template)
        self.assertIn('id="nightly-summary"', html)

    def test_the_columns_say_what_they_are(self):
        html = self.page()
        self.assertIn('<th>Tested by itself</th>', html)
        self.assertIn('Time of its nightly run', html)
        self.assertIn('empty uses the default time below', html)
        self.assertNotIn('<th>Automatic</th>', html)

    def test_the_default_time_is_called_the_default(self):
        html = self.page()
        self.assertIn('Default hour', html)
        self.assertIn('Default minute', html)

    def test_the_script_is_on_the_page(self):
        self.assertIn('repos/nightly.js', self.page())


class UnsavedChangesTest(SettingsTestBase):
    """Leaving the form with unsaved changes asks first (the script does the asking; the page has to give it what it needs)."""

    def test_the_form_page_carries_the_script_and_a_clean_start(self):
        make_repo('egazette')
        html = self.admin.get('/settings/repos/egazette').content.decode()
        self.assertIn('repos/unsaved.js', html)
        self.assertIn('data-unsaved="0"', html)
        self.assertIn('href="/settings/repos">Cancel</a>', html)                     # the link the script holds back

    def test_a_form_that_comes_back_after_a_failed_save_starts_as_unsaved(self):
        make_repo('egazette')
        reply = self.admin.post('/settings/repos/egazette', post_data(**{'cron_hour': '99'}))
        self.assertEqual(reply.status_code, 200)
        self.assertIn('data-unsaved="1"', reply.content.decode())

    def test_the_new_repository_page_has_it_too(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertIn('repos/unsaved.js', html)
        self.assertIn('data-unsaved="0"', html)

    def test_the_shared_dialog_has_a_hidden_third_button_for_the_save_choice(self):
        html = self.admin.get('/settings/repos').content.decode()
        self.assertIn('id="confirm-alt" hidden', html)
        self.assertLess(html.index('id="confirm-no"'), html.index('id="confirm-alt"'))
        self.assertLess(html.index('id="confirm-alt"'), html.index('id="confirm-yes"'))


class FormMistakesTest(SettingsTestBase):
    """What the form does when something is wrong or left empty."""

    def create(self, **overrides):
        return self.admin.post('/settings/repos/new', post_data(**overrides))

    # ---- optional and empty things are not mistakes ----

    def test_the_environment_profile_of_an_output_comparison_is_optional(self):
        reply = self.create(adapter = 'comparison', opt_comparison_env_profile = '', opt_comparison_profile_file = '', opt_comparison_loglevel = 'info')
        self.assertEqual(reply.status_code, 302)
        self.assertEqual(RepoProfile.objects.get(key = 'egazette').options['env_profile'], 'local')      # empty means the default

    def test_the_form_says_the_environment_profile_is_optional(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertIn('Optional. The application profile the tests run with', html)
        self.assertIn('Empty means local.', html)

    def test_an_empty_new_branch_row_is_ignored_whatever_its_boxes_say(self):
        """The row's Every night box is ticked by default and unticked by a click: neither makes it a branch."""
        reply = self.create(**{'branch-TOTAL_FORMS': '3', 'branch-2-name': '', 'branch-2-cron_hour': '', 'branch-2-cron_minute': ''})
        self.assertEqual(reply.status_code, 302)                                          # no "This field is required."
        self.assertEqual(sorted(Branch.objects.values_list('name', flat = True)), ['dev', 'master'])

    def test_an_empty_row_that_somebody_gave_its_own_time_is_still_not_a_branch(self):
        reply = self.create(**{'branch-TOTAL_FORMS': '3', 'branch-2-name': '', 'branch-2-scheduled': 'on', 'branch-2-cron_hour': '6'})
        self.assertEqual(reply.status_code, 302)
        self.assertEqual(Branch.objects.count(), 2)

    def test_the_hint_in_an_empty_row_does_not_look_like_a_branch(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertIn('placeholder="branch name, such as main"', html)
        self.assertNotIn('placeholder="main"', html)

    # ---- a refused save says why, in one place, with a way to each field ----

    def refused(self, **overrides):
        reply = self.create(**overrides)
        self.assertEqual(reply.status_code, 200)
        self.assertFalse(RepoProfile.objects.exists())
        return reply.content.decode()

    def test_a_refused_save_lists_every_problem_at_the_top_with_its_step_and_a_link(self):
        html = self.refused(worker_count = '99', opt_command_checks = '')
        top = html.split('class="steps"', 1)[0]                                         # above the steps and every field
        self.assertIn('id="form-errors"', top)
        self.assertIn('Nothing was saved. 2 settings need attention:', top)
        self.assertIn('<a href="#id_opt_command_checks">Checks</a> <span class="muted small">(2 Tests)</span>: This setting is required.', top)
        self.assertIn('<a href="#id_worker_count">Number of workers</a> <span class="muted small">(4 Workers)</span>: Use between 1 and 40 workers.', top)
        self.assertLess(top.index('(2 Tests)'), top.index('(4 Workers)'))                 # in the order of the page, not of the fields
        self.assertEqual(html.count('id="form-errors"'), 1)
        self.assertNotIn('they are marked below', html)                                 # one box, not two banners

    def test_a_mistake_found_in_the_second_check_is_listed_once_the_first_ones_are_fixed(self):
        html = self.refused(cron_hour = '99')                                           # cron syntax is checked after the basic fields
        self.assertIn('<a href="#id_cron_hour">Default hour</a> <span class="muted small">(3 Branches)</span>:', html)

    def test_one_problem_is_said_in_the_singular(self):
        self.assertIn('Nothing was saved. 1 setting needs attention:', self.refused(cron_minute = '99'))

    def test_a_mistake_in_a_branch_names_the_branch_and_the_setting(self):
        html = self.refused(**{'branch-1-cron_hour': '31'})
        self.assertIn('Branch 2, hour</a>', html)
        self.assertIn('href="#id_branch-1-cron_hour"', html)

    def test_the_links_lead_to_fields_that_are_on_the_page(self):
        html = self.refused(worker_count = '99', opt_command_checks = '')
        for anchor in ('id_worker_count', 'id_opt_command_checks'):
            self.assertIn('id="%s"' % anchor, html)

    def test_no_summary_when_nothing_is_wrong(self):
        self.assertNotIn('form-errors', self.admin.get('/settings/repos/new').content.decode())
        self.assertEqual(self.create().status_code, 302)


class FilesModeFormTest(SettingsTestBase):
    """Command checks in the files mode, through the form an administrator uses."""

    FILES = {'opt_command_checks': '', 'opt_command_compare': 'files', 'opt_command_cases': 'test/test_cases.csv\ntest/judgments.csv',
             'opt_command_case_command': 'python tool.py --list {list} --only {name}', 'opt_command_output_dir': 'test/actual',
             'opt_command_golden_dir': 'test/expected_html', 'opt_command_match': 'text'}

    def create(self, **overrides):
        return self.admin.post('/settings/repos/new', post_data(**dict(self.FILES, **overrides)))

    def test_a_repository_of_files_is_saved_without_any_check_lines(self):
        self.assertEqual(self.create().status_code, 302)
        options = RepoProfile.objects.get(key = 'egazette').options
        self.assertEqual((options['compare'], options['cases'], options['output_dir'], options['golden_dir'], options['match']),
                         ('files', 'test/test_cases.csv\ntest/judgments.csv', 'test/actual', 'test/expected_html', 'text'))
        self.assertEqual(options['case_command'], 'python tool.py --list {list} --only {name}')

    def test_what_the_files_mode_needs_is_listed_when_it_is_missing(self):
        reply = self.create(opt_command_cases = '', opt_command_case_command = '', opt_command_output_dir = '')
        self.assertEqual(reply.status_code, 200)
        html = reply.content.decode()
        self.assertIn('Nothing was saved. 3 settings need attention:', html)
        for label in ('List of files', 'Command to run for each file', 'Folder where the command saves its result'):
            self.assertIn('>%s</a>' % label, html)
        self.assertNotIn('>Checks</a>', html)                                          # the check lines are not needed here

    def test_a_command_that_never_uses_the_case_is_refused_with_the_reason(self):
        html = self.create(opt_command_case_command = 'python tool.py --all').content.decode()
        self.assertIn('Use {file} or {name} in it, or every file runs the same command.', html)

    def test_the_check_lines_are_still_needed_when_a_check_is_a_command(self):
        html = self.admin.post('/settings/repos/new', post_data(opt_command_checks = '')).content.decode()
        self.assertIn('>Checks</a>', html)

    def test_the_form_explains_the_mode_and_the_name_rule(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertIn('A list of files, compared with saved results', html)
        self.assertIn('your command is run for each file and what it saves is compared with the saved result of the same name', html)
        self.assertIn('How a check passes', html)
        self.assertIn('act1.html and act1.bluebell both belong to act1.pdf (act10.html does not)', html)
        self.assertIn('{list} for the CSV it came from', html)
        self.assertNotIn('base name', html)                                              # no jargon of ours on the page


class WarningDialogsTest(SettingsTestBase):
    def test_disabling_a_repo_warns_first(self):
        make_repo('egazette', name = 'eGazette')
        html = self.admin.get('/settings/repos').content.decode()
        self.assertIn('data-confirm-title="Disable eGazette?"', html)
        self.assertIn('data-confirm-ok="Yes, disable"', html)

    def test_every_page_has_the_shared_warning_dialog(self):
        html = self.admin.get('/settings/repos').content.decode()
        self.assertIn('id="confirm-dialog"', html)
        self.assertIn('runs/app.js', html)


class BrandTest(SettingsTestBase):
    def test_every_page_shows_the_ci_name_even_the_sign_in_page(self):
        from django.test import Client
        for path in ('/', '/login', '/signup'):
            html = Client().get(path).content.decode()
            self.assertIn('<span class="brand-name">Indian Kanoon CI</span>', html, path)
            self.assertNotIn('Continuous Integration', html, path)
            self.assertNotIn('>IK<', html, path)

    def test_the_overview_has_context_not_counters(self):
        make_repo('egazette')
        html = self.admin.get('/').content.decode()
        self.assertNotIn('class="stats', html)
        self.assertNotIn('branches passing', html)
        self.assertNotIn('Nothing has been tested yet', html)      # no headline: the card of the repository says it
        self.assertIn('no runs yet', html)                          # said on the row of the branch
        self.assertNotIn('Nightly at', html)                       # the card does not show a nightly time


class WritingRulesTest(SettingsTestBase):
    """The site is written in full words, and its style sheet has no fixed pixel sizes."""

    def visible_text(self, html):
        import re
        body = re.sub(r'<script.*?</script>|<style.*?</style>|<svg.*?</svg>', ' ', html, flags = re.S)
        attributes = ' '.join(m.group(2) for m in re.finditer(r'(title|placeholder|aria-label|data-confirm[-a-z]*)="([^"]*)"', body))
        return re.sub(r'<[^>]+>', ' ', body) + ' ' + attributes

    def test_no_page_uses_an_abbreviation_in_its_visible_text(self):
        import re
        make_repo('egazette', name = 'eGazette')
        banned = re.compile(r'\b(repos?|Repos?|IK|UI|ids?|diffs?|Diff|config|e\.g\.)\b')
        for path in ('/', '/r/egazette/', '/r/egazette/new', '/settings/repos', '/settings/repos/new', '/settings/repos/egazette',
                     '/settings/repos/egazette/delete', '/people', '/login', '/signup'):
            text = self.visible_text(self.admin.get(path).content.decode())
            found = sorted(set(banned.findall(text)))
            self.assertEqual(found, [], '%s uses %s' % (path, found))

    def test_the_style_sheet_has_no_pixel_sizes(self):
        import re
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()
        self.assertEqual(re.findall(r'[\d.]+\s*px\b', css), [])

    def test_the_text_size_follows_the_reader_and_the_screen(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()
        self.assertIn('font-size: clamp(100%', css)
        for width in ('70rem', '56rem', '40rem'):
            self.assertIn('@media (max-width: %s)' % width, css)

    def test_times_and_sizes_are_written_out(self):
        from ciweb.runs import fmt
        self.assertEqual(fmt.span(319), '5 minutes 19 seconds')
        self.assertEqual(fmt.span(61), '1 minute 1 second')
        self.assertEqual(fmt.size(2048), '2.0 kilobytes')


class PersonCellTest(SettingsTestBase):
    """The round letter and the name of a person are shown side by side: they need a gap, or they touch."""

    def test_the_letter_and_the_name_are_separated_by_a_gap_in_the_style_sheet(self):
        import re
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()
        rule = re.search(r'\.who-cell\s*\{([^}]*)\}', css)
        self.assertIsNotNone(rule, 'no style for .who-cell: the letter and the name touch')
        gap = re.search(r'gap:\s*([\d.]+)rem', rule.group(1))
        self.assertIsNotNone(gap, rule.group(1))
        self.assertGreaterEqual(float(gap.group(1)), 0.5)

    def test_the_people_page_and_the_run_list_use_that_wrapper(self):
        html = self.admin.get('/people').content.decode()
        self.assertIn('<span class="who-cell"><span class="avatar sm">', html)


class ThemeTest(SettingsTestBase):
    def test_every_page_offers_the_four_themes_and_sets_the_chosen_one_before_drawing(self):
        html = self.admin.get('/').content.decode()
        for name in ('paper', 'ocean', 'slate', 'midnight'):
            self.assertIn('data-theme-choice="%s"' % name, html)
        self.assertLess(html.index("localStorage.getItem('ci-theme')"), html.index('runs/app.css'))

    def test_each_theme_defines_every_colour_the_site_uses(self):
        import re
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()
        blocks = {name: re.search(r':root\[data-theme="%s"\] \{(.*?)\n\}' % name, css, re.S).group(1) for name in ('ocean', 'slate', 'midnight')}
        blocks['paper'] = re.search(r':root, :root\[data-theme="paper"\] \{(.*?)\n\}', css, re.S).group(1)
        names = {n: set(re.findall(r'(--[a-z0-9-]+):', b)) for n, b in blocks.items()}
        for name, found in names.items():
            self.assertEqual(sorted(names['paper'] - found), [], '%s lacks colours' % name)
            self.assertEqual(sorted(found - names['paper']), [], '%s has extra colours' % name)

    def test_text_colours_are_readable_in_every_theme(self):
        import re
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()

        def luminance(colour):
            r, g, b = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

        def ratio(a, b):
            la, lb = sorted((luminance(a), luminance(b)), reverse = True)
            return (la + 0.05) / (lb + 0.05)

        patterns = {'paper': r':root, :root\[data-theme="paper"\] \{(.*?)\n\}'}
        for name in ('ocean', 'slate', 'midnight'):
            patterns[name] = r':root\[data-theme="%s"\] \{(.*?)\n\}' % name
        for name, pattern in patterns.items():
            v = dict(re.findall(r'(--[a-z0-9-]+): (#[0-9a-f]{6});', re.search(pattern, css, re.S).group(1)))
            for text, ground in (('--ink', '--bg'), ('--ink', '--panel'), ('--ink-2', '--panel'), ('--muted', '--panel'), ('--muted', '--bg'),
                                 ('--accent', '--panel'), ('--accent-ink', '--accent'), ('--nav-ink', '--nav'), ('--nav-muted', '--nav'),
                                 ('--ok', '--ok-bg'), ('--bad', '--bad-bg'), ('--err', '--err-bg'), ('--warn', '--warn-bg'),
                                 ('--run', '--run-bg'), ('--idle', '--idle-bg'), ('--accent-2', '--accent-soft')):
                self.assertGreaterEqual(ratio(v[text], v[ground]), 4.5, '%s: %s on %s is %.1f' % (name, text, ground, ratio(v[text], v[ground])))


class SuiteTypeRenameTest(SettingsTestBase):
    def test_a_repository_saved_with_the_old_type_name_is_shown_with_the_new_one(self):
        make_repo('egazette', adapter = 'indianlaw')
        html = self.admin.get('/settings/repos').content.decode()
        self.assertIn('Module tests', html)
        self.assertEqual(self.admin.get('/r/egazette/').status_code, 200)

    def test_the_form_offers_the_three_types_by_their_new_names(self):
        html = self.admin.get('/settings/repos/new').content.decode()
        for label in ('Module tests', 'pytest (Python tests)', 'Command checks'):
            self.assertIn(label, html)
        self.assertNotIn('Indian Kanoon regressions', html)
        self.assertNotIn('Golden folder', html)
        self.assertNotIn('the golden file', html)


class FormActionsTest(SettingsTestBase):
    def test_the_save_and_cancel_buttons_sit_at_the_end_of_the_form_and_do_not_float(self):
        import re
        from django.contrib.staticfiles import finders
        css = open(finders.find('runs/app.css'), encoding = 'utf8').read()
        for rule in re.findall(r'\.form-actions[^{]*\{[^}]*\}', css):
            self.assertNotIn('sticky', rule)
            self.assertNotIn('fixed', rule)
        html = self.admin.get('/settings/repos/new').content.decode()
        self.assertEqual(html.count('class="form-actions"'), 1)
        self.assertLess(html.index('id="step-branches"'), html.index('class="form-actions"'))
        self.assertGreater(html.index('class="form-actions"'), html.index('How many tests at the same time'))

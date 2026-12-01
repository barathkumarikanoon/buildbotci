"""The systemd unit templates in deploy/systemd/ keep the properties that make them safe to run in production."""
import os
import re
import unittest

HERE  = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'deploy', 'systemd')
DB    = 'postgresql@localdbs.service'


def unit(name):
    with open(os.path.join(HERE, name), encoding = 'utf8') as handle:
        return handle.read()


def setting(text, key):
    return [m.group(1).strip() for m in re.finditer(r'^%s=(.*)$' % key, text, re.M)]


class UnitTest(unittest.TestCase):
    def test_master_and_web_ui_need_the_database_unit_and_wait_for_logins(self):
        for name in ('buildbot-master.service', 'ci-ui.service'):
            text = unit(name)
            self.assertIn(DB, ' '.join(setting(text, 'Requires')), name)
            self.assertIn(DB, ' '.join(setting(text, 'After')), name)
            self.assertTrue(any('bin/wait-for-db' in line for line in setting(text, 'ExecStartPre')), name)
            self.assertNotIn('postgresql.service', ' '.join(setting(text, 'After')), name)

    def test_master_and_web_ui_name_the_same_settings_file(self):
        master, web = unit('buildbot-master.service'), unit('ci-ui.service')
        self.assertEqual(setting(master, 'EnvironmentFile'), ['/home/sushant/bb-master.env'])
        self.assertIn('CI_ENV=/home/sushant/bb-master.env', setting(master, 'Environment'))   # wait-for-db and clean-worktrees need the name
        self.assertIn('CI_ENV=/home/sushant/bb-master.env', setting(web, 'Environment'))
        self.assertEqual(setting(master, 'AssertPathExists'), setting(web, 'AssertPathExists'))
        self.assertNotIn('bb-master.env', unit('buildbot-worker@.service').replace('do NOT load bb-master.env', ''))

    def test_a_stopped_or_crashed_master_leaves_no_checkouts_behind(self):
        master = unit('buildbot-master.service')
        self.assertEqual(setting(master, 'ExecStopPost'), ['-/home/sushant/buildbotci/bin/clean-worktrees --all'])
        self.assertEqual(setting(master, 'ExecReload'), ['/home/sushant/.buildbotci/bin/buildbot reconfig /home/sushant/.buildbotci/master'])

    def test_the_timer_sweeps_daily_and_never_removes_what_a_running_build_uses(self):
        service, timer = unit('ci-clean-worktrees.service'), unit('ci-clean-worktrees.timer')
        self.assertEqual(setting(service, 'Type'), ['oneshot'])
        self.assertEqual(setting(service, 'ExecStart'), ['/home/sushant/buildbotci/bin/clean-worktrees'])   # no --all: running builds are asked about
        self.assertIn('CI_ENV=/home/sushant/bb-master.env', setting(service, 'Environment'))
        self.assertEqual(setting(timer, 'OnCalendar'), ['*-*-* 18:00:00'])          # once a day, before the 21:00 nightly runs
        self.assertEqual(setting(timer, 'OnBootSec'), ['5min'])                      # a power cut is cleaned up without waiting a day
        self.assertEqual(setting(timer, 'Persistent'), ['true'])                     # a night the machine was off is not skipped
        self.assertIn('timers.target', ' '.join(setting(timer, 'WantedBy')))

    def test_workers_follow_the_master_and_do_not_need_the_database(self):
        text = unit('buildbot-worker@.service')
        self.assertNotIn(DB, ' '.join(setting(text, 'Requires') + setting(text, 'Wants') + setting(text, 'After')))
        self.assertIn('buildbot-master.service', ' '.join(setting(text, 'After')))

    def test_every_unit_has_limits_and_hardening(self):
        for name in ('buildbot-master.service', 'ci-ui.service', 'buildbot-worker@.service'):
            text = unit(name)
            for key in ('MemoryMax', 'TimeoutStopSec', 'NoNewPrivileges', 'PrivateTmp', 'StartLimitBurst', 'Restart'):
                self.assertTrue(setting(text, key), '%s lacks %s' % (name, key))
            self.assertEqual(setting(text, 'NoNewPrivileges'), ['yes'], name)

    def test_the_database_unit_itself_is_not_part_of_this_repository(self):
        self.assertFalse(os.path.exists(os.path.join(HERE, 'postgresql@.service')))
        self.assertFalse([n for n in os.listdir(HERE) if n.startswith('postgresql')])


if __name__ == '__main__':
    unittest.main()

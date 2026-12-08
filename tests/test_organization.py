"""Organization policy applies to verified identities and shared backlog capacity."""
import tempfile
import unittest
from datetime import datetime, timezone

from tutti import authweb, autopilot, config, organization


class OrganizationTest(unittest.TestCase):
    def setUp(self):
        self.org = {'members': {'first': 'owner', 'staff': 'member', 'guest': 'viewer'}, 'workspace_domain': 'staff.example',
                    'teams': {'design': {'members': ['staff'], 'projects': ['drawing'], 'max_parallel': 2, 'daily_runs': 3, 'priority': 1}}}
        self.cfg = {'organization': self.org, 'projects': {'drawing': {'self_improve': {'autopilot_repo': 'app'}}}}

    def test_priority_and_run_budget_across_completed_and_running_work(self):
        self.assertEqual(organization.errors(self.cfg), [])
        self.assertEqual(config.project_priority(self.cfg, 'drawing'), 1)
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        today = now.timestamp()
        task = {'repo': 'app', 'status': 'running', 'started': today, 'attempts': [{'started': today - 1}, {'started': today}]}
        self.assertEqual(autopilot.team_capacity(self.cfg, [task], {'app': 1}, now), {'design': 1})
        task['attempts'].append({'started': today})
        self.assertEqual(autopilot.team_capacity(self.cfg, [task], {'app': 1}, now), {'design': 0})

    def test_invalid_budget_or_ambiguous_project_is_refused(self):
        team = self.org['teams']['design']
        team['daily_runs'] = False
        self.assertIn('daily_runs', organization.errors(self.cfg)[0])
        team['daily_runs'] = 1
        self.org['teams']['other'] = dict(team)
        self.assertIn('just one team', organization.errors(self.cfg)[0])

    def test_roster_and_domain_control_session_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            self.cfg['project'] = {'state': folder}
            rt = authweb.Runtime(self.cfg, 4777)
            who = {'sub': 'staff', 'workspace_domain': 'staff.example'}
            self.assertEqual(authweb.signed_in(rt, {}, who, None, rt.login_cookie)[0], 200)
            self.assertEqual(rt.users.get('staff')['teams'], ['design'])
            for denied in ({'sub': 'staff'}, dict(who, sub='stranger')):
                self.assertEqual(authweb.signed_in(rt, {}, denied, None, rt.login_cookie)[0], 403)
            self.assertEqual(authweb.organization_refusal(rt.users.get('guest'), authweb.SCHEDULE)[0], 403)
            self.assertIsNone(authweb.organization_refusal(rt.users.get('staff'), authweb.SCHEDULE))

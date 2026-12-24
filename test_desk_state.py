"""Tests for shared desk state: two-person approval, history, feedback, engagement, and dispatch helpers."""
import importlib.util
import pathlib
import unittest

import desk_store

ROOT = pathlib.Path(__file__).parent
SPEC = importlib.util.spec_from_file_location('desk_api', ROOT / 'api' / 'desk.py')
desk_api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(desk_api)

NOW = '2026-12-24T18:00:00Z'


class ApprovalTests(unittest.TestCase):
    def test_two_approvals_required(self):
        first = desk_store.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice', required=2)
        self.assertEqual(first['status'], 'pending')
        self.assertEqual([a['by'] for a in first['approvals']], ['alice'])
        self.assertEqual(first['history'][-1]['action'], 'Approval recorded')
        self.assertEqual(first['history'][-1]['detail'], '1 of 2 approvals')

        repeat = desk_store.merge_decision(first, {'status': 'approved'}, now=NOW, approver='alice', required=2)
        self.assertEqual(repeat['status'], 'pending')
        self.assertEqual(len(repeat['approvals']), 1)
        self.assertEqual(len(repeat['history']), len(first['history']))

        second = desk_store.merge_decision(repeat, {'status': 'approved'}, now=NOW, approver='bob', required=2)
        self.assertEqual(second['status'], 'approved')
        self.assertEqual(sorted(a['by'] for a in second['approvals']), ['alice', 'bob'])
        self.assertEqual(second['history'][-1]['action'], 'Approved')
        self.assertEqual(second['history'][-1]['by'], 'bob')

    def test_schedule_waits_for_two_approvals(self):
        one = desk_store.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice', required=2)
        with self.assertRaises(ValueError):
            desk_store.merge_decision(one, {'status': 'scheduled', 'scheduled': '2026-12-25T12:00:00Z',
                                           'recipients': 'a@example.com'}, now=NOW, approver='alice', required=2)
        two = desk_store.merge_decision(one, {'status': 'approved'}, now=NOW, approver='bob', required=2)
        scheduled = desk_store.merge_decision(two, {'status': 'scheduled', 'scheduled': '2026-12-25T12:00:00Z',
                                                    'recipients': 'a@example.com'}, now=NOW, approver='alice', required=2)
        self.assertEqual(scheduled['status'], 'scheduled')
        self.assertEqual(scheduled['history'][-1]['action'], 'Scheduled')

    def test_single_approval_default(self):
        ok = desk_store.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice')
        self.assertEqual(ok['status'], 'approved')
        self.assertEqual(ok['approvals'][0]['by'], 'alice')

    def test_reject_clears_approvals(self):
        one = desk_store.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice', required=2)
        rejected = desk_store.merge_decision(one, {'status': 'rejected', 'notes': 'Fix the intro'}, now=NOW,
                                             approver='bob', required=2)
        self.assertEqual(rejected['status'], 'rejected')
        self.assertNotIn('approvals', rejected)
        self.assertEqual(rejected['history'][-1]['action'], 'Rejected')

    def test_required_approvals_env(self):
        import os
        old = os.environ.get('REQUIRED_APPROVALS')
        try:
            os.environ['REQUIRED_APPROVALS'] = '2'
            self.assertEqual(desk_store.required_approvals(), 2)
            self.assertEqual(desk_api.required_approvals(), 2)
            os.environ['REQUIRED_APPROVALS'] = '99'
            self.assertEqual(desk_store.required_approvals(), 3)
            os.environ['REQUIRED_APPROVALS'] = 'bad'
            self.assertEqual(desk_api.required_approvals(), 1)
        finally:
            if old is None:
                os.environ.pop('REQUIRED_APPROVALS', None)
            else:
                os.environ['REQUIRED_APPROVALS'] = old


class FeedbackTests(unittest.TestCase):
    def test_feedback_and_history(self):
        d = desk_store.merge_decision({}, {'feedback': {'rating': 'up', 'note': 'Great case study'}},
                                      now=NOW, approver='alice')
        self.assertEqual(d['feedback']['rating'], 'up')
        self.assertEqual(d['feedback']['by'], 'alice')
        self.assertEqual(d['feedback']['at'], NOW)
        self.assertEqual(d['history'][-1]['action'], 'Reviewer feedback added')
        self.assertEqual(desk_api.clean_patch({'feedback': {'rating': 'up'}})['feedback']['note'], '')
        with self.assertRaises(ValueError):
            desk_store.clean_patch({'feedback': {'rating': 'meh'}})
        cleared = desk_store.merge_decision(d, {'feedback': None}, now=NOW, approver='alice')
        self.assertNotIn('feedback', cleared)
        self.assertEqual(cleared['history'][-1]['action'], 'Reviewer feedback removed')

    def test_engagement(self):
        d = desk_store.merge_decision({}, {'engagement': {'opens': '120', 'clicks': 18,
                                                          'top_story': 'USC case study', 'note': 'Strong'}},
                                      now=NOW, approver='bob')
        self.assertEqual(d['engagement']['opens'], 120)
        self.assertEqual(d['engagement']['clicks'], 18)
        self.assertEqual(d['engagement']['by'], 'bob')
        self.assertEqual(d['history'][-1]['action'], 'Engagement logged')
        self.assertIn('120 opens', d['history'][-1]['detail'])
        for bad in ({'opens': -1}, {'clicks': 'x'}, {'opens': True}, {'opens': 1000001}):
            with self.assertRaises(ValueError):
                desk_store.clean_patch({'engagement': bad})
            with self.assertRaises(ValueError):
                desk_api.clean_patch({'engagement': bad})

    def test_api_merge_matches_store(self):
        for module in (desk_store, desk_api):
            merged = module.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice', required=2)
            self.assertEqual(merged['status'], 'pending')
            self.assertEqual(merged['approvals'][0]['by'], 'alice')
            merged = module.merge_decision(merged, {'status': 'approved'}, now=NOW, approver='bob', required=2)
            self.assertEqual(merged['status'], 'approved')
            self.assertEqual(len(merged['approvals']), 2)


class DispatchTests(unittest.TestCase):
    def test_dispatch_run_steering(self):
        calls = []
        old = desk_api.dispatch_workflow
        try:
            desk_api.dispatch_workflow = lambda workflow, inputs=None, poster=None: calls.append((workflow, inputs))
            desk_api.dispatch_run()
            self.assertEqual(calls[-1], ('newsletter.yml', None))
            desk_api.dispatch_run(steering='Focus on energy this week')
            self.assertEqual(calls[-1][1], {'steering': 'Focus on energy this week'})
            desk_api.dispatch_revise('agent-1-abc', 'Make it shorter')
            self.assertEqual(calls[-1][0], 'revise.yml')
            self.assertEqual(calls[-1][1], {'draft_id': 'agent-1-abc', 'notes': 'Make it shorter'})
            with self.assertRaises(ValueError):
                desk_api.dispatch_revise('../bad', 'note')
            with self.assertRaises(ValueError):
                desk_api.dispatch_revise('agent-1-abc', '   ')
        finally:
            desk_api.dispatch_workflow = old


if __name__ == '__main__':
    unittest.main()

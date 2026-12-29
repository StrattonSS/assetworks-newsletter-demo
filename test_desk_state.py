"""Tests for shared desk state: two-person approval, history, feedback, engagement, and dispatch helpers."""
import hashlib
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import desk_store
import scheduler
import send

ROOT = pathlib.Path(__file__).parent


def load_api_module(module_name, filename):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / 'api' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


desk_api = load_api_module('desk_api', 'desk.py')
click_api = load_api_module('click_api', 'click.py')
open_api = load_api_module('open_api', 'open.py')
unsubscribe_api = load_api_module('unsubscribe_api', 'unsubscribe.py')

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

    def test_discard_clears_approvals_and_schedule(self):
        for module in (desk_store, desk_api):
            start = {'status': 'approved', 'approvals': [{'by': 'alice', 'at': NOW}],
                     'scheduled': '2026-12-27T09:00:00Z', 'recipients': ['a@example.com']}
            merged = module.merge_decision(start, {'status': 'discarded'}, now=NOW, approver='alice')
            self.assertEqual(merged['status'], 'discarded')
            self.assertNotIn('approvals', merged)
            self.assertNotIn('scheduled', merged)
            self.assertNotIn('recipients', merged)
            self.assertEqual(merged['history'][-1]['action'], 'Discarded draft')
            restored = module.merge_decision(merged, {'status': 'pending'}, now=NOW, approver='alice')
            self.assertEqual(restored['status'], 'pending')
            self.assertEqual(restored['history'][-1]['action'], 'Moved to review')


class ClickTests(unittest.TestCase):
    def sample_drafts(self):
        return {'drafts': [{
            'id': 'agent-1',
            'subject': 'Campus update',
            'stories': [{'heading': 'Post one', 'url': 'https://www.goassetworks.com/blog/post-one'}],
            'events': [],
            'events_url': 'https://www.goassetworks.com/events',
            'spotlight': None,
        }]}

    def test_allowed_link_counts_and_blocks_other_sites(self):
        drafts = self.sample_drafts()
        label, kind = click_api.resolve_target(drafts, 'agent-1', 'https://www.goassetworks.com/blog/post-one')
        self.assertEqual(label, 'Post one')
        self.assertEqual(kind, 'story')

    def test_unknown_link_is_rejected(self):
        drafts = self.sample_drafts()
        with self.assertRaises(ValueError):
            click_api.resolve_target(drafts, 'agent-1', 'https://evil.example/phish')
        with self.assertRaises(ValueError):
            click_api.resolve_target(drafts, 'missing', 'https://evil.example/phish')
        label, kind = click_api.resolve_target(drafts, 'missing', 'https://www.goassetworks.com/blog/old-post')
        self.assertEqual(kind, 'link')

    def test_update_counts_clicks_per_link(self):
        url = 'https://www.goassetworks.com/blog/post-one'
        doc = click_api.update_clicks_doc({}, 'agent-1', url, 'Post one', 'story', '2026-12-25T00:00:00Z')
        doc = click_api.update_clicks_doc(doc, 'agent-1', url, 'Post one', 'story', '2026-12-25T00:05:00Z')
        doc = click_api.update_clicks_doc(doc, 'agent-1', 'https://www.goassetworks.com/events', 'Events calendar', 'events', '2026-12-25T00:06:00Z')
        entry = doc['drafts']['agent-1']
        self.assertEqual(entry['clicks'], 3)
        self.assertEqual(entry['links'][url]['clicks'], 2)
        self.assertEqual(entry['links']['https://www.goassetworks.com/events']['clicks'], 1)
        self.assertEqual(entry['links'][url]['first_at'], '2026-12-25T00:00:00Z')
        self.assertEqual(entry['links'][url]['last_at'], '2026-12-25T00:05:00Z')

    def test_local_click_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = pathlib.Path(tmp)
            (data / 'drafts.json').write_text(json.dumps(self.sample_drafts()), encoding='utf8')
            dest = click_api.handle_local_click('agent-1', 'https://www.goassetworks.com/blog/post-one', data,
                                                now='2026-12-25T00:00:00Z')
            self.assertEqual(dest, 'https://www.goassetworks.com/blog/post-one')
            doc = json.loads((data / 'clicks.json').read_text(encoding='utf8'))
            self.assertEqual(doc['drafts']['agent-1']['clicks'], 1)
            with self.assertRaises(ValueError):
                click_api.handle_local_click('agent-1', 'https://evil.example/phish', data)


class UpgradeTrackingTests(unittest.TestCase):
    def test_variants_and_people_counts(self):
        url = 'https://www.goassetworks.com/blog/post-one'
        doc = click_api.update_clicks_doc({}, 'agent-1', url, 'Post one', 'story', '2026-12-25T00:00:00Z', person='abc12345', variant='a')
        doc = click_api.update_clicks_doc(doc, 'agent-1', url, 'Post one', 'story', '2026-12-25T00:01:00Z', person='def67890', variant='b')
        entry = doc['drafts']['agent-1']
        self.assertEqual(entry['variants']['a']['clicks'], 1)
        self.assertEqual(entry['variants']['b']['clicks'], 1)
        self.assertEqual(entry['people']['abc12345']['clicks'], 1)
        self.assertEqual(doc['people']['def67890']['clicks'], 1)

    def test_open_pixel_counts_opens(self):
        doc = open_api.update_opens_doc({}, 'agent-1', '2026-12-25T00:00:00Z', person='abc12345', variant='a')
        doc = open_api.update_opens_doc(doc, 'agent-1', '2026-12-25T00:01:00Z', person='abc12345', variant='a')
        entry = doc['drafts']['agent-1']
        self.assertEqual(entry['opens'], 2)
        self.assertEqual(entry['variants']['a']['opens'], 2)
        self.assertEqual(entry['people']['abc12345']['opens'], 2)
        self.assertEqual(doc['people']['abc12345']['opens'], 2)

    def test_unsubscribe_token_and_hash_record(self):
        token = send.unsubscribe_token('Reader@Example.com')
        self.assertEqual(token, hashlib.sha256(b'reader@example.com').hexdigest())
        self.assertEqual(unsubscribe_api.decode_token(token), token)
        self.assertNotIn('reader@example.com', send.unsubscribe_url('Reader@Example.com'))
        for bad in ('bad.token', 'a' * 63, 'g' * 64):
            with self.assertRaises(ValueError):
                unsubscribe_api.decode_token(bad)
        doc = unsubscribe_api.update_suppression_doc({}, token)
        self.assertIn(token, doc['hashes'])
        self.assertNotIn('reader@example.com', str(doc))

    def test_local_unsubscribe_writes_hash_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = unsubscribe_api.handle_local_unsubscribe(send.unsubscribe_token('reader@example.com'), tmp)
            self.assertEqual(token, send.unsubscribe_token('reader@example.com'))
            doc = json.loads((pathlib.Path(tmp) / 'suppressions.json').read_text(encoding='utf8'))
            self.assertEqual(len(doc['hashes']), 1)
            self.assertNotIn('reader@example.com', json.dumps(doc))

    def test_ab_and_consent_fields_are_gone(self):
        for module in (desk_store, desk_api):
            merged = module.merge_decision({}, {'status': 'approved'}, now=NOW, approver='alice')
            self.assertNotIn('ab_subject', merged)
            self.assertNotIn('consent_tracking', merged)
            draft = {'subject': 'A', 'stories': []}
            out = module.apply_decision(draft, {'ab_subject': 'Subject B', 'consent_tracking': True})
            self.assertNotIn('ab_subject', out)
            self.assertNotIn('consent_tracking', out)
            with self.assertRaises(ValueError):
                module.clean_patch({'ab_subject': 'Subject B'})

    def test_subscribers_need_private_store(self):
        with mock.patch.dict(os.environ, {'PRIVATE_REPO': ''}):
            result = desk_api.handle_subscribers({'op': 'list'})
            self.assertFalse(result['private_store'])
            with self.assertRaises(RuntimeError):
                desk_api.handle_subscribers({'op': 'add', 'email': 'a@example.com'})

    def test_parse_subscriber_csv(self):
        text = 'Name,Email\nAlice,alice@example.com\nBob,<bob@example.com>\nDup,ALICE@example.com\nBad,bob@\n'
        for module in (desk_store, desk_api):
            emails, invalid = module.parse_subscriber_csv(text)
            self.assertEqual(emails, ['alice@example.com', 'bob@example.com'])
            self.assertEqual(invalid, 1)
            with self.assertRaises(ValueError):
                module.parse_subscriber_csv('Name,Email\nAlice,none\n')

    def test_import_adds_new_and_skips_duplicates(self):
        saved = []
        with mock.patch.object(desk_api, 'private_settings', return_value=True), \
             mock.patch.object(desk_api, 'load_subscribers', return_value=['old@example.com']), \
             mock.patch.object(desk_api, 'load_suppressed', return_value=set()), \
             mock.patch.object(desk_api, 'save_subscribers', side_effect=lambda items: saved.append(list(items)) or items):
            result = desk_api.handle_subscribers({'op': 'import', 'csv': 'old@example.com\nnew@example.com\nnew@example.com\n'})
            self.assertTrue(result['ok'])
            self.assertEqual(result['added'], 1)
            self.assertEqual(result['duplicates'], 1)
            self.assertEqual(saved, [['old@example.com', 'new@example.com']])
            with self.assertRaises(ValueError):
                desk_api.handle_subscribers({'op': 'import', 'csv': 'Name\nAlice\n'})

    def test_remove_subscriber_by_email(self):
        saved = []
        data = ['a@example.com', 'b@example.com']

        def fake_save(items):
            saved.append(list(items))
            data[:] = items
            return items

        with mock.patch.object(desk_api, 'private_settings', return_value=True), \
             mock.patch.object(desk_api, 'load_subscribers', side_effect=lambda: list(data)), \
             mock.patch.object(desk_api, 'load_suppressed', return_value=set()), \
             mock.patch.object(desk_api, 'save_subscribers', side_effect=fake_save):
            result = desk_api.handle_subscribers({'op': 'remove', 'email': 'A@Example.com'})
            self.assertTrue(result['ok'])
            self.assertTrue(result['removed'])
            self.assertEqual(result['subscribers'], ['b@example.com'])
            self.assertEqual(saved, [['b@example.com']])
            result = desk_api.handle_subscribers({'op': 'remove', 'email': 'nobody@example.com'})
            self.assertFalse(result['removed'])
            self.assertEqual(result['subscribers'], ['b@example.com'])
            self.assertEqual(len(saved), 1)
            with self.assertRaises(ValueError):
                desk_api.handle_subscribers({'op': 'remove', 'email': ''})

    def test_unsubscribed_email_is_hidden_and_requires_confirmation_to_readd(self):
        token = send.unsubscribe_token('gone@example.com')
        blocked = {token}
        with mock.patch.object(desk_api, 'private_settings', return_value=True), \
             mock.patch.object(desk_api, 'load_subscribers', return_value=['gone@example.com', 'here@example.com']), \
             mock.patch.object(desk_api, 'load_suppressed', return_value=blocked):
            result = desk_api.handle_subscribers({'op': 'list'})
        self.assertEqual(result['subscribers'], ['here@example.com'])
        with mock.patch.object(desk_api, 'private_settings', return_value=True), \
             mock.patch.object(desk_api, 'load_subscribers', return_value=['here@example.com']), \
             mock.patch.object(desk_api, 'load_suppressed', return_value=blocked), \
             mock.patch.object(desk_api, 'save_subscribers') as save:
            result = desk_api.handle_subscribers({'op': 'add', 'email': 'gone@example.com'})
            self.assertTrue(result['needs_confirm'])
            self.assertEqual(result['unsubscribed'], ['gone@example.com'])
            save.assert_not_called()
            with mock.patch.object(desk_api, 'remove_suppression_hashes', return_value=blocked) as remove:
                result = desk_api.handle_subscribers({'op': 'add', 'email': 'gone@example.com', 'confirm_readd': True})
            remove.assert_called_once_with([token])
            save.assert_called_once_with(['here@example.com', 'gone@example.com'])
            self.assertEqual(result['subscribers'], ['here@example.com', 'gone@example.com'])
            self.assertTrue(result['readded'])

    def test_remove_suppression_hashes_writes_without_target(self):
        first = 'a' * 64
        second = 'b' * 64
        calls = []

        def fake_write(path, obj, sha, message, poster=None):
            calls.append((path, obj, sha, message))
            return 200, '', True

        with mock.patch.object(desk_api, 'github_read_json', return_value=({'hashes': [first, second]}, 'sha1')), \
             mock.patch.object(desk_api, 'github_write_json', side_effect=fake_write):
            removed = desk_api.remove_suppression_hashes([first])
        self.assertEqual(removed, {first})
        self.assertEqual(calls[0][0], 'state/suppressions.json')
        self.assertEqual(calls[0][1], {'hashes': [second]})

    def test_load_suppressed_reads_fresh_from_github_api(self):
        token = 'a' * 64
        with mock.patch.object(desk_api, 'github_read_json', return_value=({'hashes': [token]}, 'sha1')) as read:
            self.assertEqual(desk_api.load_suppressed(), {token})
        read.assert_called_once_with('state/suppressions.json', getter=None)

    def test_import_unsubscribed_requires_confirmation_and_reports_readded(self):
        token = send.unsubscribe_token('gone@example.com')
        blocked = {token}
        csv_text = 'gone@example.com\nhere@example.com\nnew@example.com\n'
        with mock.patch.object(desk_api, 'private_settings', return_value=True), \
             mock.patch.object(desk_api, 'load_subscribers', return_value=['here@example.com']), \
             mock.patch.object(desk_api, 'load_suppressed', return_value=blocked), \
             mock.patch.object(desk_api, 'save_subscribers') as save:
            result = desk_api.handle_subscribers({'op': 'import', 'csv': csv_text})
            self.assertTrue(result['needs_confirm'])
            self.assertEqual(result['unsubscribed'], ['gone@example.com'])
            save.assert_not_called()
            with mock.patch.object(desk_api, 'remove_suppression_hashes', return_value=blocked) as remove:
                result = desk_api.handle_subscribers({'op': 'import', 'csv': csv_text, 'confirm_readd': True})
            remove.assert_called_once_with({token})
            save.assert_called_once_with(['here@example.com', 'gone@example.com', 'new@example.com'])
            self.assertEqual(result['added'], 1)
            self.assertEqual(result['readded'], 1)
            self.assertEqual(result['duplicates'], 1)


class VercelScheduledSendTests(unittest.TestCase):
    def sample_draft(self):
        return {
            'id': 'agent-1',
            'subject': 'Campus update',
            'preheader': 'Short',
            'stories': [{'heading': 'Post one', 'summary': 'Summary one',
                         'url': 'https://www.goassetworks.com/blog/post-one'}],
            'events': [],
            'spotlight': None,
        }

    def test_claim_window_and_skip(self):
        now = '2026-12-25T12:00:00Z'
        fresh = {'status': 'scheduled', 'send_claim': {'by': 'vercel', 'at': '2026-12-25T11:55:00Z'}}
        stale = {'status': 'scheduled', 'send_claim': {'by': 'vercel', 'at': '2026-12-25T11:00:00Z'}}
        for module in (desk_store, desk_api):
            self.assertTrue(module.claim_is_active(fresh, now))
            self.assertFalse(module.claim_is_active(stale, now))
        drafts = {'drafts': [self.sample_draft()]}
        state = {'decisions': {'agent-1': {'status': 'scheduled', 'scheduled': '2026-12-25T11:00:00Z',
                                           'recipients': ['a@example.com']}}}
        self.assertEqual(len(scheduler.due_items(drafts, state, now)), 1)
        claimed = {'decisions': {'agent-1': dict(state['decisions']['agent-1'],
                                                   send_claim={'by': 'vercel', 'at': '2026-12-25T11:59:00Z'})}}
        self.assertEqual(scheduler.due_items(drafts, claimed, now), [])
        self.assertEqual(desk_api.due_send_items(drafts, claimed['decisions'], now), [])
        merged = desk_store.merge_decision(state['decisions']['agent-1'],
                                           {'status': 'approved', 'scheduled': None}, now=NOW, approver='alice')
        self.assertNotIn('send_claim', merged)

    def test_vercel_sends_due_draft_once_and_records_status(self):
        draft = self.sample_draft()
        decisions = {'agent-1': {'status': 'scheduled', 'scheduled': '2026-12-25T11:00:00Z',
                                 'recipients': ['a@example.com'], 'approvals': [{'by': 'alice', 'at': NOW}]}}
        server_state = {'decisions': json.loads(json.dumps(decisions))}
        public = {desk_api.DRAFTS_PATH: {'drafts': [draft]}, desk_api.STATUS_PATH: {'history': [], 'last_send': None}}

        def fake_read(path, getter=None):
            if path in public:
                return json.loads(json.dumps(public[path])), 'sha-' + path
            return {'updated_at': NOW, 'decisions': json.loads(json.dumps(server_state['decisions']))}, 'sha-state'

        def fake_write(path, obj, sha, message, poster=None):
            if path == desk_api.STATUS_PATH:
                public[path] = obj
            else:
                server_state['decisions'] = obj['decisions']
            return 200, '', True

        env = {'PRIVATE_REPO': '', 'GITHUB_TOKEN': 'tok', 'BREVO_API_KEY': 'key',
               'GITHUB_REPO': 'StrattonSS/assetworks-newsletter-demo', 'GITHUB_REF': 'main'}
        sent_result = {'ok': True, 'sent_to': ['a@example.com'], 'count': 1, 'skipped': [], 'subject': 'Campus update'}
        with mock.patch.dict(os.environ, env), \
             mock.patch.object(desk_api, 'github_read_json', side_effect=fake_read), \
             mock.patch.object(desk_api, 'github_write_json', side_effect=fake_write), \
             mock.patch.object(desk_api, 'send_email', return_value=sent_result) as sender:
            results = desk_api.send_due_from_vercel({'decisions': json.loads(json.dumps(decisions))},
                                                    now='2026-12-25T12:00:00Z')
            self.assertEqual(results, [{'draft_id': 'agent-1', 'status': 'sent', 'count': 1}])
            self.assertEqual(sender.call_count, 1)
            saved = server_state['decisions']['agent-1']
            self.assertEqual(saved['status'], 'sent')
            self.assertEqual(saved['sent_count'], 1)
            self.assertNotIn('send_claim', saved)
            status_doc = public[desk_api.STATUS_PATH]
            self.assertEqual(status_doc['last_send']['draft_id'], 'agent-1')
            self.assertEqual(status_doc['last_send']['mode'], 'SCHEDULED EMAIL')
            self.assertEqual(status_doc['history'][0]['mode'], 'SCHEDULED EMAIL')
            self.assertEqual(status_doc['history'][0]['status'], 'sent')
            again = desk_api.send_due_from_vercel({'decisions': json.loads(json.dumps(server_state['decisions']))},
                                                  now='2026-12-25T12:05:00Z')
            self.assertEqual(again, [])
            self.assertEqual(sender.call_count, 1)

    def test_large_list_left_for_backup(self):
        draft = self.sample_draft()
        emails = ['u%d@example.com' % i for i in range(30)]
        decisions = {'agent-1': {'status': 'scheduled', 'scheduled': '2026-12-25T11:00:00Z', 'recipients': emails}}
        env = {'PRIVATE_REPO': '', 'GITHUB_TOKEN': 'tok', 'BREVO_API_KEY': 'key',
               'VERCEL_SEND_MAX_RECIPIENTS': '25'}
        with mock.patch.dict(os.environ, env), \
             mock.patch.object(desk_api, 'github_read_json', return_value=({'drafts': [draft]}, 'sha')), \
             mock.patch.object(desk_api, 'send_email') as sender:
            results = desk_api.send_due_from_vercel({'decisions': decisions}, now='2026-12-25T12:00:00Z')
        self.assertEqual(results, [])
        sender.assert_not_called()


class SuppressionFailClosedTests(unittest.TestCase):
    def sample_draft(self):
        return {
            'id': 'agent-1',
            'subject': 'Campus update',
            'preheader': 'News for campus facilities teams.',
            'intro': 'This update covers practical topics for higher education facilities teams, plus events and a product highlight.',
            'stories': [{'heading': 'Post one', 'summary': 'Campus teams plan ahead.',
                         'cta': 'Read the full article', 'url': 'https://www.goassetworks.com/blog/post-one'}],
            'events': [],
            'events_url': 'https://www.goassetworks.com/events',
            'spotlight': None,
        }

    def test_load_suppressed_raises_on_read_error_or_bad_data(self):
        with mock.patch.object(desk_api, 'github_read_json', side_effect=RuntimeError('GitHub down')):
            with self.assertRaisesRegex(RuntimeError, 'suppression list'):
                desk_api.load_suppressed()
        for doc in (None, [], {'hashes': 'not-a-list'}, {'hashes': [123]}):
            with self.subTest(doc=doc), \
                 mock.patch.object(desk_api, 'github_read_json', return_value=(doc, 'sha')):
                with self.assertRaisesRegex(RuntimeError, 'suppression list'):
                    desk_api.load_suppressed()

    def test_send_stops_when_suppression_list_cannot_load(self):
        transport = mock.Mock(return_value=(200, '{"messageId":"m1"}'))
        with mock.patch.object(desk_api, 'github_read_json', side_effect=RuntimeError('GitHub down')), \
             mock.patch.object(desk_api, 'resolve_sender', return_value=('news@example.com', 'AssetWorks')):
            with self.assertRaisesRegex(RuntimeError, 'suppression list'):
                desk_api.send_email(self.sample_draft(), 'reader@example.com', transport=transport, api_key='k')
        transport.assert_not_called()


class PublicStateTests(unittest.TestCase):
    def test_public_state_hides_addresses_and_keeps_status(self):
        state = {'ok': True, 'updated_at': '2026-12-27T18:00:00Z', 'decisions': {
            'agent-1': {'status': 'scheduled', 'scheduled': '2026-12-28T17:00:00Z',
                        'recipients': ['a@example.com']},
            'agent-2': {'status': 'sent', 'sent_at': '2026-12-26T17:00:00Z', 'sent_count': 2,
                        'sent_to': ['a@example.com', 'b@example.com'], 'sent_via': 'manual'},
            'agent-3': {'status': 'pending', 'send_claim': {'by': 'vercel', 'at': 'x'}},
        }}
        with mock.patch.object(desk_api, 'read_state', return_value=state):
            out = desk_api.public_state_response()
        self.assertTrue(out['ok'])
        self.assertEqual(out['decisions']['agent-1']['status'], 'scheduled')
        self.assertEqual(out['decisions']['agent-1']['scheduled'], '2026-12-28T17:00:00Z')
        self.assertNotIn('recipients', out['decisions']['agent-1'])
        self.assertEqual(out['decisions']['agent-2']['status'], 'sent')
        self.assertEqual(out['decisions']['agent-2']['sent_count'], 2)
        self.assertNotIn('sent_to', out['decisions']['agent-2'])
        self.assertNotIn('send_claim', out['decisions']['agent-3'])


class TickTests(unittest.TestCase):
    def test_tick_key_rules(self):
        with mock.patch.dict(os.environ, {'TICK_KEY': 'secret-key'}):
            self.assertTrue(desk_api.tick_key_status(''))
            self.assertTrue(desk_api.tick_key_status('secret-key'))
            self.assertFalse(desk_api.tick_key_status('wrong'))
        with mock.patch.dict(os.environ, {'TICK_KEY': ''}):
            self.assertTrue(desk_api.tick_key_status(''))
            self.assertTrue(desk_api.tick_key_status('anything'))

    def test_tick_runs_due_check_and_rejects_wrong_key(self):
        with mock.patch.dict(os.environ, {'TICK_KEY': 'secret-key'}), \
             mock.patch.object(desk_api, 'purge_expired_discarded', return_value=[]) as purge, \
             mock.patch.object(desk_api, 'read_state', return_value={'ok': True, 'decisions': {}}) as reader, \
             mock.patch.object(desk_api, 'handle_due_drafts') as due, \
             mock.patch.object(desk_api, 'ensure_daily_agent', return_value={'checked': True, 'started': False, 'reason': ''}) as backup:
            code, body = desk_api.handle_tick('')
            self.assertEqual(code, 200)
            self.assertTrue(body['ok'])
            self.assertFalse(body['due'])
            self.assertEqual(body['purged'], [])
            self.assertEqual(body['agent_backup'], {'checked': True, 'started': False, 'reason': ''})
            purge.assert_called_once()
            reader.assert_called_once()
            due.assert_not_called()
            backup.assert_called_once()
            code, body = desk_api.handle_tick('wrong')
            self.assertEqual(code, 403)
            self.assertFalse(body['ok'])
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(purge.call_count, 1)

    def test_tick_sends_when_due(self):
        state = {'ok': True, 'decisions': {'agent-1': {'status': 'scheduled', 'scheduled': '2026-12-25T11:00:00Z',
                                                       'recipients': ['a@example.com']}}}
        sent = [{'draft_id': 'agent-1', 'status': 'sent', 'count': 1}]
        with mock.patch.dict(os.environ, {'TICK_KEY': ''}), \
             mock.patch.object(desk_api, 'purge_expired_discarded', return_value=['old-draft']), \
             mock.patch.object(desk_api, 'read_state', return_value=state), \
             mock.patch.object(desk_api, 'handle_due_drafts', return_value=(sent, False, state)) as due, \
             mock.patch.object(desk_api, 'ensure_daily_agent', return_value={'checked': True, 'started': False, 'reason': ''}):
            code, body = desk_api.handle_tick('')
        self.assertEqual(code, 200)
        self.assertTrue(body['due'])
        self.assertEqual(body['sent'], sent)
        self.assertEqual(body['purged'], ['old-draft'])
        due.assert_called_once()


class DiscardCleanupTests(unittest.TestCase):
    def _discarded(self, at, feedback_at=None, feedback_note='Keep this note'):
        decision = desk_store.merge_decision({}, {'status': 'discarded'}, now=at, approver='alice')
        if feedback_at:
            decision = desk_store.merge_decision(decision,
                                                 {'feedback': {'rating': 'up', 'note': feedback_note}},
                                                 now=feedback_at, approver='alice')
        return decision

    def test_purge_removes_only_discarded_drafts_older_than_30_days(self):
        drafts = {'drafts': [{'id': 'old'}, {'id': 'new'}, {'id': 'pending'}, {'id': 'old-pending'}]}
        state = {'decisions': {
            'old': self._discarded('2026-11-28T12:00:00Z', feedback_at='2026-12-28T12:00:00Z'),
            'new': self._discarded('2026-12-01T12:00:00Z'),
            'pending': {'status': 'pending', 'at': '2026-11-01T12:00:00Z'},
            'old-pending': {'status': 'pending', 'at': '2026-11-01T12:00:00Z',
                            'history': [{'at': '2026-11-01T12:00:00Z', 'action': 'Discarded draft'}]},
        }}
        new_drafts, new_state, removed = desk_store.purge_discarded(drafts, state, now='2026-12-29T12:00:00Z')
        self.assertEqual(removed, ['old'])
        self.assertEqual([d['id'] for d in new_drafts['drafts']], ['new', 'pending', 'old-pending'])
        self.assertEqual(sorted(new_state['decisions']), ['new', 'old-pending', 'pending'])

    def test_feedback_does_not_reset_the_discard_timer(self):
        decision = self._discarded('2026-11-28T12:00:00Z', feedback_at='2026-12-28T12:00:00Z')
        self.assertEqual(desk_store.expired_discarded_ids({'old': decision}, now='2026-12-29T12:00:00Z'), ['old'])
        self.assertEqual(desk_api.expired_discarded_ids({'old': decision}, now='2026-12-29T12:00:00Z'), ['old'])

    def test_permanent_delete_requires_discarded_status(self):
        drafts = {'drafts': [{'id': 'draft-1'}]}
        state = {'decisions': {'draft-1': {'status': 'pending'}}}
        with self.assertRaises(ValueError):
            desk_store.permanently_delete_discarded('draft-1', drafts, state)
        state['decisions']['draft-1'] = self._discarded('2026-12-28T12:00:00Z')
        new_drafts, new_state, deleted = desk_store.permanently_delete_discarded('draft-1', drafts, state)
        self.assertEqual(deleted, 'draft-1')
        self.assertEqual(new_drafts['drafts'], [])
        self.assertNotIn('draft-1', new_state['decisions'])
        with mock.patch.object(desk_api, 'state_read',
                               return_value=({'decisions': {'draft-1': {'status': 'pending'}}}, 'sha')):
            with self.assertRaises(ValueError):
                desk_api.delete_discarded_draft('draft-1')

    def test_api_manual_delete_removes_draft_and_decision(self):
        state = {'decisions': {'draft-1': self._discarded('2026-12-28T12:00:00Z')}}
        drafts = {'drafts': [{'id': 'draft-1'}, {'id': 'draft-2'}]}
        with mock.patch.object(desk_api, 'state_read', return_value=(state, 'state-sha')), \
             mock.patch.object(desk_api, 'github_read_json', return_value=(drafts, 'drafts-sha')), \
             mock.patch.object(desk_api, 'github_write_json', return_value=(200, '', True)) as write_drafts, \
             mock.patch.object(desk_api, 'state_write', return_value=(200, '', True)) as write_state:
            saved = desk_api.delete_discarded_draft('draft-1', now='2026-12-29T12:00:00Z')
        self.assertTrue(saved['ok'])
        self.assertEqual(saved['deleted'], 'draft-1')
        self.assertNotIn('draft-1', saved['decisions'])
        saved_drafts = write_drafts.call_args[0][1]
        self.assertEqual([d['id'] for d in saved_drafts['drafts']], ['draft-2'])
        saved_state = write_state.call_args[0][0]
        self.assertNotIn('draft-1', saved_state['decisions'])

    def test_local_files_purge_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            drafts_path = pathlib.Path(tmp) / 'drafts.json'
            state_path = pathlib.Path(tmp) / 'desk.json'
            desk_store.write_json(drafts_path, {'drafts': [{'id': 'old'}, {'id': 'keep'}]})
            desk_store.write_json(state_path, {'updated_at': '2026-12-01T00:00:00Z', 'decisions': {
                'old': self._discarded('2026-11-28T12:00:00Z'),
                'keep': self._discarded('2026-12-28T12:00:00Z'),
            }})
            removed = desk_store.purge_local_discarded(now='2026-12-29T12:00:00Z',
                                                       drafts_path=drafts_path, state_path=state_path)
            self.assertEqual(removed, ['old'])
            self.assertEqual([d['id'] for d in desk_store.read_json(drafts_path, {})['drafts']], ['keep'])
            self.assertNotIn('old', desk_store.load_state(state_path)['decisions'])
            saved, deleted = desk_store.delete_local_discarded('keep', now='2026-12-29T12:00:00Z',
                                                               drafts_path=drafts_path, state_path=state_path)
            self.assertEqual(deleted, 'keep')
            self.assertEqual(desk_store.read_json(drafts_path, {})['drafts'], [])
            self.assertNotIn('keep', saved['decisions'])



class AgentBackupTests(unittest.TestCase):
    def _backup(self, now, drafts=None, runs=None, hour='', dispatch_error=None):
        calls = []

        def fake_dispatch(workflow, inputs=None, poster=None):
            calls.append((workflow, inputs))
            if dispatch_error:
                raise dispatch_error

        with mock.patch.dict(os.environ, {'GITHUB_TOKEN': 'tok', 'GITHUB_WORKFLOW': 'newsletter.yml',
                                          'AGENT_BACKUP_HOUR_UTC': hour, 'AGENT_CRON_HOUR_UTC': ''}), \
             mock.patch.object(desk_api, 'github_read_json', return_value=({'drafts': drafts or []}, 'sha')), \
             mock.patch.object(desk_api, 'agent_runs', return_value=runs or []) as runs_mock, \
             mock.patch.object(desk_api, 'dispatch_workflow', side_effect=fake_dispatch):
            result = desk_api.ensure_daily_agent(now=now)
        return result, calls, runs_mock

    def test_before_backup_hour_does_nothing(self):
        result, calls, runs_mock = self._backup('2026-12-28T13:59:00Z')
        self.assertTrue(result['checked'])
        self.assertFalse(result['started'])
        self.assertEqual(calls, [])
        runs_mock.assert_not_called()

    def test_starts_backup_when_no_automatic_draft_today(self):
        drafts = [{'id': 'agent-old', 'run_source': 'scheduled', 'created_at': '2026-12-27T12:30:00+00:00'},
                  {'id': 'agent-early', 'run_source': 'scheduled', 'created_at': '2026-12-28T00:33:39+00:00'},
                  {'id': 'agent-manual', 'run_source': 'manual', 'created_at': '2026-12-28T03:40:00+00:00'}]
        runs = [{'created': desk_api._parse_dt('2026-12-27T12:30:00Z'), 'status': 'completed'},
                {'created': desk_api._parse_dt('2026-12-28T00:33:23Z'), 'status': 'completed'}]
        result, calls, _ = self._backup('2026-12-28T14:00:00Z', drafts=drafts, runs=runs)
        self.assertTrue(result['started'])
        self.assertEqual(calls, [('newsletter.yml', {'run_source': 'scheduled'})])

    def test_skips_when_automatic_draft_exists_today(self):
        drafts = [{'id': 'agent-1', 'run_source': 'scheduled', 'created_at': '2026-12-28T12:30:00+00:00'}]
        result, calls, _ = self._backup('2026-12-28T15:00:00Z', drafts=drafts)
        self.assertFalse(result['started'])
        self.assertIn('already on the desk', result['reason'])
        self.assertEqual(calls, [])

    def test_skips_when_an_agent_run_is_active(self):
        runs = [{'created': desk_api._parse_dt('2026-12-28T12:05:00Z'), 'status': 'in_progress'}]
        result, calls, _ = self._backup('2026-12-28T14:00:00Z', runs=runs)
        self.assertFalse(result['started'])
        self.assertIn('active', result['reason'])
        self.assertEqual(calls, [])

    def test_skips_when_a_run_started_since_backup_hour(self):
        runs = [{'created': desk_api._parse_dt('2026-12-28T14:30:00Z'), 'status': 'completed'}]
        result, calls, _ = self._backup('2026-12-28T16:00:00Z', runs=runs)
        self.assertFalse(result['started'])
        self.assertIn('since the backup hour', result['reason'])
        self.assertEqual(calls, [])

    def test_off_disables_backup(self):
        result, calls, _ = self._backup('2026-12-28T20:00:00Z', hour='off')
        self.assertFalse(result['checked'])
        self.assertFalse(result['started'])
        self.assertEqual(calls, [])

    def test_custom_hour_and_bad_value(self):
        result, calls, _ = self._backup('2026-12-28T16:30:00Z', hour='16')
        self.assertTrue(result['started'])
        result, calls, _ = self._backup('2026-12-28T13:59:00Z', hour='99')
        self.assertFalse(result['started'])
        self.assertEqual(calls, [])

    def test_dispatch_failure_fails_safe(self):
        result, calls, _ = self._backup('2026-12-28T14:00:00Z', dispatch_error=RuntimeError('GitHub returned HTTP 500'))
        self.assertTrue(result['checked'])
        self.assertFalse(result['started'])
        self.assertIn('HTTP 500', result['reason'])

    def test_automatic_draft_counts_from_cron_hour(self):
        start = desk_api._parse_dt('2026-12-28T12:00:00Z')
        self.assertTrue(desk_api.has_automatic_draft_since(
            {'drafts': [{'run_source': 'scheduled', 'created_at': '2026-12-28T12:10:00+00:00'}]}, start))
        self.assertFalse(desk_api.has_automatic_draft_since(
            {'drafts': [{'run_source': 'scheduled', 'created_at': '2026-12-28T00:33:00+00:00'}]}, start))
        self.assertFalse(desk_api.has_automatic_draft_since(
            {'drafts': [{'run_source': 'manual', 'created_at': '2026-12-28T12:10:00+00:00'}]}, start))
        self.assertFalse(desk_api.has_automatic_draft_since(
            {'drafts': [{'run_source': 'scheduled', 'created_at': '2026-12-27T23:50:00+00:00'}]}, start))

    def test_cron_hour_setting(self):
        with mock.patch.dict(os.environ, {'AGENT_CRON_HOUR_UTC': ''}):
            self.assertEqual(desk_api.agent_cron_hour(), 12)
        with mock.patch.dict(os.environ, {'AGENT_CRON_HOUR_UTC': '9'}):
            self.assertEqual(desk_api.agent_cron_hour(), 9)
        with mock.patch.dict(os.environ, {'AGENT_CRON_HOUR_UTC': 'off'}):
            self.assertEqual(desk_api.agent_cron_hour(), 12)


class DispatchTests(unittest.TestCase):
    def test_dispatch_run_steering(self):
        calls = []
        old = desk_api.dispatch_workflow
        try:
            desk_api.dispatch_workflow = lambda workflow, inputs=None, poster=None: calls.append((workflow, inputs))
            desk_api.dispatch_run()
            self.assertEqual(calls[-1], ('newsletter.yml', {'run_source': 'manual'}))
            desk_api.dispatch_run(steering='Focus on energy this week')
            self.assertEqual(calls[-1][1], {'run_source': 'manual', 'steering': 'Focus on energy this week'})
            desk_api.dispatch_revise('agent-1-abc', 'Make it shorter')
            self.assertEqual(calls[-1][0], 'revise.yml')
            self.assertEqual(calls[-1][1], {'draft_id': 'agent-1-abc', 'notes': 'Make it shorter'})
            with self.assertRaises(ValueError):
                desk_api.dispatch_revise('../bad', 'note')
            with self.assertRaises(ValueError):
                desk_api.dispatch_revise('agent-1-abc', '   ')
        finally:
            desk_api.dispatch_workflow = old


class SentKindTests(unittest.TestCase):
    def test_manual_send_decision_marks_sent(self):
        dec = desk_store.manual_send_decision(
            {'status': 'approved', 'approvals': [{'by': 'a', 'at': 'x'}]},
            {'count': 1, 'sent_to': ['a@example.com']},
            at='2026-12-26T17:00:00+00:00', user='me')
        self.assertEqual(dec['status'], 'sent')
        self.assertEqual(dec['sent_via'], 'manual')
        self.assertEqual(dec['sent_at'], '2026-12-26T17:00:00+00:00')
        self.assertEqual(dec['sent_count'], 1)
        self.assertEqual(dec['sent_to'], ['a@example.com'])
        self.assertEqual(dec['history'][-1]['action'], 'Sent manually')
        self.assertEqual(dec['history'][-1]['by'], 'me')

    def test_client_patch_cannot_set_sent_via(self):
        merged = desk_store.merge_decision(None, {'status': 'approved', 'sent_via': 'manual'}, approver='me')
        self.assertNotIn('sent_via', merged)

    def test_record_manual_send_writes_decision(self):
        state = {'decisions': {'agent-1': {'status': 'pending'}}}
        writes = []

        def fake_write(obj, sha, message, poster=None):
            writes.append(obj)
            return 200, '', True

        with mock.patch.object(desk_api, 'state_read', return_value=(state, 'sha')), \
             mock.patch.object(desk_api, 'state_write', side_effect=fake_write):
            decisions = desk_api.record_manual_send(
                'agent-1', {'count': 2, 'sent_to': ['a@example.com', 'b@example.com']},
                user='me', now='2026-12-26T17:00:00+00:00')
        self.assertEqual(len(writes), 1)
        saved = decisions['agent-1']
        self.assertEqual(saved['status'], 'sent')
        self.assertEqual(saved['sent_via'], 'manual')
        self.assertEqual(saved['sent_count'], 2)
        self.assertEqual(saved['sent_to'], ['a@example.com', 'b@example.com'])

    def test_scheduled_send_sets_scheduled_kind(self):
        dec = scheduler.apply_sent({'status': 'scheduled'}, {'count': 1, 'sent_to': ['a@example.com']}, 't')
        self.assertEqual(dec['sent_via'], 'scheduled')
        failed = scheduler.apply_failed(dec, 'boom', 't2')
        self.assertNotIn('sent_via', failed)
        self.assertEqual(failed['status'], 'send_failed')


if __name__ == '__main__':
    unittest.main()

"""Tests for publish checks, failure records, and email checks. No network calls."""
import json
import os
import pathlib
import tempfile
import unittest
import urllib.parse
from unittest import mock

import publish
import send


def ok_links(urls, fetcher=None):
    return [{'url': url, 'ok': True, 'status': 200, 'error': ''} for url in urls]


def sample_draft():
    return {
        'subject': 'Campus facilities update for higher education leaders',
        'preheader': 'News, events, and a product spotlight for campus facilities teams.',
        'intro': 'This update covers practical topics for higher education facilities teams, plus events and a product highlight for the month ahead.',
        'stories': [
            {
                'heading': 'Campus teams plan for the year ahead',
                'summary': 'Facilities leaders review maintenance work, space use, and capital plans for the new year.',
                'reason': 'Timely for campus teams.',
                'cta': 'Read the full article',
                'url': 'https://www.goassetworks.com/blog/post-one',
                'source': 'Blog',
                'source_title': 'Post one',
            },
            {
                'heading': 'A practical guide to service requests',
                'summary': 'Campus teams can speed up request to resolution with clear steps and shared data.',
                'reason': 'Useful guide.',
                'cta': 'Read the full article',
                'url': 'https://www.goassetworks.com/blog/post-two',
                'source': 'Blog',
                'source_title': 'Post two',
            },
        ],
        'events': [],
        'spotlight': {
            'heading': 'See campus data in one place',
            'summary': 'The product helps facilities teams find trends and benchmark operations across the campus.',
            'reason': 'Core product.',
            'cta': 'Explore the product',
            'product': 'AiM IQ',
            'url': 'https://www.goassetworks.com/aim-iq',
        },
        'contact': None,
    }


class RunSourceTests(unittest.TestCase):
    def test_event_name_sets_source(self):
        with mock.patch.dict(os.environ, {'GITHUB_EVENT_NAME': 'schedule'}, clear=False):
            os.environ.pop('RUN_SOURCE', None)
            self.assertEqual(publish.run_source(), 'scheduled')
        with mock.patch.dict(os.environ, {'GITHUB_EVENT_NAME': 'workflow_dispatch'}, clear=False):
            os.environ.pop('RUN_SOURCE', None)
            self.assertEqual(publish.run_source(), 'manual')

    def test_run_source_env_wins(self):
        with mock.patch.dict(os.environ, {'RUN_SOURCE': 'manual', 'GITHUB_EVENT_NAME': 'schedule'}):
            self.assertEqual(publish.run_source(), 'manual')

    def test_unknown_or_local_defaults_to_empty(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(publish.run_source(), '')


class LinkCheckTests(unittest.TestCase):
    def test_ok_and_broken_links(self):
        def fetcher(url):
            if 'broken' in url:
                return 404, ''
            return 200, ''

        results = publish.check_links([
            'https://www.goassetworks.com/blog/a',
            'https://www.goassetworks.com/blog/broken',
            'https://www.goassetworks.com/blog/a',
        ], fetcher=fetcher)
        self.assertEqual(len(results), 2)
        self.assertTrue(results[0]['ok'])
        self.assertFalse(results[1]['ok'])
        self.assertEqual(results[1]['status'], 404)

    def test_network_error_is_not_ok(self):
        def fetcher(url):
            raise OSError('network down')

        results = publish.check_links(['https://www.goassetworks.com/blog/a'], fetcher=fetcher)
        self.assertFalse(results[0]['ok'])
        self.assertIsNone(results[0]['status'])
        self.assertIn('network down', results[0]['error'])


class ClaimCheckTests(unittest.TestCase):
    def test_flags_invented_percentage(self):
        draft = {'subject': 'Campus update', 'intro': 'Teams cut costs by 42% this year.', 'stories': [], 'spotlight': None}
        warnings = publish.check_claims(draft, [{'url': 'https://www.goassetworks.com/blog/a', 'excerpt': 'Teams cut costs with better data.'}])
        self.assertIn({'field': 'intro', 'claim': '42'}, warnings)

    def test_passes_claim_found_in_excerpt(self):
        draft = {'subject': 'Campus update', 'intro': 'Teams cut costs by 42% this year.', 'stories': [], 'spotlight': None}
        warnings = publish.check_claims(draft, [{'url': 'https://www.goassetworks.com/blog/a', 'excerpt': 'Teams cut costs by 42% with better data.'}])
        self.assertEqual(warnings, [])

    def test_ignores_years_and_small_numbers(self):
        draft = {'subject': '5 trends to watch in 2026', 'intro': '3 ideas for campus teams.', 'stories': [], 'spotlight': None}
        warnings = publish.check_claims(draft, [{'url': 'https://www.goassetworks.com/blog/a', 'excerpt': 'Campus teams plan ahead.'}])
        self.assertEqual(warnings, [])

    def test_flags_story_claim_against_its_own_excerpt(self):
        draft = {
            'subject': 'Campus update',
            'intro': 'A short intro.',
            'stories': [{'heading': 'Big savings', 'summary': 'The team saved $1,200,000 in one year.', 'url': 'https://www.goassetworks.com/blog/a'}],
            'spotlight': None,
        }
        candidates = [{'url': 'https://www.goassetworks.com/blog/a', 'excerpt': 'The team saved money with a new process.'}]
        warnings = publish.check_claims(draft, candidates)
        self.assertIn({'field': 'story 1 summary', 'claim': '1200000'}, warnings)


class EmailCheckTests(unittest.TestCase):
    def test_clean_draft_passes_errors(self):
        result = send.check_email(sample_draft())
        self.assertTrue(result['ok'])
        failed = [c for c in result['checks'] if not c['ok'] and c['level'] == 'error']
        self.assertEqual(failed, [])

    def test_missing_lang_fails(self):
        fake = ('x' * 40, 'y' * 50, '<html><body><h1>Hi</h1><p><a href="https://www.goassetworks.com/">Read</a></p></body></html>', 'Plain text https://www.goassetworks.com/')
        with mock.patch.object(send, 'render_email', return_value=fake):
            result = send.check_email(sample_draft())
        lang = next(c for c in result['checks'] if c['id'] == 'lang')
        self.assertFalse(lang['ok'])
        self.assertFalse(result['ok'])

    def test_unapproved_story_url_raises(self):
        draft = sample_draft()
        draft['stories'][0]['url'] = 'https://example.com/blog/not-official'
        with self.assertRaises(ValueError):
            send.check_email(draft)


class TrackingTests(unittest.TestCase):
    def test_tracked_url_wraps_http_links(self):
        url = send.tracked_url('agent-1', 'https://www.goassetworks.com/blog/post-one')
        self.assertTrue(url.startswith('https://assetworks-newsletter-demo.vercel.app/api/click?'))
        self.assertIn('d=agent-1', url)
        self.assertIn(urllib.parse.quote('https://www.goassetworks.com/blog/post-one', safe=''), url)
        self.assertEqual(send.tracked_url('', 'https://www.goassetworks.com/blog/a'), 'https://www.goassetworks.com/blog/a')
        with mock.patch.dict(os.environ, {'TRACK_BASE_URL': 'http://127.0.0.1:8780/'}):
            local = send.tracked_url('agent-1', 'https://www.goassetworks.com/blog/a')
        self.assertTrue(local.startswith('http://127.0.0.1:8780/api/click?'))

    def test_render_tracks_links_for_draft_with_id(self):
        draft = sample_draft()
        draft['id'] = 'agent-1'
        clean = send.normalize_draft(draft)
        subject, preheader, html_doc, text_doc = send.render_email(clean)
        self.assertIn('/api/click?d=agent-1', html_doc)
        self.assertIn('/api/click?d=agent-1', text_doc)
        self.assertNotIn('href="https://www.goassetworks.com/blog/post-one"', html_doc)

    def test_render_does_not_wrap_without_draft_id(self):
        clean = send.normalize_draft(sample_draft())
        subject, preheader, html_doc, text_doc = send.render_email(clean)
        self.assertNotIn('/api/click', html_doc)
        self.assertIn('href="https://www.goassetworks.com/blog/post-one"', html_doc)

    def test_render_has_unsubscribe_and_open_pixel(self):
        draft = sample_draft()
        draft['id'] = 'agent-1'
        clean = send.normalize_draft(draft)
        subject, preheader, html_doc, text_doc = send.render_email(clean, recipient_email='reader@example.com')
        self.assertIn('/api/unsubscribe?t=', html_doc)
        self.assertIn('/api/unsubscribe?t=', text_doc)
        self.assertIn('/api/open?d=agent-1', html_doc)
        with mock.patch.dict(os.environ, {'TRACK_OPENS': '0'}):
            subject, preheader, html_off, text_off = send.render_email(clean, recipient_email='reader@example.com')
        self.assertNotIn('/api/open?d=', html_off)

    def test_send_uses_one_subject_and_suppression(self):
        draft = sample_draft()
        draft['id'] = 'agent-1'
        captured = []

        def transport(url, headers, data):
            captured.append(json.loads(data.decode('utf8')))
            return 200, '{"messageId":"m1"}'

        blocked = {send.email_hash('blocked@example.com')}
        result = send.send_email(draft, 'a@example.com, blocked@example.com, b@example.com',
                                 transport=transport, api_key='k', sender='news@example.com',
                                 sender_name='AssetWorks', suppressed=blocked)
        self.assertEqual(result['count'], 2)
        self.assertEqual(result['skipped'], ['blocked@example.com'])
        self.assertEqual([c['to'][0]['email'] for c in captured], ['a@example.com', 'b@example.com'])
        for mail in captured:
            self.assertEqual(mail['subject'], sample_draft()['subject'])
            self.assertNotIn('v=', mail['htmlContent'])
            self.assertNotIn('&amp;p=', mail['htmlContent'])
        self.assertNotIn('ab_subject', send.normalize_draft(draft))
        self.assertNotIn('consent_tracking', send.normalize_draft(draft))
        with self.assertRaises(RuntimeError):
            send.send_email(draft, 'blocked@example.com', transport=transport, api_key='k',
                            sender='news@example.com', sender_name='AssetWorks', suppressed=blocked)

    def test_send_stops_when_suppression_list_cannot_load(self):
        draft = sample_draft()
        cases = (
            ('missing file', None),
            ('invalid JSON', '{bad json'),
            ('invalid format', '{"hashes": "not-a-list"}'),
        )
        for label, content in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                (root / 'state').mkdir()
                if content is not None:
                    (root / 'state' / 'suppressions.json').write_text(content, encoding='utf8')
                transport = mock.Mock(return_value=(200, '{"messageId":"m1"}'))
                with mock.patch.object(send, 'ROOT', root):
                    with self.assertRaisesRegex(RuntimeError, 'suppression list'):
                        send.send_email(draft, 'reader@example.com', transport=transport,
                                        api_key='k', sender='news@example.com', sender_name='AssetWorks')
                transport.assert_not_called()

    def test_check_email_has_legal_and_spam_checks(self):
        result = send.check_email(sample_draft())
        ids = [c['id'] for c in result['checks']]
        self.assertIn('legal_footer', ids)
        self.assertIn('spam_words', ids)
        self.assertTrue(result['ok'])


class PublishFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.data = root / 'data'
        self.state = root / 'state'
        self.out = root / 'output'
        self.data.mkdir()
        self.state.mkdir()
        self.out.mkdir()
        self.patches = [
            mock.patch.object(publish, 'DATA', self.data),
            mock.patch.object(publish, 'STATE', self.state),
            mock.patch.object(publish, 'OUT', self.out),
        ]
        for active_patch in self.patches:
            active_patch.start()

    def tearDown(self):
        for active_patch in self.patches:
            active_patch.stop()
        self.tmp.cleanup()

    def write_report(self):
        report = {
            'mode': 'TEST',
            'draft': sample_draft(),
            'candidates': [],
            'source_health': [{'source': 'Blog', 'key': 'blog', 'status': 'live', 'count': 2, 'error': ''}],
            'tool_trace': [],
            'provider_trace': [],
        }
        publish.write_json(self.out / 'editorial_report.json', report)
        publish.write_json(self.data / 'drafts.json', {'drafts': []})
        publish.write_json(self.data / 'status.json', {'history': [], 'alerts': [{'at': 'old', 'kind': 'agent_failed', 'message': 'old failure'}]})

    def test_broken_link_fails_closed(self):
        self.write_report()

        def fake_links(urls, fetcher=None):
            return [{'url': u, 'ok': 'post-two' not in u, 'status': 404 if 'post-two' in u else 200, 'error': ''} for u in urls]

        with mock.patch.object(publish, 'check_links', side_effect=fake_links):
            with self.assertRaises(SystemExit):
                publish.main()
        drafts = json.loads((self.data / 'drafts.json').read_text(encoding='utf8'))['drafts']
        status = json.loads((self.data / 'status.json').read_text(encoding='utf8'))
        self.assertEqual(drafts, [])
        self.assertEqual(status['status'], 'failed')
        self.assertEqual(status['alerts'][0]['kind'], 'link_check_failed')

    def test_publish_attaches_checks_and_source_health(self):
        self.write_report()
        with mock.patch.object(publish, 'check_links', side_effect=ok_links):
            publish.main()
        drafts = json.loads((self.data / 'drafts.json').read_text(encoding='utf8'))['drafts']
        status = json.loads((self.data / 'status.json').read_text(encoding='utf8'))
        self.assertEqual(len(drafts), 1)
        entry = drafts[0]
        self.assertTrue(entry['checks']['link_check_ok'])
        self.assertEqual(len(entry['checks']['links']), 3)
        self.assertIn('email_checks', entry)
        self.assertTrue(entry['email_checks']['ok'])
        self.assertEqual(status['status'], 'success')
        self.assertEqual(status['source_health'][0]['key'], 'blog')
        self.assertTrue(status['last_checks']['link_check_ok'])
        self.assertEqual(status['last_error'], '')
        self.assertEqual(status['alerts'], [])

    def _run_ok(self, env):
        with mock.patch.dict(os.environ, env):
            with mock.patch.object(publish, 'check_links', side_effect=ok_links):
                publish.main()
        drafts = json.loads((self.data / 'drafts.json').read_text(encoding='utf8'))['drafts']
        status = json.loads((self.data / 'status.json').read_text(encoding='utf8'))
        return drafts, status

    def _today_iso(self, hours_ago=0):
        return (publish.datetime.datetime.now(publish.datetime.timezone.utc)
                - publish.datetime.timedelta(hours=hours_ago)).isoformat(timespec='seconds')

    def _existing(self, source, created_at):
        publish.write_json(self.data / 'drafts.json', {'drafts': [
            {'id': 'existing-1', 'subject': 'Existing', 'run_source': source, 'created_at': created_at},
        ]})

    def test_scheduled_run_skips_when_todays_automatic_draft_exists(self):
        self.write_report()
        self._existing('scheduled', self._today_iso())
        drafts, status = self._run_ok({'RUN_SOURCE': 'scheduled'})
        self.assertEqual(len(drafts), 1)
        self.assertEqual(status['status'], 'skipped')
        self.assertEqual(status['run_source'], 'scheduled')
        self.assertEqual(status['history'][0]['run_source'], 'scheduled')
        self.assertEqual(status['history'][0]['status'], 'skipped')
        self.assertEqual(len(status['alerts']), 1)
        self.assertEqual(status['alerts'][0]['kind'], 'agent_failed')

    def test_scheduled_run_publishes_when_only_manual_draft_exists(self):
        self.write_report()
        self._existing('manual', self._today_iso())
        drafts, status = self._run_ok({'RUN_SOURCE': 'scheduled'})
        self.assertEqual(len(drafts), 2)
        self.assertEqual(status['status'], 'success')

    def test_scheduled_run_publishes_when_automatic_draft_is_from_yesterday(self):
        self.write_report()
        self._existing('scheduled', self._today_iso(hours_ago=30))
        drafts, status = self._run_ok({'RUN_SOURCE': 'scheduled'})
        self.assertEqual(len(drafts), 2)
        self.assertEqual(status['status'], 'success')

    def test_manual_run_publishes_even_with_todays_automatic_draft(self):
        self.write_report()
        self._existing('scheduled', self._today_iso())
        drafts, status = self._run_ok({'RUN_SOURCE': 'manual'})
        self.assertEqual(len(drafts), 2)
        self.assertEqual(status['status'], 'success')
        self.assertEqual(status['run_source'], 'manual')
        self.assertEqual(status['history'][0]['run_source'], 'manual')

    def test_record_failure_adds_alert_with_run_url(self):
        publish.write_json(self.data / 'status.json', {'history': []})
        env = {'GITHUB_SERVER_URL': 'https://github.com', 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_RUN_ID': '9',
               'GITHUB_EVENT_NAME': 'workflow_dispatch'}
        with mock.patch.dict(os.environ, env):
            publish.record_failure('model route down')
        status = json.loads((self.data / 'status.json').read_text(encoding='utf8'))
        self.assertEqual(status['status'], 'failed')
        self.assertEqual(status['run_source'], 'manual')
        self.assertEqual(status['last_error'], 'model route down')
        self.assertEqual(status['alerts'][0]['kind'], 'agent_failed')
        self.assertEqual(status['alerts'][0]['run_url'], 'https://github.com/o/r/actions/runs/9')
        self.assertEqual(status['history'][0]['status'], 'failed')


if __name__ == '__main__':
    unittest.main(verbosity=2)

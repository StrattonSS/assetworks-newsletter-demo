"""Tests for agent.py date filter, freshness, feedback, mix, and duplicate guards."""
import datetime
import json
import os
import sys
import unittest
from unittest import mock

import agent


# Shared test data

def story_item(sid, heading, summary):
    return {'id': str(sid), 'heading': heading, 'summary': summary, 'reason': 'Useful for campus teams.', 'cta': 'Read the full article'}


def draft_reply(ids, spot='1'):
    return {
        'subject': 'Campus facilities update',
        'preheader': 'News and events for higher education facilities teams',
        'intro': 'This issue covers practical facilities topics for campus leaders.',
        'stories': [story_item(i, 'Story heading ' + str(i), 'This summary has enough words to pass the minimum word count for a story summary in the draft.') for i in ids],
        'events': ['1'],
        'spotlight': {'id': str(spot), 'heading': 'Spotlight heading', 'summary': 'This product summary has enough words to pass the minimum word count for a spotlight.', 'reason': 'Useful highlight.', 'cta': 'Explore the product'},
    }


def base_fixtures():
    items = [
        {'id': '1', 'title': 'New campus maintenance guide', 'url': 'https://www.goassetworks.com/blog/maintenance-guide', 'source': 'Blog', 'excerpt': 'Facts.'},
        {'id': '2', 'title': 'ReADY Request service request case study', 'url': 'https://www.goassetworks.com/hubfs/ready-case-study.pdf', 'source': 'Case study', 'excerpt': 'Facts.'},
        {'id': '3', 'title': 'Campus energy management trends 2027', 'url': 'https://www.goassetworks.com/blog/energy-trends', 'source': 'Blog', 'excerpt': 'Facts.'},
    ]
    events_list = [{'id': '1', 'title': 'AssetWorld 2027', 'date': 'April 6 - 9, 2027', 'location': 'Kansas City, MO', 'description': 'Conference.', 'url': 'https://fac.goassetworks.com/assetworld-registration'}]
    products_list = [{'id': '1', 'name': 'AiM IQ', 'description': 'Business intelligence for facilities. AiM IQ turns maintenance and space data into clear dashboards for campus leaders.', 'url': 'https://www.goassetworks.com/aim-iq'}]
    return items, events_list, products_list


class DateTests(unittest.TestCase):
    def test_parse_event_dates_formats(self):
        self.assertEqual(agent.parse_event_dates('Sept. 20 - Sept. 23, 2026'), ('2026-09-20', '2026-09-23'))
        self.assertEqual(agent.parse_event_dates('April 6 - 9, 2027'), ('2027-04-06', '2027-04-09'))
        self.assertEqual(agent.parse_event_dates('October 12-14, 2026'), ('2026-10-12', '2026-10-14'))
        self.assertEqual(agent.parse_event_dates('June 2, 2026'), ('2026-06-02', '2026-06-02'))
        self.assertEqual(agent.parse_event_dates('TBD'), (None, None))

    def test_keep_upcoming_drops_past_events(self):
        today = datetime.date(2026, 12, 24)
        events = [
            {'title': 'Past', 'date': 'Sept. 20 - Sept. 23, 2026'},
            {'title': 'Future', 'date': 'April 6 - 9, 2027'},
            {'title': 'Undated', 'date': 'Dates coming soon'},
        ]
        kept = agent._keep_upcoming(events, today)
        self.assertEqual([e['title'] for e in kept], ['Future', 'Undated'])

    def test_freshness(self):
        today = datetime.date(2026, 12, 24)
        self.assertEqual(agent.freshness('2026-12-10', today), {'days_old': 14, 'fresh': True})
        self.assertEqual(agent.freshness('2026-09-01', today), {'days_old': 114, 'fresh': False})
        self.assertEqual(agent.freshness(None, today), {'days_old': None, 'fresh': False})


class DraftGuardTests(unittest.TestCase):
    def test_story_mix_rejects_single_source_then_retries(self):
        items, events_list, products_list = base_fixtures()
        calls = []

        def fake_generator(items_, events_, products_, seen, recent, existing, hint='', feedback=None, steering=''):
            calls.append(hint)
            if len(calls) == 1:
                return draft_reply(['1', '3']), []
            return draft_reply(['1', '2']), []

        draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], [], generator=fake_generator)
        self.assertEqual(len(calls), 2)
        self.assertIn('same source', calls[1])
        self.assertEqual([s['url'] for s in draft['stories']], [items[0]['url'], items[1]['url']])

    def test_near_duplicate_rejected_then_retries(self):
        items, events_list, products_list = base_fixtures()
        existing = [{'subject': 'Old', 'stories': [{'title': 'Campus energy management trends 2027', 'heading': 'A look at campus energy', 'url': 'https://www.goassetworks.com/blog/old-energy'}], 'spotlight': ''}]
        calls = []

        def fake_generator(items_, events_, products_, seen, recent, existing_, hint='', feedback=None, steering=''):
            calls.append(hint)
            if len(calls) == 1:
                return draft_reply(['3', '2']), []
            return draft_reply(['1', '2']), []

        draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], existing, generator=fake_generator)
        self.assertEqual(len(calls), 2)
        self.assertIn('too close', calls[1])
        self.assertEqual(len(draft['stories']), 2)

    def test_empty_stories_rejected_then_retried(self):
        items, events_list, products_list = base_fixtures()
        calls = []

        def fake_generator(items_, events_, products_, seen, recent, existing, hint='', feedback=None, steering=''):
            calls.append(hint)
            if len(calls) == 1:
                data = draft_reply(['1', '2'])
                data['stories'] = []
                return data, []
            return draft_reply(['1', '2']), []

        draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], [], generator=fake_generator)
        self.assertEqual(len(calls), 2)
        self.assertIn('Missing stories', calls[1])
        self.assertEqual(len(draft['stories']), 2)

    def test_validate_draft_ignores_model_urls(self):
        items, events_list, products_list = base_fixtures()
        data = draft_reply(['1', '2'])
        data['stories'][0]['url'] = 'https://evil.example/phish'
        data['spotlight']['url'] = 'https://evil.example/product'
        draft = agent.validate_draft(data, items, events_list, products_list, set())
        self.assertEqual(draft['stories'][0]['url'], items[0]['url'])
        self.assertNotIn('evil.example', str(draft))
        self.assertEqual(draft['spotlight']['url'], products_list[0]['url'])


class AgentLoopTests(unittest.TestCase):
    def test_iteration_limit_is_retryable_value_error(self):
        items, events_list, products_list = base_fixtures()
        tool_call = {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'c1', 'type': 'function', 'function': {'name': 'get_candidates', 'arguments': '{}'}}]}
        seen_tools = []

        def fake_model(messages, tools):
            seen_tools.append(tools)
            return dict(tool_call, tool_calls=[dict(tool_call['tool_calls'][0])])

        with mock.patch.dict(os.environ, {'MAX_AGENT_TURNS': '4'}):
            with mock.patch.object(agent, 'model', side_effect=fake_model):
                with self.assertRaises(ValueError) as caught:
                    agent.agent(items, events_list, products_list, set(), [], [])
        self.assertIn('iteration limit', str(caught.exception).lower())
        self.assertTrue(any(tools == [] for tools in seen_tools))

    def test_generate_draft_retries_iteration_limit(self):
        items, events_list, products_list = base_fixtures()
        calls = []

        def fake_generator(*args, **kwargs):
            calls.append(args[6] if len(args) > 6 else kwargs.get('hint', ''))
            if len(calls) == 1:
                raise ValueError('Agent iteration limit')
            return draft_reply(['1', '2']), []

        draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], [], generator=fake_generator)
        self.assertEqual(len(calls), 2)
        self.assertIn('iteration limit', calls[1].lower())
        self.assertEqual(len(draft['stories']), 2)


class TwoTurnTests(unittest.TestCase):
    def test_candidate_list_has_excerpts_and_draft_needs_only_two_calls(self):
        items, events_list, products_list = base_fixtures()
        first = {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'c1', 'type': 'function', 'function': {'name': 'get_candidates', 'arguments': '{}'}},
            {'id': 'c2', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'}},
            {'id': 'c3', 'type': 'function', 'function': {'name': 'get_products', 'arguments': '{}'}},
        ]}
        final = {'role': 'assistant', 'content': json.dumps(draft_reply(['1', '2']))}
        model_calls = []
        captured = {}

        def fake_model(messages, tools):
            model_calls.append(bool(tools))
            if len(model_calls) == 1:
                return first
            captured['final_request'] = json.dumps(messages)
            return final

        with mock.patch.object(agent, 'model', side_effect=fake_model):
            out, trace = agent.agent(items, events_list, products_list, set(), [], [])
        # Call 1 has tools; call 2 has no tools and carries the tool results as text.
        self.assertEqual(model_calls, [True, False])
        self.assertEqual(out['subject'], 'Campus facilities update')
        self.assertEqual([t['tool'] for t in trace], ['get_candidates', 'get_events', 'get_products'])
        self.assertIn('Facts.', captured['final_request'])
        self.assertIn('description', captured['final_request'])

    def test_candidate_list_prefers_unseen_fresh_items_and_is_capped(self):
        items = []
        for n in range(20):
            items.append({'id': str(n + 1), 'title': 'Campus story %d' % n,
                          'url': 'https://www.goassetworks.com/blog/post-%d' % n,
                          'source': 'Blog', 'excerpt': 'Excerpt %d' % n,
                          'published': '2026-12-%02d' % ((n % 28) + 1), 'fresh': n % 2 == 0})
        seen = {'https://www.goassetworks.com/blog/post-%d' % n for n in range(10)}
        rows = agent._tool_candidates(items, seen)
        self.assertEqual(len(rows), agent.TOOL_CANDIDATE_LIMIT)
        self.assertTrue(all(not r['seen'] for r in rows[:10]))
        self.assertTrue(all('excerpt' in r for r in rows))


class RepairTests(unittest.TestCase):
    def test_validation_retry_repairs_in_one_call_without_rerunning_tools(self):
        items, events_list, products_list = base_fixtures()
        tool_call = {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'c1', 'type': 'function', 'function': {'name': 'get_candidates', 'arguments': '{}'}}]}
        first_reply = {'role': 'assistant', 'content': json.dumps(draft_reply(['1', '3']))}
        fixed_reply = {'role': 'assistant', 'content': json.dumps(draft_reply(['1', '2']))}
        tool_flags = []
        replies = [first_reply, fixed_reply]
        captured = []

        def fake_model(messages, tools):
            tool_flags.append(bool(tools))
            captured.append(messages)
            if tools:
                return tool_call
            return replies.pop(0)

        with mock.patch.object(agent, 'model', side_effect=fake_model):
            draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], [])
        self.assertEqual(tool_flags, [True, False, False])
        self.assertEqual([s['url'] for s in draft['stories']], [items[0]['url'], items[1]['url']])
        # Repair shows the tool results first, then the rejected reply, then the fix hint.
        repair_msgs = captured[2]
        contents = [str(m.get('content') or '') for m in repair_msgs]
        first_idx = next(i for i, m in enumerate(repair_msgs)
                         if m['role'] == 'assistant' and 'Campus facilities update' in contents[i])
        hint_idx = next(i for i, m in enumerate(repair_msgs)
                        if m['role'] == 'user' and 'Your last reply was rejected' in contents[i])
        results_idx = next(i for i, m in enumerate(repair_msgs) if 'Tool results from this run' in contents[i])
        self.assertLess(results_idx, first_idx)
        self.assertLess(first_idx, hint_idx)

    def test_missing_spotlight_is_filled_from_saved_product_data(self):
        items, events_list, products_list = base_fixtures()
        data = draft_reply(['1', '2'])
        del data['spotlight']
        draft = agent.validate_draft(data, items, events_list, products_list, set())
        self.assertEqual(draft['spotlight']['product'], 'AiM IQ')
        self.assertEqual(draft['spotlight']['heading'], 'AiM IQ')
        self.assertTrue(draft['spotlight']['summary'].startswith('Business intelligence for facilities.'))
        self.assertEqual(draft['spotlight']['url'], products_list[0]['url'])
        # A spotlight sent as a product name string is also rebuilt from saved data.
        data = draft_reply(['1', '2'], spot=1)
        data['spotlight'] = 'AiM IQ'
        draft = agent.validate_draft(data, items, events_list, products_list, set())
        self.assertEqual(draft['spotlight']['product'], 'AiM IQ')

    def test_unknown_story_id_repair_shows_rejected_reply_and_hint(self):
        items, events_list, products_list = base_fixtures()
        tool_call = {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'c1', 'type': 'function', 'function': {'name': 'get_candidates', 'arguments': '{}'}}]}
        bad = draft_reply(['1', '2'])
        bad['stories'][0]['id'] = '9'
        first_reply = {'role': 'assistant', 'content': json.dumps(bad)}
        fixed_reply = {'role': 'assistant', 'content': json.dumps(draft_reply(['1', '2']))}
        replies = [first_reply, fixed_reply]
        hints = []

        def fake_model(messages, tools):
            if tools:
                return tool_call
            text = str(messages[-1].get('content') or '')
            if 'rejected' in text:
                hints.append(text)
                self.assertTrue(any(m['role'] == 'assistant' and '"id": "9"' in str(m.get('content')) for m in messages[:-1]))
            return replies.pop(0)

        with mock.patch.object(agent, 'model', side_effect=fake_model):
            draft, _ = agent.generate_draft(items, events_list, products_list, set(), [], [])
        self.assertEqual(len(hints), 1)
        self.assertIn('Unknown story ID', hints[0])
        self.assertEqual(len(draft['stories']), 2)

    def test_fallback_spotlight_skips_recently_featured_products(self):
        items, events_list, products_list = base_fixtures()
        more = products_list + [
            {'id': '2', 'name': 'ReADY Request', 'description': 'Service request software for campus facilities teams and their customers.',
             'url': 'https://www.goassetworks.com/ready-request'},
        ]
        recent = {products_list[0]['url']}
        data = draft_reply(['1', '2'])
        del data['spotlight']
        draft = agent.validate_draft(data, items, events_list, more, set(), recent)
        self.assertEqual(draft['spotlight']['product'], 'ReADY Request')
        self.assertNotIn(draft['spotlight']['url'], recent)

    def test_draft_count_reads_cli_and_env(self):
        with mock.patch.object(sys, 'argv', ['agent.py', '--count', '3']):
            self.assertEqual(agent._draft_count(), 3)
        with mock.patch.object(sys, 'argv', ['agent.py']):
            with mock.patch.dict(os.environ, {'DRAFT_COUNT': '2'}):
                self.assertEqual(agent._draft_count(), 2)
            with mock.patch.dict(os.environ, {'DRAFT_COUNT': '9'}):
                self.assertEqual(agent._draft_count(), 3)
            with mock.patch.dict(os.environ, {'DRAFT_COUNT': 'bad'}):
                self.assertEqual(agent._draft_count(), 1)


class SourceHealthTests(unittest.TestCase):
    def test_source_health_order_and_status(self):
        agent.SOURCE_HEALTH.clear()
        agent._health('videos', 'cache', 5, 'timeout')
        agent._health('blog', 'live', 18)
        health = agent.source_health()
        self.assertEqual([h['key'] for h in health], ['blog', 'videos'])
        self.assertEqual(health[0]['source'], 'Blog')
        self.assertEqual(health[1]['status'], 'cache')
        self.assertEqual(health[1]['count'], 5)

    def test_feedback_context_reads_desk(self):
        context = agent.feedback_context()
        self.assertIn('reviewer', context)
        self.assertIn('engagement', context)
        self.assertIn('click_insights', context)

    def test_health_note_is_kept(self):
        agent.SOURCE_HEALTH.clear()
        agent._health('events', 'live', 0, '', 'No upcoming events found')
        health = agent.source_health()
        self.assertEqual(health[0]['status'], 'live')
        self.assertEqual(health[0]['note'], 'No upcoming events found')
        self.assertEqual(health[0]['error'], '')


class ClickInsightTests(unittest.TestCase):
    def test_minimum_sample_and_recent_weight(self):
        now = datetime.datetime(2026, 12, 25, tzinfo=datetime.timezone.utc)
        drafts = [
            {'id': 'old', 'created_at': '2026-06-01T00:00:00Z', 'subject': 'Old', 'stories': [
                {'url': 'https://www.goassetworks.com/blog/old', 'source': 'Blog'}]},
            {'id': 'new', 'created_at': '2026-12-20T00:00:00Z', 'subject': 'New', 'stories': [
                {'url': 'https://www.goassetworks.com/blog/new', 'source': 'Case study'}]},
        ]
        clicks = {'drafts': {
            'old': {'clicks': 10, 'opens': 20, 'links': {'https://www.goassetworks.com/blog/old': {'clicks': 10, 'label': 'Old post', 'kind': 'story'}}},
            'new': {'clicks': 2, 'opens': 3, 'people': {'abc12345': {'clicks': 2}}, 'links': {
                'https://www.goassetworks.com/blog/new': {'clicks': 2, 'label': 'New study', 'kind': 'story'},
                'https://www.goassetworks.com/contact-us': {'clicks': 1, 'label': 'Contact us', 'kind': 'contact'}}},
        }}
        out = agent.click_insights(clicks, drafts, min_clicks=2, now=now)
        self.assertEqual(out['min_clicks'], 2)
        self.assertEqual(out['opens'], 23)
        self.assertEqual(out['unique_people'], 1)
        self.assertEqual(out['ignored_single_clicks'], 1)
        labels = [row['label'] for row in out['top_links']]
        self.assertEqual(labels, ['New study', 'Old post'])
        self.assertGreater(out['top_links'][0]['score'], out['top_links'][1]['score'])
        self.assertEqual(out['top_sources'][0]['source'], 'Case study')

    def test_empty_clicks_are_safe(self):
        out = agent.click_insights({}, [])
        self.assertEqual(out['top_links'], [])
        self.assertEqual(out['top_sources'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)

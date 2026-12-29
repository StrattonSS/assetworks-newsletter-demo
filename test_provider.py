import io
import json
import os
import pathlib
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

from provider import (
    CLOUDFLARE_MODEL,
    FALLBACK_MODEL,
    GEMINI_MODEL,
    OPENROUTER_MODELS,
    PRIMARY_MODEL,
    Gateway,
    ProviderError,
    is_daily_limit,
    is_tpm_limit,
    rate_limit_wait,
)


# Shared transport helpers

def ok_transport(model=None, calls=None):
    def transport(url, key, body):
        if calls is not None:
            calls.append((url, key, body['model'], body))
        return {'model': model or body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}
    return transport


def rate_limited(url, body='', headers=None, code=429):
    return urllib.error.HTTPError(url, code, 'rate limit', headers or {}, io.BytesIO(body.encode('utf-8')))


class HealthTests(unittest.TestCase):
    def test_failed_provider_goes_to_the_back_on_the_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'provider_health.json'
            calls = []

            def transport(url, key, body):
                calls.append(url)
                if 'groq.com' in url:
                    raise urllib.error.URLError('down')
                return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

            env = {'GROQ_API_KEY': 'g', 'GEMINI_API_KEY': 'gem', 'MODEL_HEALTH_FILE': str(path)}
            with patch.dict(os.environ, env, clear=True):
                first = Gateway(transport)
                first.chat([{'role': 'user', 'content': 'hi'}], [])
            health = json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(health['last_active'], 'gemini')
            self.assertTrue(health['providers']['groq']['cooldown_until'])
            self.assertEqual(health['providers']['gemini']['status'], 'ok')
            self.assertEqual(health['providers']['gemini']['cooldown_until'], '')

            calls.clear()
            with patch.dict(os.environ, env, clear=True):
                second = Gateway(transport)
                second.chat([{'role': 'user', 'content': 'hi'}], [])
            self.assertEqual(len(calls), 1)
            self.assertIn('generativelanguage', calls[0])

    def test_daily_limit_sets_a_long_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'provider_health.json'

            def transport(url, key, body):
                if 'openrouter' in url:
                    raise rate_limited(url, '{"error":{"message":"free-models-per-day limit"}}')
                raise urllib.error.URLError('down')

            env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'MODEL_HEALTH_FILE': str(path)}
            with patch.dict(os.environ, env, clear=True):
                gateway = Gateway(transport)
                with self.assertRaises(ProviderError):
                    gateway.chat([{'role': 'user', 'content': 'hi'}], [])
            health = json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(health['providers']['openrouter']['status'], 'daily')
            self.assertTrue(health['providers']['openrouter']['cooldown_until'])

    def test_no_health_file_writes_nothing(self):
        with patch.dict(os.environ, {'GROQ_API_KEY': 'g'}, clear=True):
            gateway = Gateway(ok_transport())
            gateway.chat([{'role': 'user', 'content': 'hi'}], [])
        self.assertIsNone(gateway.health_path)


class GatewayTests(unittest.TestCase):
    def test_primary_success(self):
        with patch.dict(os.environ, {'GROQ_API_KEY': 'fake', 'OPENROUTER_API_KEY': 'fake'}, clear=True):
            gateway = Gateway(ok_transport())
            self.assertEqual(gateway.chat([], [])['content'], 'ok')
            self.assertEqual(gateway.active, 'groq')
            self.assertEqual(len(gateway.events), 1)

    def test_failover_sticks_and_free_only(self):
        calls = []

        def transport(url, key, body):
            calls.append(body['model'])
            if 'groq.com' in url:
                raise urllib.error.HTTPError(url, 429, 'rate limit', {}, None)
            return {'model': 'free-provider-model', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        with patch.dict(os.environ, {'GROQ_API_KEY': 'fake', 'OPENROUTER_API_KEY': 'fake'}, clear=True):
            gateway = Gateway(transport)
            gateway.chat([], [])
            gateway.chat([], [])
        self.assertEqual(calls, [PRIMARY_MODEL, FALLBACK_MODEL, FALLBACK_MODEL])
        self.assertEqual(gateway.active, 'openrouter')
        self.assertEqual(gateway.events[-1]['model_returned'], 'free-provider-model')

    def test_falls_through_groq_to_gemini(self):
        calls = []

        def transport(url, key, body):
            calls.append((url, body['model']))
            if 'groq.com' in url:
                raise urllib.error.HTTPError(url, 429, 'rate limit', {}, None)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            msg = gateway.chat([{'role': 'user', 'content': 'hi'}], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(gateway.active, 'gemini')
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[-1][1], GEMINI_MODEL)
        self.assertIn('generativelanguage.googleapis.com/v1beta/openai/chat/completions', calls[-1][0])
        self.assertEqual([(e['provider'], e['status']) for e in gateway.events],
                         [('groq', 'failed'), ('gemini', 'success')])
        self.assertEqual(gateway.events[0]['http_status'], 429)
        self.assertIn('HTTP 429', gateway.events[0]['error'])

    def test_falls_through_to_cloudflare_when_gemini_missing(self):
        calls = []

        def transport(url, key, body):
            calls.append((url, body['model']))
            if 'cloudflare.com' not in url:
                raise urllib.error.HTTPError(url, 429, 'rate limit', {}, None)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'cf ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'CLOUDFLARE_ACCOUNT_ID': 'abc123',
               'CLOUDFLARE_API_TOKEN': 'token'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            msg = gateway.chat([{'role': 'user', 'content': 'hi'}], [])
        self.assertEqual(msg['content'], 'cf ok')
        self.assertEqual(gateway.active, 'cloudflare')
        self.assertEqual(calls[-1][0], 'https://api.cloudflare.com/client/v4/accounts/abc123/ai/v1/chat/completions')
        self.assertEqual(calls[-1][1], CLOUDFLARE_MODEL)

    def test_gemini_and_cloudflare_receive_tool_calls_with_text_content(self):
        seen = {}

        def transport(url, key, body):
            seen[url] = body
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        tools = [{'type': 'function', 'function': {'name': 'get_events', 'description': 'List events', 'parameters': {'type': 'object', 'properties': {}}}}]
        messages = [
            {'role': 'user', 'content': 'list'},
            {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'c1', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': '[]'},
        ]
        env = {'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            gateway.active = 'gemini'
            gateway.chat(messages, tools)
        body = seen['https://generativelanguage.googleapis.com/v1beta/openai/chat/completions']
        self.assertIn('tools', body)
        self.assertEqual(body['messages'][1]['content'], '')
        self.assertEqual(body['tool_choice'], 'auto')
        self.assertEqual(body['messages'][2]['tool_call_id'], 'c1')

    def test_gemini_replays_thought_signature_on_tool_calls(self):
        seen = {}
        calls = []
        signature = 'sig-abc-123'

        def transport(url, key, body):
            seen[body['model']] = body
            calls.append(body['model'])
            if body['model'] == GEMINI_MODEL:
                if calls.count(GEMINI_MODEL) == 1:
                    return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
                        {'id': 'c1', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'},
                         'extra_content': {'google': {'thought_signature': signature}}}]}}]}
                return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'final'}}]}
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GEMINI_API_KEY': 'gem', 'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            gateway.active = 'gemini'
            first = gateway.chat([{'role': 'user', 'content': 'list'}], [{'type': 'function', 'function': {'name': 'get_events'}}])
            messages = [
                {'role': 'user', 'content': 'list'},
                first,
                {'role': 'tool', 'tool_call_id': 'c1', 'content': '[]'},
            ]
            second = gateway.chat(messages, [{'type': 'function', 'function': {'name': 'get_events'}}])
        self.assertEqual(second['content'], 'final')
        self.assertEqual(gateway.active, 'gemini')
        tool_call = seen[GEMINI_MODEL]['messages'][1]['tool_calls'][0]
        self.assertEqual(tool_call['extra_content'], {'google': {'thought_signature': signature}})

    def test_gemini_unsigned_tool_call_gets_placeholder_signature(self):
        seen = {}

        def transport(url, key, body):
            seen[body['model']] = body
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        messages = [
            {'role': 'user', 'content': 'list'},
            {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'c1', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': '[]'},
        ]
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'gem'}, clear=True):
            gateway = Gateway(transport)
            gateway.active = 'gemini'
            gateway.chat(messages, [])
            gateway.chat(messages, [])
        tool_call = seen[GEMINI_MODEL]['messages'][1]['tool_calls'][0]
        self.assertEqual(tool_call['extra_content'], {'google': {'thought_signature': 'skip_thought_signature_validator'}})
        self.assertEqual(seen[GEMINI_MODEL]['messages'][1]['tool_calls'][0]['function']['name'], 'get_events')

    def test_other_providers_do_not_receive_gemini_extra_content(self):
        seen = {}

        def transport(url, key, body):
            seen[body['model']] = body
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        messages = [
            {'role': 'user', 'content': 'list'},
            {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'c1', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'},
                 'extra_content': {'google': {'thought_signature': 'sig'}}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': '[]'},
        ]
        with patch.dict(os.environ, {'GROQ_API_KEY': 'g'}, clear=True):
            gateway = Gateway(transport)
            gateway.chat(messages, [])
        tool_call = seen[PRIMARY_MODEL]['messages'][1]['tool_calls'][0]
        self.assertNotIn('extra_content', tool_call)

    def test_cloudflare_invalid_account_id_fails_over(self):
        def transport(url, key, body):
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'CLOUDFLARE_ACCOUNT_ID': '../../bad', 'CLOUDFLARE_API_TOKEN': 'token', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            gateway.active = 'cloudflare'
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual((gateway.events[0]['provider'], gateway.events[0]['status']), ('cloudflare', 'failed'))
        self.assertEqual(gateway.active, 'gemini')
        self.assertTrue(all(e['status'] == 'failed' for e in gateway.events[:-1]))

    def test_ring_tries_routes_before_the_active_one(self):
        order = []

        def transport(url, key, body):
            order.append(url)
            if 'cloudflare' in url:
                raise urllib.error.URLError('empty reply')
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'CLOUDFLARE_ACCOUNT_ID': 'acc1', 'CLOUDFLARE_API_TOKEN': 'tok'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            gateway.active = 'cloudflare'
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(gateway.active, 'groq')
        self.assertEqual(len(order), 2)

    def test_openrouter_models_are_free_and_skip_reasoning(self):
        self.assertNotIn('openrouter/free', OPENROUTER_MODELS)
        self.assertTrue(all(m.endswith(':free') for m in OPENROUTER_MODELS))
        self.assertFalse(any('reasoning' in m.lower() for m in OPENROUTER_MODELS))
        calls = []
        env = {'OPENROUTER_API_KEY': 'o',
               'OPENROUTER_MODELS': 'paid/model,openrouter/free,nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,recursive/flint-v1.1:free'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(ok_transport(calls=calls))
            gateway.chat([], [])
        self.assertEqual([c[2] for c in calls], ['recursive/flint-v1.1:free'])

    def test_openrouter_tries_next_model_on_truncated_reply(self):
        seen = []

        def transport(url, key, body):
            seen.append(body['model'])
            if body['model'] == 'model-one:free':
                return {'model': body['model'], 'choices': [{'finish_reason': 'length', 'message': {'role': 'assistant', 'content': ''}}]}
            return {'model': body['model'], 'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'OPENROUTER_API_KEY': 'o', 'OPENROUTER_MODELS': 'model-one:free,model-two:free'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(seen, ['model-one:free', 'model-two:free'])
        self.assertEqual(gateway.active, 'openrouter')

    def test_truncated_or_empty_reply_fails_over(self):
        calls = []

        def transport(url, key, body):
            calls.append((url, body))
            if 'groq.com' in url:
                return {'model': body['model'], 'choices': [{'finish_reason': 'length', 'message': {'role': 'assistant', 'content': 'partial'}}]}
            return {'model': body['model'], 'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'GEMINI_API_KEY': 'gem', 'MAX_OUTPUT_TOKENS': '2000'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(gateway.active, 'gemini')
        self.assertEqual(calls[0][1]['max_tokens'], 2000)
        self.assertIn('output token limit', gateway.events[0]['error'])

    def test_waits_and_retries_same_route_with_retry_after(self):
        calls = []
        sleeps = []

        def transport(url, key, body):
            calls.append(url)
            if len(calls) == 1:
                raise rate_limited(url, 'tokens per minute (TPM) limit', {'Retry-After': '5'})
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [5.0])
        self.assertEqual(gateway.active, 'groq')
        self.assertEqual([(e['provider'], e['status']) for e in gateway.events], [('groq', 'rate_limited'), ('groq', 'success')])
        self.assertEqual(gateway.events[0]['wait_seconds'], 5.0)

    def test_waits_from_reset_text(self):
        sleeps = []
        first = [True]

        def transport(url, key, body):
            if first[0]:
                first[0] = False
                raise rate_limited(url, 'Rate limit reached. Please try again in 19.064999999s.')
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            msg = Gateway(transport, sleep=sleeps.append).chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertAlmostEqual(sleeps[0], 19.064999999)

    def test_long_wait_is_capped_and_fails_over(self):
        calls = []
        sleeps = []

        def transport(url, key, body):
            calls.append(url)
            if 'groq.com' in url:
                raise rate_limited(url, 'Please try again in 30s.')
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'RATE_LIMIT_MAX_WAIT': '10'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            gateway.chat([], [])
        self.assertEqual(sleeps, [])
        self.assertEqual(sum(1 for u in calls if 'groq.com' in u), 1)
        self.assertEqual(gateway.active, 'openrouter')
        self.assertEqual(gateway.events[0]['status'], 'failed')

    def test_retry_same_route_waits_then_failover(self):
        models = []
        sleeps = []

        def transport(url, key, body):
            models.append((url, body['model']))
            if 'groq.com' in url:
                raise rate_limited(url, 'Please try again in 2s.')
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            gateway.chat([], [])
        self.assertEqual(sum(1 for u, _ in models if 'groq.com' in u), 5)
        self.assertEqual(sleeps, [2.0, 2.0, 2.0, 2.0])
        self.assertEqual(gateway.active, 'openrouter')
        self.assertEqual([(e['provider'], e['status']) for e in gateway.events],
                         [('groq', 'rate_limited'), ('groq', 'rate_limited'), ('groq', 'rate_limited'), ('groq', 'rate_limited'),
                          ('groq', 'failed'), ('gemini', 'failed'), ('cloudflare', 'failed'), ('openrouter', 'success')])

    def test_waits_until_route_recovers(self):
        calls = []
        sleeps = []

        def transport(url, key, body):
            calls.append(url)
            if len(calls) <= 2:
                raise rate_limited(url, 'Rate limit reached. Please try again in 2.5s.')
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(len(calls), 3)
        self.assertAlmostEqual(sleeps[0], 2.5)
        self.assertAlmostEqual(sleeps[1], 2.5)
        self.assertEqual(gateway.active, 'groq')

    def test_groq_413_rate_limit_waits_and_retries(self):
        calls = []
        sleeps = []

        def transport(url, key, body):
            calls.append(url)
            if len(calls) == 1:
                raise rate_limited(url, 'tokens per minute (TPM). Please try again in 5s.', code=413)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(sleeps, [5.0])
        self.assertEqual(gateway.active, 'groq')
        self.assertEqual(gateway.events[0]['status'], 'rate_limited')
        self.assertEqual(gateway.events[0]['http_status'], 413)

    def test_groq_413_tpm_window_full_waits_then_retries(self):
        calls = []
        sleeps = []

        def transport(url, key, body):
            calls.append(url)
            if len(calls) == 1:
                raise rate_limited(url, 'Request too large for model on tokens per minute (TPM): Limit 8000, Used 6852, Requested 6493, please reduce your message size and try again.', code=413)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'GROQ_API_KEY': 'g'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(sleeps, [30.0])
        self.assertEqual(len(calls), 2)
        self.assertEqual(gateway.events[0]['http_status'], 413)

    def test_too_large_413_without_tpm_text_fails_over_without_wait(self):
        sleeps = []

        def transport(url, key, body):
            if 'groq.com' in url:
                raise rate_limited(url, 'Request too large for model. Reduce the size of your request.', code=413)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(sleeps, [])
        self.assertEqual(gateway.active, 'gemini')

    def test_groq_400_tool_use_failed_retries_the_same_route(self):
        calls = []

        def transport(url, key, body):
            calls.append(url)
            if len(calls) == 1:
                raise rate_limited(url, '{"error":{"message":"Tool choice is none, but model called a tool","type":"invalid_request_error","code":"tool_use_failed","failed_generation":"{\\"name\\": \\"container.exec\\"}"}}', code=400)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        with patch.dict(os.environ, {'GROQ_API_KEY': 'g'}, clear=True):
            gateway = Gateway(transport, sleep=lambda s: None)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'ok')
        self.assertEqual(len(calls), 2)
        self.assertEqual(gateway.events[0]['status'], 'bad_generation')
        self.assertEqual(gateway.active, 'groq')

    def test_groq_400_tool_use_failed_gives_up_after_retries_and_fails_over(self):
        calls = []

        def transport(url, key, body):
            calls.append(url)
            if 'groq.com' in url:
                raise rate_limited(url, '{"error":{"message":"Tool choice is none, but model called a tool","code":"tool_use_failed"}}', code=400)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=lambda s: None)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(sum(1 for u in calls if 'groq.com' in u), 4)

    def test_groq_400_tool_use_failed_retry_adds_a_reminder(self):
        bodies = []

        def transport(url, key, body):
            bodies.append(body)
            if len(bodies) == 1:
                raise rate_limited(url, '{"error":{"code":"tool_use_failed"}}', code=400)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        with patch.dict(os.environ, {'GROQ_API_KEY': 'g'}, clear=True):
            gateway = Gateway(transport, sleep=lambda s: None)
            gateway.chat([{'role': 'user', 'content': 'Write the draft.'}], [])
        self.assertEqual(len(bodies), 2)
        self.assertGreater(len(bodies[1]['messages']), len(bodies[0]['messages']))
        self.assertIn('Do not call any tool', bodies[1]['messages'][-1]['content'])

    def test_413_request_too_large_by_itself_fails_over_without_wait(self):
        sleeps = []

        def transport(url, key, body):
            if 'groq.com' in url:
                raise rate_limited(url, '{"error":{"message":"Request too large for model `openai/gpt-oss-120b` on tokens per minute (TPM): Limit 8000, Requested 8506, please reduce your message size and try again."}}', code=413)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        with patch.dict(os.environ, {'GROQ_API_KEY': 'g', 'GEMINI_API_KEY': 'gem'}, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            msg = gateway.chat([], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(sleeps, [])
        self.assertEqual(gateway.active, 'gemini')

    def test_cloudflare_daily_neurons_message_is_a_daily_limit(self):
        self.assertTrue(is_daily_limit('you have used up your daily free allocation of 10,000 neurons'))
        self.assertTrue(is_tpm_limit('Request too large for model on tokens per minute (TPM)'))

    def test_total_wait_budget_stops_more_waits(self):
        sleeps = []

        def transport(url, key, body):
            raise rate_limited(url, 'Please try again in 10s.')

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'OPENROUTER_MODELS': 'm-one:free',
               'RATE_LIMIT_MAX_WAIT': '10', 'RATE_LIMIT_MAX_TOTAL_WAIT': '15'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            with self.assertRaises(ProviderError):
                gateway.chat([], [])
        self.assertEqual(sleeps, [10.0])
        self.assertEqual(sum(1 for e in gateway.events if e['status'] == 'rate_limited'), 1)

    def test_openrouter_daily_limit_stops_model_loop_and_does_not_wait(self):
        seen = []
        sleeps = []

        def transport(url, key, body):
            seen.append(body['model'])
            raise rate_limited(url, 'Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day.', {'Retry-After': '5'})

        env = {'OPENROUTER_API_KEY': 'o', 'OPENROUTER_MODELS': 'm-one:free,m-two:free'}
        with patch.dict(os.environ, env, clear=True):
            gateway = Gateway(transport, sleep=sleeps.append)
            gateway.active = 'openrouter'
            with self.assertRaises(ProviderError):
                gateway.chat([], [])
        self.assertEqual(seen, ['m-one:free'])
        self.assertEqual(sleeps, [])
        self.assertEqual(gateway.events[0]['provider'], 'openrouter')
        self.assertEqual(gateway.events[0]['status'], 'failed')
        self.assertIn('daily limit', gateway.events[0]['error'])

    def test_wait_text_helpers(self):
        self.assertTrue(is_daily_limit('free-models-per-day'))
        self.assertIsNone(rate_limit_wait('free-models-per-day', {'Retry-After': '5'}))
        self.assertEqual(rate_limit_wait('try again in 1m30s'), 90.0)
        self.assertEqual(rate_limit_wait('retry after 12 seconds'), 12.0)
        self.assertEqual(rate_limit_wait('{"retryDelay":"35s"}'), 35.0)

    def test_no_paid_fallback_and_fail_closed(self):
        def transport(url, key, body):
            raise urllib.error.HTTPError(url, 503, 'unavailable', {}, None)

        with patch.dict(os.environ, {'GROQ_API_KEY': 'fake', 'OPENROUTER_API_KEY': 'fake'}, clear=True):
            with self.assertRaises(ProviderError) as caught:
                Gateway(transport).chat([], [])
        text = str(caught.exception)
        for name in ('groq:', 'openrouter:', 'gemini:', 'cloudflare:'):
            self.assertIn(name, text)
        self.assertNotIn('\n', text)
        models = [PRIMARY_MODEL, FALLBACK_MODEL, GEMINI_MODEL, CLOUDFLARE_MODEL]
        self.assertEqual(len(set(models)), 4)
        self.assertNotIn('paid', ' '.join(models).lower())


if __name__ == '__main__':
    unittest.main()

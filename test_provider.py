import os, unittest, urllib.error
from unittest.mock import patch
from provider import Gateway, PRIMARY_MODEL, FALLBACK_MODEL, GEMINI_MODEL, CLOUDFLARE_MODEL, ProviderError


def ok_transport(model=None, calls=None):
    def transport(url, key, body):
        if calls is not None:
            calls.append((url, key, body['model'], body))
        return {'model': model or body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}
    return transport


class Tests(unittest.TestCase):
    def test_primary_success(self):
        with patch.dict(os.environ, {'GROQ_API_KEY': 'fake', 'OPENROUTER_API_KEY': 'fake'}, clear=True):
            g = Gateway(ok_transport())
            self.assertEqual(g.chat([], [])['content'], 'ok')
            self.assertEqual(g.active, 'groq')
            self.assertEqual(len(g.events), 1)

    def test_failover_sticks_and_free_only(self):
        calls = []

        def transport(url, key, body):
            calls.append(body['model'])
            if 'groq.com' in url:
                raise urllib.error.HTTPError(url, 429, 'rate limit', {}, None)
            return {'model': 'free-provider-model', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        with patch.dict(os.environ, {'GROQ_API_KEY': 'fake', 'OPENROUTER_API_KEY': 'fake'}, clear=True):
            g = Gateway(transport)
            g.chat([], [])
            g.chat([], [])
        self.assertEqual(calls, [PRIMARY_MODEL, FALLBACK_MODEL, FALLBACK_MODEL])
        self.assertEqual(g.active, 'openrouter')
        self.assertEqual(g.events[-1]['model_returned'], 'free-provider-model')

    def test_falls_through_openrouter_to_gemini(self):
        calls = []

        def transport(url, key, body):
            calls.append((url, body['model']))
            if 'groq.com' in url or 'openrouter.ai' in url:
                raise urllib.error.HTTPError(url, 429, 'rate limit', {}, None)
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'gemini ok'}}]}

        env = {'GROQ_API_KEY': 'g', 'OPENROUTER_API_KEY': 'o', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            g = Gateway(transport)
            msg = g.chat([{'role': 'user', 'content': 'hi'}], [])
        self.assertEqual(msg['content'], 'gemini ok')
        self.assertEqual(g.active, 'gemini')
        self.assertEqual(calls[-1][1], GEMINI_MODEL)
        self.assertIn('generativelanguage.googleapis.com/v1beta/openai/chat/completions', calls[-1][0])
        self.assertEqual([(e['provider'], e['status']) for e in g.events],
                         [('groq', 'failed'), ('openrouter', 'failed'), ('gemini', 'success')])
        self.assertEqual(g.events[0]['http_status'], 429)
        self.assertIn('HTTP 429', g.events[0]['error'])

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
            g = Gateway(transport)
            msg = g.chat([{'role': 'user', 'content': 'hi'}], [])
        self.assertEqual(msg['content'], 'cf ok')
        self.assertEqual(g.active, 'cloudflare')
        self.assertEqual(calls[-1][0], 'https://api.cloudflare.com/client/v4/accounts/abc123/ai/v1/chat/completions')
        self.assertEqual(calls[-1][1], CLOUDFLARE_MODEL)

    def test_gemini_and_cloudflare_receive_tool_calls_with_text_content(self):
        seen = {}

        def transport(url, key, body):
            seen[url] = body
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': ''}}]}

        tools = [{'type': 'function', 'function': {'name': 'get_events', 'description': 'List events', 'parameters': {'type': 'object', 'properties': {}}}}]
        messages = [
            {'role': 'user', 'content': 'list'},
            {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'c1', 'type': 'function', 'function': {'name': 'get_events', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': '[]'},
        ]
        env = {'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            g = Gateway(transport)
            g.active = 'gemini'
            g.chat(messages, tools)
        body = seen['https://generativelanguage.googleapis.com/v1beta/openai/chat/completions']
        self.assertIn('tools', body)
        self.assertEqual(body['messages'][1]['content'], '')
        self.assertEqual(body['tool_choice'], 'auto')
        self.assertEqual(body['messages'][2]['tool_call_id'], 'c1')

    def test_cloudflare_invalid_account_id_fails_over(self):
        def transport(url, key, body):
            return {'model': body['model'], 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}

        env = {'CLOUDFLARE_ACCOUNT_ID': '../../bad', 'CLOUDFLARE_API_TOKEN': 'token', 'GEMINI_API_KEY': 'gem'}
        with patch.dict(os.environ, env, clear=True):
            g = Gateway(transport)
            g.active = 'cloudflare'
            with self.assertRaises(ProviderError):
                g.chat([], [])
        self.assertTrue(all(e['status'] == 'failed' for e in g.events))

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

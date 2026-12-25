"""Temporary live probe for the Gemini and Cloudflare free routes."""
import json
from provider import Gateway, ProviderError, ROUTES, CLOUDFLARE_MODEL

TOOLS = [{
    'type': 'function',
    'function': {
        'name': 'get_status',
        'description': 'Return the demo status.',
        'parameters': {'type': 'object', 'properties': {'ping': {'type': 'string'}}, 'required': ['ping']},
    },
}]

PROMPTS = {
    'text': [
        {'role': 'system', 'content': 'You are a health check. Reply with the single word OK.'},
        {'role': 'user', 'content': 'Reply with the single word OK. Do not call any tool.'},
    ],
    'tool': [
        {'role': 'system', 'content': 'You are a health check. Use the get_status tool when asked.'},
        {'role': 'user', 'content': 'Call get_status with ping set to ok.'},
    ],
}

for provider in ('gemini', 'cloudflare'):
    model = CLOUDFLARE_MODEL if provider == 'cloudflare' else ROUTES[provider][3]
    for mode, messages in PROMPTS.items():
        g = Gateway()
        g.active = provider
        try:
            msg = g.chat(messages, TOOLS)
            print(json.dumps({
                'provider': provider,
                'mode': mode,
                'requested': model,
                'active': g.active,
                'content': (msg.get('content') or '')[:120],
                'tool_calls': [tc.get('function', {}).get('name') for tc in (msg.get('tool_calls') or [])],
                'events': g.events,
            }))
        except ProviderError as exc:
            print(json.dumps({'provider': provider, 'mode': mode, 'requested': model, 'error': str(exc)[:600], 'events': g.events}))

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

for provider in ('gemini', 'cloudflare'):
    g = Gateway()
    g.active = provider
    model = CLOUDFLARE_MODEL if provider == 'cloudflare' else ROUTES[provider][3]
    try:
        msg = g.chat([
            {'role': 'system', 'content': 'You are a health check. Reply with the single word OK.'},
            {'role': 'user', 'content': 'Reply with the single word OK. Do not call any tool.'},
        ], TOOLS)
        print(json.dumps({
            'provider': provider,
            'requested': model,
            'active': g.active,
            'content': (msg.get('content') or '')[:120],
            'tool_calls': [tc.get('function', {}).get('name') for tc in (msg.get('tool_calls') or [])],
            'events': g.events,
        }))
    except ProviderError as exc:
        print(json.dumps({'provider': provider, 'requested': model, 'error': str(exc)[:600], 'events': g.events}))

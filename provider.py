"""Cloud model gateway: free models only, with failover.

Order:
1. Groq (primary): openai/gpt-oss-120b on the free tier.
2. OpenRouter free router: openrouter/free (pinned; never a paid model).
3. Google Gemini free tier: gemini-3.8-flash (OpenAI-compatible endpoint).
4. Cloudflare Workers AI free allowance: @cf/openai/gpt-oss-120b.

On an error, missing key, rate limit, or bad reply, the gateway tries the next
route for that call. The route that answers becomes the active route for the
rest of the run, so a busy free tier does not slow every call. If every route
fails, the gateway fails closed.
"""
import json, os, re, urllib.error, urllib.request

GROQ_URL = 'https://api.groq.com/openai/v1/chat/completions'
OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions'
CLOUDFLARE_URL = 'https://api.cloudflare.com/client/v4/accounts/%s/ai/v1/chat/completions'
PRIMARY_MODEL = 'openai/gpt-oss-120b'
FALLBACK_MODEL = 'openrouter/free'
GEMINI_MODEL = 'gemini-3.8-flash'
CLOUDFLARE_MODEL = '@cf/openai/gpt-oss-120b'
PROVIDERS = ('groq', 'openrouter', 'gemini', 'cloudflare')
ROUTES = {
    'groq': ('GROQ_API_KEY', GROQ_URL, 'GROQ_MODEL', PRIMARY_MODEL),
    'openrouter': ('OPENROUTER_API_KEY', OPENROUTER_URL, None, FALLBACK_MODEL),
    'gemini': ('GEMINI_API_KEY', GEMINI_URL, 'GEMINI_MODEL', GEMINI_MODEL),
}


class ProviderError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _clean(messages):
    # Send only standard fields so extra provider fields cannot cause 400 errors.
    out = []
    for m in messages:
        role = m.get('role')
        if role == 'assistant':
            c = {'role': 'assistant', 'content': m.get('content') or ''}
            if m.get('tool_calls'):
                c['tool_calls'] = [{'id': tc.get('id'), 'type': 'function', 'function': {'name': tc['function']['name'], 'arguments': tc['function'].get('arguments') or '{}'}} for tc in m['tool_calls']]
            out.append(c)
        elif role == 'tool':
            out.append({'role': 'tool', 'tool_call_id': m.get('tool_call_id'), 'content': m.get('content', '')})
        else:
            out.append({'role': role, 'content': m.get('content', '')})
    return out


class Gateway:
    def __init__(self, transport=None):
        self.transport = transport or self._http
        self.events = []
        self.active = 'groq'
        self.max_calls = int(os.getenv('MAX_MODEL_CALLS', '32'))
        self.calls = 0

    @staticmethod
    def _http(url, key, body):
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST', headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'AssetWorksNewsletterPrototype/1.0'})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    def _request(self, provider, messages, tools):
        if provider == 'cloudflare':
            account = os.getenv('CLOUDFLARE_ACCOUNT_ID', '').strip()
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', account or ''):
                raise ProviderError('cloudflare account ID missing or invalid')
            key = os.getenv('CLOUDFLARE_API_TOKEN', '').strip()
            url = CLOUDFLARE_URL % account
            model = os.getenv('CLOUDFLARE_MODEL', CLOUDFLARE_MODEL)
        else:
            key_var, url, model_var, default_model = ROUTES[provider]
            key = os.getenv(key_var, '').strip()
            model = os.getenv(model_var, default_model) if model_var else default_model
        if not key:
            raise ProviderError(provider + ' API key missing')
        body = {'model': model, 'messages': _clean(messages), 'stream': False, 'temperature': 0.2}
        if tools:
            body['tools'] = tools
            body['tool_choice'] = 'auto'
        try:
            result = self.transport(url, key, body)
        except urllib.error.HTTPError as ex:
            detail = ' '.join(ex.read(500).decode('utf-8', 'replace').split())
            raise ProviderError('HTTP ' + str(ex.code) + ': ' + detail[:400], ex.code) from None
        if not isinstance(result, dict) or not result.get('choices'):
            raise ProviderError('Malformed response from ' + provider)
        msg = result['choices'][0].get('message')
        if not isinstance(msg, dict):
            raise ProviderError('Missing assistant message from ' + provider)
        self.events.append({'provider': provider, 'model_requested': model, 'model_returned': result.get('model', model), 'status': 'success', 'usage': result.get('usage', {})})
        return msg

    def chat(self, messages, tools):
        if self.calls >= self.max_calls:
            raise ProviderError('Model call budget exceeded')
        self.calls += 1
        start = PROVIDERS.index(self.active) if self.active in PROVIDERS else 0
        order = list(PROVIDERS[start:])
        errors = []
        for provider in order:
            try:
                msg = self._request(provider, messages, tools)
                self.active = provider
                return msg
            except (ProviderError, OSError, ValueError, KeyError) as exc:
                self.events.append({'provider': provider, 'status': 'failed', 'http_status': getattr(exc, 'status', None), 'error': str(exc)[:400]})
                errors.append(provider + ': ' + str(exc))
        raise ProviderError('All configured routes unavailable: ' + ' | '.join(errors))

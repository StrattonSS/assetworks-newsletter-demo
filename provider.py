"""Cloud model gateway: free models only, with failover.

Order:
1. Groq (primary): openai/gpt-oss-120b on the free tier.
2. Google Gemini free tier: gemini-3.8-flash (OpenAI-compatible endpoint).
3. Cloudflare Workers AI free allowance: @cf/openai/gpt-oss-120b.
4. OpenRouter free instruct models (pinned free IDs; never a paid model).

On an error, missing key, rate limit, truncated reply, or bad reply, the gateway
tries the next route for that call. The route that answers becomes the active
route for the rest of the run, so a busy free tier does not slow every call.
If every route fails, the gateway fails closed.
"""
import datetime, email.utils, json, os, re, threading, time, urllib.error, urllib.request

GROQ_URL = 'https://api.groq.com/openai/v1/chat/completions'
OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions'
CLOUDFLARE_URL = 'https://api.cloudflare.com/client/v4/accounts/%s/ai/v1/chat/completions'
PRIMARY_MODEL = 'openai/gpt-oss-120b'
# Explicit free instruct-style models. Avoid openrouter/free, which can route
# to reasoning models that burn all output tokens and return non-JSON text.
OPENROUTER_MODELS = (
    'recursive/flint-v1.1:free',
    'particle-ai/particle-1:free',
    'google/gemma-4-31b-it:free',
    'nvidia/nemotron-3.5-lightning:free',
    'z-ai/glm-5.3:free',
)
FALLBACK_MODEL = OPENROUTER_MODELS[0]
GEMINI_MODEL = 'gemini-3.8-flash'
CLOUDFLARE_MODEL = '@cf/openai/gpt-oss-120b'
PROVIDERS = ('groq', 'gemini', 'cloudflare', 'openrouter')
ROUTES = {
    'groq': ('GROQ_API_KEY', GROQ_URL, 'GROQ_MODEL', PRIMARY_MODEL),
    'openrouter': ('OPENROUTER_API_KEY', OPENROUTER_URL, None, FALLBACK_MODEL),
    'gemini': ('GEMINI_API_KEY', GEMINI_URL, 'GEMINI_MODEL', GEMINI_MODEL),
}


class ProviderError(RuntimeError):
    def __init__(self, message, status=None, wait_seconds=None):
        super().__init__(message)
        self.status = status
        self.wait_seconds = wait_seconds


def is_daily_limit(text):
    """True when a rate limit is account-wide per day; waiting will not help."""
    low = str(text or '').lower()
    return any(marker in low for marker in ('free-models-per-day', 'free_daily_limit', 'per-day', 'per day', 'daily limit', 'perday'))


DURATION_UNIT = r'(?:ms|seconds?|secs?|minutes?|mins?|hours?|hrs?|s|m|h)'
DURATION_TOKEN_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(' + DURATION_UNIT + r')(?![a-z])', re.I)
WAIT_PHRASE_RE = re.compile(
    r'(?:try again|retry|resets?|available again|wait)\s+(?:in|after)\s+'
    r'((?:\d+(?:\.\d+)?\s*' + DURATION_UNIT + r'(?![a-z])\s*)+)', re.I)
RETRY_DELAY_RE = re.compile(r'"?retryDelay"?\s*[:=]\s*"?(\d+(?:\.\d+)?)s', re.I)


def _duration_seconds(segment):
    total = 0.0
    found = False
    for number, unit in DURATION_TOKEN_RE.findall(segment or ''):
        found = True
        value = float(number)
        unit = unit.lower()
        if unit == 'ms':
            total += value / 1000.0
        elif unit.startswith('s'):
            total += value
        elif unit.startswith('m'):
            total += value * 60.0
        elif unit.startswith('h'):
            total += value * 3600.0
    return total if found else None


def _header_wait(headers):
    if not headers:
        return None
    value = None
    try:
        value = headers.get('Retry-After') or headers.get('retry-after')
    except Exception:
        value = None
    value = str(value or '').strip()
    if not value:
        return None
    if re.fullmatch(r'\d+(?:\.\d+)?', value):
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        return max(0.0, (when - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def rate_limit_wait(text, headers=None):
    """Seconds to wait from Retry-After or reset text, or None for daily limits."""
    text = str(text or '')
    if is_daily_limit(text):
        return None
    wait = _header_wait(headers)
    if wait is not None:
        return wait
    match = WAIT_PHRASE_RE.search(text)
    if match:
        wait = _duration_seconds(match.group(1))
        if wait is not None:
            return wait
    match = RETRY_DELAY_RE.search(text)
    if match:
        return float(match.group(1))
    return None


# Gemini 3 rejects a tool call history without a thought signature. Use this
# documented placeholder for a call that another provider made or that was
# stored without a signature.
GEMINI_SIGNATURE_PLACEHOLDER = 'skip_thought_signature_validator'


def _gemini_extra(tool_call):
    """Return Gemini tool-call extra_content with a thought signature, or None."""
    extra = tool_call.get('extra_content')
    if isinstance(extra, dict):
        google = extra.get('google')
        if isinstance(google, dict) and isinstance(google.get('thought_signature'), str) and google['thought_signature']:
            return extra
    for key in ('thought_signature', 'thoughtSignature'):
        sig = tool_call.get(key)
        if isinstance(sig, str) and sig:
            return {'google': {'thought_signature': sig}}
    return None


def _clean(messages, provider=None):
    # Send only standard fields so extra provider fields cannot cause 400 errors.
    # Gemini also needs its thought_signature on replayed tool calls.
    gemini = provider == 'gemini'
    out = []
    for m in messages:
        role = m.get('role')
        if role == 'assistant':
            c = {'role': 'assistant', 'content': m.get('content') or ''}
            if m.get('tool_calls'):
                calls = []
                signed = False
                for tc in m['tool_calls']:
                    item = {'id': tc.get('id'), 'type': 'function', 'function': {'name': tc['function']['name'], 'arguments': tc['function'].get('arguments') or '{}'}}
                    if gemini:
                        extra = _gemini_extra(tc)
                        if extra:
                            item['extra_content'] = extra
                            signed = True
                    calls.append(item)
                if gemini and not signed:
                    calls[0]['extra_content'] = {'google': {'thought_signature': GEMINI_SIGNATURE_PLACEHOLDER}}
                c['tool_calls'] = calls
            out.append(c)
        elif role == 'tool':
            out.append({'role': 'tool', 'tool_call_id': m.get('tool_call_id'), 'content': m.get('content', '')})
        else:
            out.append({'role': role, 'content': m.get('content', '')})
    return out


def openrouter_models():
    """Return the free OpenRouter model IDs to try, in order."""
    raw = os.getenv('OPENROUTER_MODELS', '').strip()
    items = [x.strip() for x in raw.split(',')] if raw else list(OPENROUTER_MODELS)
    out = []
    for item in items:
        if not item or not item.endswith(':free') or 'reasoning' in item.lower():
            continue
        if item not in out:
            out.append(item)
    return tuple(out) or OPENROUTER_MODELS


class Gateway:
    def __init__(self, transport=None, sleep=None):
        self.transport = transport or self._http
        self.sleep = sleep or time.sleep
        self.events = []
        self.active = self._start_provider()
        self.max_calls = int(os.getenv('MAX_MODEL_CALLS', '32'))
        try:
            self.max_tokens = max(256, min(8192, int(os.getenv('MAX_OUTPUT_TOKENS', '4096'))))
        except ValueError:
            self.max_tokens = 4096
        try:
            self.max_wait = max(0, min(120, int(os.getenv('RATE_LIMIT_MAX_WAIT', '60'))))
        except ValueError:
            self.max_wait = 60
        try:
            self.max_total_wait = max(0, min(300, int(os.getenv('RATE_LIMIT_MAX_TOTAL_WAIT', '300'))))
        except ValueError:
            self.max_total_wait = 300
        try:
            self.max_waits_per_call = max(0, min(10, int(os.getenv('RATE_LIMIT_MAX_WAITS', '4'))))
        except ValueError:
            self.max_waits_per_call = 4
        self.waited = 0.0
        self.calls = 0
        self.started = time.monotonic()
        try:
            self.time_budget = max(0, min(900, int(os.getenv('MODEL_RUN_BUDGET', '600'))))
        except ValueError:
            self.time_budget = 600

    @staticmethod
    def _start_provider():
        """Spread runs across free tiers: rotate the start provider by UTC 3-hour block."""
        if os.getenv('MODEL_ROTATE', '').strip() != '1':
            return 'groq'
        hour = datetime.datetime.now(datetime.timezone.utc).hour
        return PROVIDERS[(hour // 3) % len(PROVIDERS)]

    @staticmethod
    def _http(url, key, body):
        try:
            timeout = max(15, min(120, int(os.getenv('MODEL_HTTP_TIMEOUT', '45'))))
        except ValueError:
            timeout = 45
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST', headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'AssetWorksNewsletterPrototype/1.0'})
        result = {}

        def fetch():
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    result['value'] = json.load(response)
            except Exception as exc:
                result['error'] = exc

        worker = threading.Thread(target=fetch, daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            raise TimeoutError('model request timed out after %ds' % timeout)
        if 'error' in result:
            raise result['error']
        return result.get('value')

    def _request(self, provider, messages, tools, model=None):
        if provider == 'openrouter' and model is None:
            errors = []
            wait = None
            last_status = None
            for candidate in openrouter_models():
                try:
                    return self._request(provider, messages, tools, model=candidate)
                except ProviderError as exc:
                    errors.append(candidate + ': ' + str(exc))
                    if is_daily_limit(str(exc)):
                        raise ProviderError('OpenRouter daily limit reached: ' + ' | '.join(errors)[:700], exc.status or 429) from None
                    if wait is None and exc.wait_seconds is not None:
                        wait = exc.wait_seconds
                    last_status = exc.status or last_status
            raise ProviderError('All free OpenRouter models failed: ' + ' | '.join(errors)[:700], last_status, wait_seconds=wait)
        if provider == 'cloudflare':
            account = os.getenv('CLOUDFLARE_ACCOUNT_ID', '').strip()
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', account or ''):
                raise ProviderError('cloudflare account ID missing or invalid')
            key = os.getenv('CLOUDFLARE_API_TOKEN', '').strip()
            url = CLOUDFLARE_URL % account
            model = model or os.getenv('CLOUDFLARE_MODEL', CLOUDFLARE_MODEL)
        else:
            key_var, url, model_var, default_model = ROUTES[provider]
            key = os.getenv(key_var, '').strip()
            model = model or (os.getenv(model_var, default_model) if model_var else default_model)
        if not key:
            raise ProviderError(provider + ' API key missing')
        body = {'model': model, 'messages': _clean(messages, provider), 'stream': False, 'temperature': 0.2, 'max_tokens': self.max_tokens}
        if tools:
            body['tools'] = tools
            body['tool_choice'] = 'auto'
        try:
            result = self.transport(url, key, body)
        except urllib.error.HTTPError as ex:
            detail = ' '.join(ex.read(500).decode('utf-8', 'replace').split())
            wait = None
            if ex.code in (413, 429) and not (ex.code == 413 and 'request too large' in detail.lower()):
                wait = rate_limit_wait(detail, getattr(ex, 'headers', None))
            raise ProviderError('HTTP ' + str(ex.code) + ': ' + detail[:400], ex.code, wait_seconds=wait) from None
        if not isinstance(result, dict) or not result.get('choices'):
            raise ProviderError('Malformed response from ' + provider)
        choice = result['choices'][0]
        if not isinstance(choice, dict):
            raise ProviderError('Malformed response from ' + provider)
        msg = choice.get('message')
        if not isinstance(msg, dict):
            raise ProviderError('Missing assistant message from ' + provider)
        content = msg.get('content')
        if content is None:
            msg['content'] = ''
        elif not isinstance(content, str):
            raise ProviderError('Malformed message content from ' + provider)
        if str(choice.get('finish_reason') or '') in ('length', 'max_tokens'):
            raise ProviderError(provider + ' reply hit the output token limit')
        if not str(msg.get('content') or '').strip() and not msg.get('tool_calls'):
            raise ProviderError(provider + ' returned an empty reply')
        self.events.append({'provider': provider, 'model_requested': model, 'model_returned': result.get('model', model), 'status': 'success', 'usage': result.get('usage', {})})
        return msg

    def _attempt(self, provider, messages, tools):
        waits = 0
        while True:
            try:
                return self._request(provider, messages, tools)
            except ProviderError as exc:
                wait = getattr(exc, 'wait_seconds', None)
                short_wait = (wait is not None and not is_daily_limit(str(exc))
                              and self.max_wait > 0 and 0 <= wait <= self.max_wait
                              and self.waited + wait <= self.max_total_wait)
                if exc.status in (413, 429) and short_wait and waits < self.max_waits_per_call:
                    waits += 1
                    self.events.append({'provider': provider, 'status': 'rate_limited', 'http_status': exc.status,
                                        'wait_seconds': round(float(wait), 2), 'error': str(exc)[:400]})
                    self.waited += wait
                    print('[model] %s rate limited; waiting %.1fs' % (provider, wait), flush=True)
                    if wait > 0:
                        self.sleep(wait)
                    continue
                raise

    def _time_left(self):
        if self.time_budget <= 0:
            return None
        return self.time_budget - (time.monotonic() - self.started)

    def chat(self, messages, tools):
        if self.calls >= self.max_calls:
            raise ProviderError('Model call budget exceeded')
        left = self._time_left()
        if left is not None and left <= 0:
            raise ProviderError('Model run time budget exceeded')
        self.calls += 1
        start = PROVIDERS.index(self.active) if self.active in PROVIDERS else 0
        # Try every route once, in a ring from the active one. A route that was
        # skipped or failed earlier in the run gets another chance at the end.
        order = [PROVIDERS[(start + k) % len(PROVIDERS)] for k in range(len(PROVIDERS))]
        errors = []
        for provider in order:
            left = self._time_left()
            if left is not None and left <= 0:
                errors.append('time budget exceeded')
                break
            try:
                msg = self._attempt(provider, messages, tools)
                self.active = provider
                last = self.events[-1] if self.events else {}
                print('[model] %s answered (%s)' % (provider, last.get('model_returned') or last.get('model_requested') or '?'), flush=True)
                return msg
            except (ProviderError, OSError, ValueError, KeyError) as exc:
                self.events.append({'provider': provider, 'status': 'failed', 'http_status': getattr(exc, 'status', None), 'error': str(exc)[:400]})
                errors.append(provider + ': ' + str(exc))
                print('[model] %s failed: %s' % (provider, str(exc)[:160]), flush=True)
        raise ProviderError('All configured routes unavailable: ' + ' | '.join(errors))

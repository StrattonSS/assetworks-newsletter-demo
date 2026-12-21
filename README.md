# AssetWorks Facilities: Free-Only Cloud Agent + Marketing Review Dashboard

**Python 3.10+**, standard library only. No local LLM installation required.

## Configuration
Set these environment variables in PowerShell for your current terminal session (use your actual keys, do not paste them into code or commit them):

    $env:GROQ_API_KEY = 'your-groq-key'
    $env:OPENROUTER_API_KEY = 'your-openrouter-key'

Get keys from https://console.groq.com/keys and https://openrouter.ai/settings/keys. Both providers' free-tier limits and model availability can change.

## Run

    python agent.py --live
    python dashboard.py

Open http://127.0.0.1:8765. Paste the contents of `output/editorial_report.json` into the dashboard's import form. Review, approve, and schedule the draft.

`python agent.py --demo` generates a fixed offline sample **without AI** and needs no keys.

## Agentic design
The model chooses when to call `get_candidates` and `get_article`, which articles to feature, and how to draft and order the stories. The app validates source IDs and official URLs, renders newsletter HTML, and logs both tool calls and provider events in `output/editorial_report.json`.

## Automatic failover
- **Primary:** GroqCloud `openai/gpt-oss-120b`.
- **Fallback:** OpenRouter `openrouter/free` (free-only model router, no paid fallback).
- On a Groq error, missing key, timeout, rate limit, invalid response, or service failure, the gateway immediately attempts OpenRouter for that model call. The rest of that agent run stays on OpenRouter after a switch.
- If both routes fail, the agent **fails closed** without publishing a newsletter. The gateway limits total model calls to 16 (configurable with `MAX_MODEL_CALLS`).
- `provider_trace` logs the attempted provider, returned model ID, errors, and usage metadata. OpenRouter's free router may select a different model per request, so the model used is recorded.
- To guarantee zero **model API charges**, the fallback uses only `openrouter/free`. Do not add paid model IDs or paid fallbacks. Groq must remain on its free plan.

## Limitations
This is a prototype. The dashboard is localhost-only, without login, CSRF defense, audit trail, real mail sending, resilient scheduled jobs, or editorial revision UI. Due scheduled newsletters are marked `ready_for_delivery`, not emailed. The agent uses HTML extraction from the official blog; production should use a CMS API/feed. Free hosted API capacity is not guaranteed and may change. API keys must be protected. Review generated claims before approval. The Python app still needs a computer or server to run weekly.

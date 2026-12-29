"""Diagnostic helper. Prints local environment values and Python paths; this is not a unit test."""
import os
import sys

print("Environment variables:")
for key in ['GROQ_API_KEY', 'OPENROUTER_API_KEY', 'GEMINI_API_KEY', 'CLOUDFLARE_ACCOUNT_ID', 'CLOUDFLARE_API_TOKEN']:
    value = os.getenv(key)
    print(f"{key}: {repr(value)}")

print("\nPython executable:", sys.executable)
print("Current working directory:", os.getcwd())
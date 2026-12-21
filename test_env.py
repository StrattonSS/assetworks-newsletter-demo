import os
import sys

print("Environment variables:")
for key in ['GROQ_API_KEY', 'OPENROUTER_API_KEY']:
    value = os.getenv(key)
    print(f"{key}: {repr(value)}")

print("\nPython executable:", sys.executable)
print("Current working directory:", os.getcwd())
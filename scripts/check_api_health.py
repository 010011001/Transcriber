import os
import sys
import json
import time
from datetime import datetime, timezone
import httpx
import ollama

# Add the project root to sys.path
sys.path.append(os.getcwd())

def test_groq_key(key, label):
    """Test Groq key with a real completion request."""
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json"
    }
    # Use a model that's likely valid in April 2026
    payload = {
        "model": "llama-3.1-8b-instant",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1
    }
    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=10)
        if resp.status_code == 200:
            return "healthy", ""
        else:
            try:
                err = resp.json().get("error", {}).get("message", resp.text[:100])
            except:
                err = resp.text[:100]
            return f"failed ({resp.status_code})", err
    except Exception as e:
        return "error", str(e)

def test_ollama_key(key, label):
    """Test Ollama cloud key with a real completion request."""
    host = "https://ollama.com"
    model = os.getenv("OLLAMA_MODEL", "gpt-oss:120b-cloud")
    
    try:
        client = ollama.Client(
            host=host,
            headers={"Authorization": f"Bearer {key}"}
        )
        # Attempt a tiny generation
        resp = client.generate(
            model=model,
            prompt="hi",
            options={"num_predict": 1}
        )
        return "healthy", ""
    except Exception as e:
        err_str = str(e).lower()
        if "401" in err_str or "unauthorized" in err_str or "invalid token" in err_str:
            return "restricted/banned", str(e)[:100]
        elif "429" in err_str:
            return "rate_limited", "Too many requests"
        else:
            return "failed/error", str(e)[:100]

def main():
    print("\n" + "="*80)
    print(" DEEP API KEY HEALTH CHECK v2 ".center(80, "="))
    print("="*80 + "\n")

    # 1. Groq Keys
    print("--- GROQ API KEYS (Testing llama-3.1-8b-instant) ---")
    seen_groq = set()
    for i in range(1, 17):
        key = os.getenv(f"GROQ_API_KEY_{i}", "").strip()
        if key and key not in seen_groq:
            status, reason = test_groq_key(key, f"key_{i}")
            color = "\033[92m" if "healthy" in status else "\033[91m"
            print(f"key_{i:2} | {color}{status:20}\033[0m | {reason}")
            seen_groq.add(key)
    
    legacy_groq = os.getenv("GROQ_API_KEY", "").strip()
    if legacy_groq and legacy_groq not in seen_groq:
        status, reason = test_groq_key(legacy_groq, "key_legacy")
        color = "\033[92m" if "healthy" in status else "\033[91m"
        print(f"legacy | {color}{status:20}\033[0m | {reason}")

    print("\n" + "-"*80 + "\n")

    # 2. Ollama Cloud Keys
    print(f"--- OLLAMA CLOUD KEYS (Testing {os.getenv('OLLAMA_MODEL', 'gpt-oss:120b-cloud')}) ---")
    seen_ollama = set()
    for i in range(1, 16):
        key = os.getenv(f"OLLAMA_KEY_{i}", "").strip()
        if key and key not in seen_ollama:
            status, reason = test_ollama_key(key, f"key_{i}")
            color = "\033[92m" if "healthy" in status else "\033[91m"
            print(f"key_{i:2} | {color}{status:20}\033[0m | {reason}")
            seen_ollama.add(key)

    print("\n" + "="*80)
    print(f" Check complete at {datetime.now(timezone.utc).isoformat()} ".center(80, "="))
    print("="*80 + "\n")

if __name__ == "__main__":
    main()


# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import httpx
import time
import json
import os
import subprocess

BASE_URL = "https://api.soundinked.com"

ACCOUNTS = [
    {"tier": "Free", "email": _test_environ['SOUNDINK_TEST_FREE_EMAIL'], "password": _test_environ['SOUNDINK_TEST_FREE_PASSWORD'], "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Free Trial", "email": _test_environ['SOUNDINK_TEST_BASIC_EMAIL'], "password": _test_environ['SOUNDINK_TEST_BASIC_PASSWORD'], "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Basic", "email": _test_environ['SOUNDINK_TEST_TRIAL_EMAIL'], "password": _test_environ['SOUNDINK_TEST_TRIAL_PASSWORD'], "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Pro", "email": _test_environ['SOUNDINK_TEST_PRIMARY_EMAIL'], "password": _test_environ['SOUNDINK_TEST_PRIMARY_PASSWORD'], "token": None, "id": None, "start_credits": 0, "end_credits": 0},
]

client = httpx.Client(timeout=30.0)

print("--- REGISTERING ACCOUNTS ---")
for acc in ACCOUNTS[:3]:
    try:
        res = client.post(f"{BASE_URL}/auth/register", json={
            "email": acc["email"],
            "password": acc["password"],
            "full_name": acc["tier"] + " User",
            "birthdate": "2000-01-01",
            "gender": "Other"
        })
        print(f"Register {acc['email']}: {res.status_code} - {res.text[:100]}")
    except Exception as e:
        print(f"Failed to register {acc['email']}: {e}")

print("\n--- LOGGING IN ---")
for acc in ACCOUNTS:
    for attempt in range(3):
        try:
            res = client.post(f"{BASE_URL}/auth/login", json={
                "email": acc["email"],
                "password": acc["password"]
            })
            if res.status_code == 200:
                data = res.json()
                acc["token"] = data["access_token"]
                acc["id"] = data["user"]["id"]
                
                # Get credits
                prof = client.get(f"{BASE_URL}/auth/me", headers={"Authorization": f"Bearer {acc['token']}"})
                if prof.status_code == 200:
                    pdata = prof.json()
                    acc["start_credits"] = pdata.get("free_credits", 0) + pdata.get("basic_credits", 0) + pdata.get("pro_credits", 0)
                print(f"Login {acc['email']}: SUCCESS | Credits: {acc['start_credits']}")
                break
            else:
                print(f"Login {acc['email']} attempt {attempt+1} failed: {res.status_code} - {res.text[:100]}")
                if res.status_code in [502, 503, 429]:
                    time.sleep(2)
                    continue
                break
        except Exception as e:
            print(f"Login error {acc['email']} attempt {attempt+1}: {e}")
            time.sleep(2)

out_path = "tests/accounts.json" if os.path.exists("tests") else "accounts.json"
with open(out_path, "w") as f:
    # Do not save passwords in this file for safety.
    safe_accs = [{k:v for k,v in a.items() if k != "password"} for a in ACCOUNTS]
    json.dump(safe_accs, f, indent=2)

print("\n--- ACCOUNTS READY ---")


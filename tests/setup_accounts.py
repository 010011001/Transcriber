import httpx
import time
import json
import os
import subprocess

BASE_URL = "http://localhost:8002"

ACCOUNTS = [
    {"tier": "Free", "email": "REDACTED_PRIVATE_CREDENTIAL", "password": 'REDACTED_PRIVATE_CREDENTIAL', "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Free Trial", "email": "REDACTED_PRIVATE_CREDENTIAL", "password": 'REDACTED_PRIVATE_CREDENTIAL', "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Basic", "email": "REDACTED_PRIVATE_CREDENTIAL", "password": 'REDACTED_PRIVATE_CREDENTIAL', "token": None, "id": None, "start_credits": 0, "end_credits": 0},
    {"tier": "Pro", "email": "REDACTED_PRIVATE_CREDENTIAL", "password": 'REDACTED_PRIVATE_CREDENTIAL', "token": None, "id": None, "start_credits": 0, "end_credits": 0},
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
        else:
            print(f"Login {acc['email']} FAILED: {res.status_code} - {res.text[:100]}")
    except Exception as e:
        print(f"Login error {acc['email']}: {e}")

with open("accounts.json", "w") as f:
    # Do not save passwords in this file for safety.
    safe_accs = [{k:v for k,v in a.items() if k != "password"} for a in ACCOUNTS]
    json.dump(safe_accs, f, indent=2)

print("\n--- ACCOUNTS READY ---")

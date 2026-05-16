import httpx
import json

BASE_URL = "http://localhost:8002"

with open("accounts.json", "r") as f:
    accounts = json.load(f)

for acc in accounts:
    try:
        prof = httpx.get(f"{BASE_URL}/auth/me", headers={"Authorization": f"Bearer {acc['token']}"})
        if prof.status_code == 200:
            pdata = prof.json()
            end_credits = pdata.get("free_credits", 0) + pdata.get("basic_credits", 0) + pdata.get("pro_credits", 0)
            print(f"Account {acc['email']} - Start: {acc['start_credits']}, End: {end_credits}, Used: {acc['start_credits'] - end_credits}")
    except Exception as e:
        print(e)

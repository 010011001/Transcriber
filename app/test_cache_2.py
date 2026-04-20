import requests
import time
import sys
import uuid

API_URL = "http://localhost:8002"

# 1. Login
login_res = requests.post(f"{API_URL}/auth/login", json={
    "email": "test@example.com",
    "password": 'REDACTED_PRIVATE_CREDENTIAL'
}).json()

if "access_token" not in login_res:
    print(f"Login failed: {login_res}")
    sys.exit(1)

token = login_res["access_token"]
headers = {"Authorization": f"Bearer {token}"}

# URL to test (different from previous uses)
unique_id = str(uuid.uuid4()).replace("-", "")[:8]
test_url = f"https://www.youtube.com/watch?v={unique_id}"

print(f"--- Test 1: First transcription ({test_url}) ---")
res = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
if res.status_code != 200:
    print(f"Failed to submit: {res.status_code} {res.text}")
    sys.exit(1)

task_id = res.json()["task_id"]
print(f"Task ID: {task_id}")

while True:
    status_res = requests.get(f"{API_URL}/status/{task_id}", headers=headers).json()
    status = status_res.get("status")
    print(f"Status 1: {status}")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print(f"\n--- Test 2: Second transcription ({test_url}) ---")
res2 = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
task_id_2 = res2.json()["task_id"]
print(f"Task ID 2: {task_id_2}")

while True:
    status_res2 = requests.get(f"{API_URL}/status/{task_id_2}", headers=headers).json()
    status = status_res2.get("status")
    print(f"Status 2: {status}")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print("\n--- Summary ---")
# Check from_cache flag
print(f"Is from_cache on task 2? {status_res2.get('from_cache')}")

# Add the test url to a file so we can query DB directly
with open('/app/app/test_url.txt', 'w') as f:
    f.write(unique_id)

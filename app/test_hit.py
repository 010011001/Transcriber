import requests
import time
import sys
import psycopg2

API_URL = "http://localhost:8002"

login_res = requests.post(f"{API_URL}/auth/login", json={
    "email": "test@example.com",
    "password": 'REDACTED_PRIVATE_CREDENTIAL'
}).json()

if "access_token" not in login_res:
    print(f"Login failed: {login_res}")
    sys.exit(1)

token = login_res["access_token"]
headers = {"Authorization": f"Bearer {token}"}

test_url = f"https://www.youtube.com/watch?v=jNQXAC9IVRw"

print(f"--- Test 1/3: First transcription ({test_url}) ---")
res = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
task_id = res.json()["task_id"]
while True:
    status_res = requests.get(f"{API_URL}/status/{task_id}", headers=headers).json()
    status = status_res.get("status")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print("\n--- Summary ---")
conn = psycopg2.connect("postgres://postgres.rlmvwqbnmqlqojdxrpzr:fallorina_0000@aws-1-ap-southeast-2.pooler.supabase.com:5432/postgres")
cur = conn.cursor()

cur.execute("SELECT hit_count FROM public.url_cache WHERE source_url = 'jNQXAC9IVRw';")
cache_row = cur.fetchone()
print(f"Final hit_count in DB: {cache_row[0] if cache_row else 'None'}")

cur.close()
conn.close()

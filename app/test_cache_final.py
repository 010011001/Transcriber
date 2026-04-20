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

test_url = f"https://www.youtube.com/watch?v=dQw4w9WgXcQ"

print(f"--- Test 1/3: First transcription ({test_url}) ---")
res = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
task_id = res.json()["task_id"]
while True:
    status_res = requests.get(f"{API_URL}/status/{task_id}", headers=headers).json()
    status = status_res.get("status")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print(f"\n--- Test 2/3: Second transcription ({test_url}) ---")
res2 = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
task_id_2 = res2.json()["task_id"]
while True:
    status_res2 = requests.get(f"{API_URL}/status/{task_id_2}", headers=headers).json()
    status = status_res2.get("status")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print(f"\n--- Test 3/3: Third transcription ({test_url}) ---")
res3 = requests.post(f"{API_URL}/transcribe/url", json={"video_url": test_url}, headers=headers)
task_id_3 = res3.json()["task_id"]
while True:
    status_res3 = requests.get(f"{API_URL}/status/{task_id_3}", headers=headers).json()
    status = status_res3.get("status")
    if status in ["completed", "failed"]:
        break
    time.sleep(2)

print("\n--- Summary ---")
conn = psycopg2.connect("postgres://postgres.rlmvwqbnmqlqojdxrpzr:fallorina_0000@aws-1-ap-southeast-2.pooler.supabase.com:5432/postgres")
cur = conn.cursor()

cur.execute("SELECT hit_count FROM public.url_cache WHERE source_url = 'dQw4w9WgXcQ';")
cache_row = cur.fetchone()
print(f"Final hit_count in DB: {cache_row[0] if cache_row else 'None'}")

cur.execute("SELECT task_id, from_cache, created_at FROM public.transcriptions WHERE source_url LIKE '%dQw4w9WgXcQ%' ORDER BY created_at ASC;")
rows = cur.fetchall()
for i, row in enumerate(rows):
    print(f"Transcription {i+1}: from_cache={row[1]}")

cur.close()
conn.close()

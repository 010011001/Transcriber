import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_ANON_KEY")
API_URL = "http://localhost:8002"

email = "reymarkfallorina@gmail.com"
password = 'REDACTED_PRIVATE_CREDENTIAL'

print("Logging into Supabase...")
res = requests.post(f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
    headers={"apikey": SUPABASE_KEY, "Content-Type": "application/json"},
    json={"email": email, "password": password}
)
if res.status_code != 200:
    print("Login failed:", res.text)
    exit(1)

token = res.json()["access_token"]
print("Login successful. Token acquired.")

print("Submitting YouTube URL to API...")
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
res = requests.post(f"{API_URL}/transcribe/url",
    headers=headers,
    json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
)
if res.status_code != 200:
    print("Failed to submit task:", res.text)
    exit(1)

task_id = res.json()["task_id"]
print(f"Task submitted successfully! Task ID: {task_id}")

print("Polling status...")
for i in range(60): # wait up to 5 mins
    res = requests.get(f"{API_URL}/status/{task_id}", headers=headers)
    if res.status_code == 200:
        data = res.json()
        print(f"Status: {data['status']}, Step: {data.get('step')}")
        if data["status"] == "completed":
            print("Transcription succeeded!")
            break
        elif data["status"] == "failed":
            print(f"Transcription failed: {data.get('error')}")
            break
    time.sleep(5)

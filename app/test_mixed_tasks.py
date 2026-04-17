import asyncio
import httpx
import time
import uuid

API_BASE = "http://localhost:8002"

async def test_mixed_load():
    print("====== STARTING MIXED CONCURRENCY LOAD TEST ======")
    async with httpx.AsyncClient(timeout=180.0) as client:
        # Register 8 users
        users = []
        for i in range(8):
            email = f"loadtest_{uuid.uuid4().hex[:8]}@example.com"
            reg_res = await client.post(f"{API_BASE}/auth/register", json={
                "email": email, "password": 'REDACTED_PRIVATE_CREDENTIAL', "full_name": f"User {i}",
                "birthdate": "2000-01-01", "gender": "male"
            })
            if reg_res.status_code != 200:
                print(f"Registration failed: {reg_res.text}")
                continue
            token = reg_res.json()["access_token"]
            users.append({"token": token, "email": email})
        
        print("Successfully authenticated 8 users")

        tasks = []
        start_time = time.time()

        for idx, user in enumerate(users):
            headers = {"Authorization": f"Bearer {user['token']}"}
            
            if idx < 4:
                # User 1-4: Summarizing
                # Instead of a real summary, we hit process_transcript with fake data.
                # It will hit the service and Ollama will process the fake transcript.
                payload = {
                    "transcript": "Hello this is a fake transcript to keep ollama busy.",
                    "action": "summarise"
                }
                async def run_summary(user_idx=idx, h=headers, p=payload):
                    t0 = time.time()
                    print(f"[User {user_idx+1}] Starting Summary request...")
                    res = await client.post(f"{API_BASE}/transcribe/process", json=p, headers=h)
                    t1 = time.time()
                    print(f"[User {user_idx+1}] Summary finished in {t1-t0:.2f}s | Status: {res.status_code}")
                
                tasks.append(asyncio.create_task(run_summary()))
            else:
                # User 5-8: Transcribing a video URL
                payload = {
                    "video_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw"
                }
                async def run_transcribe(user_idx=idx, h=headers, p=payload):
                    t0 = time.time()
                    print(f"[User {user_idx+1}] Starting Transcribe URL request...")
                    res = await client.post(f"{API_BASE}/transcribe/url", json=p, headers=h)
                    t1 = time.time()
                    print(f"[User {user_idx+1}] Transcribe API returned in {t1-t0:.2f}s | Status: {res.status_code}")
                
                # Delay the transcribers by 1 second so they start exactly while summarizers are actively blocking
                async def delayed_transcribe():
                    await asyncio.sleep(1.0)
                    await run_transcribe()
                
                tasks.append(asyncio.create_task(delayed_transcribe()))
        
        await asyncio.gather(*tasks)
        print(f"====== ALL TASKS FINISHED IN {time.time()-start_time:.2f}s ======")

if __name__ == "__main__":
    asyncio.run(test_mixed_load())

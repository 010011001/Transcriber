import asyncio
import httpx
import uuid
import time
import os
from typing import List, Dict

API_BASE = "http://localhost:8002"

TEST_VIDEOS = [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/watch?v=Ye8mB6VsUHw",
    "https://www.youtube.com/watch?v=tPEE9ZwTmy0",
    "https://www.youtube.com/watch?v=1A_CGyKeGzM",
    "https://www.youtube.com/watch?v=q6EoRBvdVPQ",
    "https://www.youtube.com/watch?v=VlOxlSOr3_M",
    "https://www.youtube.com/watch?v=kJQP7kiw5Fk",
    "https://www.youtube.com/watch?v=9bZkp7q19f0",
    "https://www.youtube.com/watch?v=3JWTaaS7LdU"
]

def get_memory_usage() -> float:
    return 0.0

async def create_user_and_transcribe(client: httpx.AsyncClient, index: int, video_url: str) -> Dict:
    unique_id = str(uuid.uuid4())[:8]
    email = f"stressuser_{index}_{unique_id}@example.com"
    password = 'REDACTED_PRIVATE_CREDENTIAL'
    
    start_time = time.time()
    errors = []
    
    try:
        reg_res = await client.post(f"{API_BASE}/auth/register", json={
            "email": email,
            "password": password,
            "full_name": f"Stress {index}",
            "birthdate": "2000-01-01",
            "gender": "other"
        })
        if reg_res.status_code != 200:
            return {"index": index, "status": "failed", "error": f"registration_{reg_res.status_code}", "duration": 0}
            
        token = reg_res.json().get("access_token")
        headers = {"Authorization": f"Bearer {token}"}
        
        # Wait 3 seconds to ensure Postgres trigger creates the profile
        await asyncio.sleep(3.0)
        
        submit_res = await client.post(
            f"{API_BASE}/transcribe/url",
            json={"video_url": video_url},
            headers=headers
        )
        
        if submit_res.status_code != 200:
            return {"index": index, "status": "failed", "error": f"submission_{submit_res.status_code}", "duration": 0}
            
        task_id = submit_res.json()["task_id"]
        
        # Poll until completed
        poll_start = time.time()
        max_time = 300 # 5 mins
        peak_mem = get_memory_usage()
        
        while time.time() - poll_start < max_time:
            current_mem = get_memory_usage()
            if current_mem > peak_mem:
                peak_mem = current_mem
                
            status_res = await client.get(f"{API_BASE}/status/{task_id}", headers=headers)
            
            if status_res.status_code == 200:
                data = status_res.json()
                status = data.get("status")
                
                if status == "completed":
                    duration = time.time() - start_time
                    return {"index": index, "status": "completed", "duration": duration, "peak_mem": peak_mem}
                elif status == "failed":
                    error_msg = data.get("error", "unknown")
                    return {"index": index, "status": "failed", "error": f"task_failed_{error_msg}", "duration": time.time() - start_time}
            elif status_res.status_code == 500:
                return {"index": index, "status": "failed", "error": "status_500", "duration": time.time() - start_time}
            
            await asyncio.sleep(3)
            
        return {"index": index, "status": "failed", "error": "timeout", "duration": max_time}
        
    except httpx.ReadTimeout:
         return {"index": index, "status": "failed", "error": "read_timeout", "duration": time.time() - start_time}
    except Exception as e:
        return {"index": index, "status": "failed", "error": str(e), "duration": time.time() - start_time}

def percentile(data, percent):
    if not data: return 0.0
    k = (len(data) - 1) * percent
    f = int(k)
    c = f + 1
    if f == c: return data[int(k)]
    d0 = data[f] * (c - k)
    if c < len(data):
        d1 = data[c] * (k - f)
        return d0 + d1
    return d0

async def run_stress_test():
    total_users = 4
    tasks_per_user = 5
    total_tasks = total_users * tasks_per_user
    
    async with httpx.AsyncClient(timeout=45.0) as client:
        print(f"====== STARTING STRESS TEST: {total_tasks} CONCURRENT TRANSCRIBES ======")
        print(f"====== (Using {total_users} Users, {tasks_per_user} requests each to test Redis locking and avoid Auth limits) ======")
        
        # Pre-register users to get tokens
        user_tokens = []
        for i in range(total_users):
            unique_id = str(uuid.uuid4())[:8]
            email = f"stressuser_{i}_{unique_id}@example.com"
            password = 'REDACTED_PRIVATE_CREDENTIAL'
            reg_res = await client.post(f"{API_BASE}/auth/register", json={
                "email": email, "password": password, "full_name": f"Stress {i}",
                "birthdate": "2000-01-01", "gender": "other"
            })
            if reg_res.status_code == 200:
                user_tokens.append(reg_res.json().get("access_token"))
            else:
                print(f"Failed to register user {i}: {reg_res.text}")
                
        # Registration now blocks until profile is confirmed; no extra wait needed.
                
        # Submit tasks concurrently
        async def submit_task(index: int, token: str, video_url: str):
            start_time = time.time()
            headers = {"Authorization": f"Bearer {token}"}
            try:
                submit_res = await client.post(
                    f"{API_BASE}/transcribe/url",
                    json={"video_url": video_url},
                    headers=headers
                )
                if submit_res.status_code not in (200, 201):
                    sc = submit_res.status_code
                    label = f"submission_{sc}"
                    print(f"Error {sc}: {submit_res.text}")
                    return {"index": index, "status": "failed", "error": label, "duration": 0}
                    
                task_id = submit_res.json()["task_id"]
                
                # Poll until completed
                poll_start = time.time()
                max_time = 300
                peak_mem = get_memory_usage()
                
                while time.time() - poll_start < max_time:
                    status_res = await client.get(f"{API_BASE}/status/{task_id}", headers=headers)
                    if status_res.status_code == 200:
                        data = status_res.json()
                        status = data.get("status")
                        if status == "completed":
                            duration = time.time() - start_time
                            return {"index": index, "status": "completed", "duration": duration, "peak_mem": peak_mem}
                        elif status == "failed":
                            error_msg = data.get("error", "unknown")
                            return {"index": index, "status": "failed", "error": f"task_failed_{error_msg}", "duration": time.time() - start_time}
                    elif status_res.status_code == 500:
                        return {"index": index, "status": "failed", "error": "status_500", "duration": time.time() - start_time}
                    
                    await asyncio.sleep(3)
                    
                return {"index": index, "status": "failed", "error": "timeout", "duration": max_time}
            except httpx.ReadTimeout:
                 return {"index": index, "status": "failed", "error": "read_timeout", "duration": time.time() - start_time}
            except Exception as e:
                return {"index": index, "status": "failed", "error": str(e), "duration": time.time() - start_time}

        tasks = []
        task_idx = 0
        for i, token in enumerate(user_tokens):
            for j in range(tasks_per_user):
                video_url = TEST_VIDEOS[task_idx % len(TEST_VIDEOS)]
                tasks.append(submit_task(task_idx, token, video_url))
                task_idx += 1
                
        test_start = time.time()
        results = await asyncio.gather(*tasks)
        test_end = time.time()
        
        successes = [r for r in results if r["status"] == "completed"]
        failures = [r for r in results if r["status"] == "failed"]
        durations = sorted([r["duration"] for r in successes])
        
        print("\n\nSTRESS TEST RESULTS — 20 Concurrent Transcriptions")
        print(f"Success Rate  : {len(successes)}/{total_tasks} ({len(successes)/total_tasks*100:.0f}%)")
        
        if durations:
            avg_dur = sum(durations)/len(durations)
            print(f"Avg Duration  : {avg_dur:.1f}s")
            print(f"P50 Duration  : {percentile(durations, 0.50):.1f}s")
            print(f"P95 Duration  : {percentile(durations, 0.95):.1f}s")
            print(f"P99 Duration  : {percentile(durations, 0.99):.1f}s")
        else:
            print("Avg Duration  : N/A")
            print("P95 Duration  : N/A")
            print("P99 Duration  : N/A")
            
        print(f"Errors        : {len(failures)} total\n")
        
        if failures:
            from collections import Counter
            error_counts = Counter([f.get("error", "unknown") for f in failures])
            for err, count in error_counts.items():
                print(f"{err}: {count} occurrences")
        
        throughput = len(successes) / (test_end - test_start) if test_end - test_start > 0 else 0
        print(f"\nThroughput    : {throughput:.2f} jobs/sec")
        
        bottlenecks = []
        if any("429" in str(r.get("error")) for r in failures):
            bottlenecks.append("Groq Rate Limit")
        if any("503" in str(r.get("error")) for r in failures):
            bottlenecks.append("Celery Queue Full")
        if any("read_timeout" in str(r.get("error")) for r in failures):
            bottlenecks.append("FastAPI Event Loop Blocked")
            
        print(f"Bottleneck    : {', '.join(bottlenecks) if bottlenecks else 'None detected'}")

if __name__ == "__main__":
    asyncio.run(run_stress_test())

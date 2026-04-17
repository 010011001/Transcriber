import asyncio
import httpx
import uuid
import time
from typing import List, Dict

API_BASE = "http://localhost:8002"

# 8 Short YouTube videos for fast testing
TEST_VIDEOS = [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw", # Me at the zoo
    "https://www.youtube.com/watch?v=Ye8mB6VsUHw", # Short meme
    "https://www.youtube.com/watch?v=tPEE9ZwTmy0", # Short clip
    "https://www.youtube.com/watch?v=1A_CGyKeGzM",
    "https://www.youtube.com/watch?v=q6EoRBvdVPQ",
    "https://www.youtube.com/watch?v=VlOxlSOr3_M",
    "https://www.youtube.com/watch?v=kJQP7kiw5Fk"
]

async def create_user_and_transcribe(client: httpx.AsyncClient, index: int, video_url: str) -> Dict:
    unique_id = str(uuid.uuid4())[:8]
    email = f"testuser_{index}_{unique_id}@example.com"
    password = 'REDACTED_PRIVATE_CREDENTIAL'
    
    print(f"[User {index}] Registering account: {email}")
    
    # 1. Register User
    try:
        reg_res = await client.post(f"{API_BASE}/auth/register", json={
            "email": email,
            "password": password,
            "full_name": f"Tester {index}",
            "birthdate": "2000-01-01",
            "gender": "male"
        })
        if reg_res.status_code != 200:
            print(f"[User {index}] Registration failed: {reg_res.text}")
            return {"index": index, "status": "failed", "error": "registration"}
            
        auth_data = reg_res.json()
        token = auth_data.get("access_token")
        
        headers = {"Authorization": f"Bearer {token}"}
        
        # 2. Submit Transcription Task
        print(f"[User {index}] Submitting video to transcriber: {video_url}")
        
        # Wait a moment to ensure user propagation in Supabase
        await asyncio.sleep(1)
        
        submit_res = await client.post(
            f"{API_BASE}/transcribe/url",
            json={"video_url": video_url},
            headers=headers
        )
        
        if submit_res.status_code != 200:
            print(f"[User {index}] Submission failed: {submit_res.text}")
            return {"index": index, "status": "failed", "error": "submission"}
            
        task_data = submit_res.json()
        task_id = task_data["task_id"]
        print(f"[User {index}] Task accepted by Celery! ID: {task_id}")
        
        # 3. Poll until completed
        start_time = time.time()
        max_time = 180 # 3 minutes max wait per task
        
        while time.time() - start_time < max_time:
            status_res = await client.get(f"{API_BASE}/status/{task_id}", headers=headers)
            
            if status_res.status_code == 200:
                data = status_res.json()
                status = data.get("status")
                
                if status == "completed":
                    duration = time.time() - start_time
                    print(f"✅ [User {index}] Transcription Finished in {duration:.1f}s!! Extracted {len(data.get('transcript', ''))} chars.")
                    return {"index": index, "status": "completed"}
                elif status == "failed":
                    print(f"❌ [User {index}] Transcription Failed. Task internal error.")
                    return {"index": index, "status": "failed", "error": "task_failed"}
            
            # Poll every 5 seconds
            await asyncio.sleep(5)
            
        print(f"⏳ [User {index}] Timed out after {max_time} seconds waiting for worker.")
        return {"index": index, "status": "failed", "error": "timeout"}
        
    except Exception as e:
        print(f"[User {index}] Unexpected connection error: {e}")
        return {"index": index, "status": "failed", "error": "exception"}


async def run_load_test():
    async with httpx.AsyncClient(timeout=30.0) as client:
        print("====== STARTING LOAD TEST: 8 CONCURRENT USERS ======")
        
        # Create an array of task futures bounding create_user_and_transcribe
        tasks = []
        for i in range(8):
            # Select video url modularly just in case
            video_url = TEST_VIDEOS[i % len(TEST_VIDEOS)]
            # offset start times very slightly so we don't bombard the register endpoint at the exact ms
            tasks.append(create_user_and_transcribe(client, i+1, video_url))
            
        print("Firing concurrent API requests now...")
        
        results = await asyncio.gather(*tasks)
        
        success_count = sum(1 for r in results if r["status"] == "completed")
        print("\n" + "="*50)
        print(f"LOAD TEST COMPLETE: {success_count}/8 Tasks Successfully Handled Concurrently")
        print("="*50)

if __name__ == "__main__":
    asyncio.run(run_load_test())

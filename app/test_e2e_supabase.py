import asyncio
import httpx
import json
import time

API_BASE = "http://localhost:8002"

async def main():
    print("🚀 Triggering End-to-End Transcription Test")
    
    # Using the user_id that appeared in the logs: f6ec5a5c-c9cd-4e1a-ad68-40688760a2c1
    test_user_id = "f6ec5a5c-c9cd-4e1a-ad68-40688760a2c1"
    
    # 1. Trigger the transcription via API
    # Since we can't easily mock auth middleware externally, we'll hit the /api/transcribe/url route 
    # but we will just pass a hardcoded user ID logic directly to the celery task to test the worker.
    
    print("\n[1] Submitting task directly to Celery to trace Worker logic execution...")
    
    from app.celery_app import celery_app
    from app.worker.tasks import process_url_task
    import uuid
    
    task_id = str(uuid.uuid4())
    video_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ" # Short track
    
    print(f"    Task ID generated: {task_id}")
    print(f"    Target URL: {video_url}")
    
    # Actually trigger celery worker
    result = process_url_task.delay(
        task_id, 
        video_url, 
        "Test Source E2E", 
        "127.0.0.1", 
        test_user_id
    )
    print(f"    Sent to worker pool (Celery Task ID: {result.id})")
    
    # 2. Poll Supabase directly to wait for the write to finish
    print("\n[2] Polling Supabase for the completed write...")
    
    from app.services.supabase_client import get_supabase_client
    sb = get_supabase_client()
    
    max_retries = 30
    found = False
    
    for i in range(max_retries):
        print(f"    [Try {i+1}/{max_retries}] Checking Supabase table 'transcriptions' for task {task_id}...")
        
        res = sb.table("transcriptions").select("*").eq("id", task_id).execute()
        
        if res.data and len(res.data) > 0:
            row = res.data[0]
            print("\n✅ SUCCESS! Data successfully written to Supabase!")
            print(f"    Title: {row.get('title')}")
            print(f"    Status: {row.get('status')}")
            print(f"    Duration: {row.get('duration_seconds')} seconds")
            print(f"    Transcribed text length: {len(row.get('transcript', ''))} characters")
            found = True
            break
            
        time.sleep(2)
        
    if not found:
        print("\n❌ FAILED. The task never appeared in Supabase within 60 seconds.")

if __name__ == "__main__":
    asyncio.run(main())

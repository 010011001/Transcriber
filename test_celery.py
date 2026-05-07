import os
import sys

# Add /mnt/external/Projects/Transcriber/app to python path
sys.path.insert(0, "/mnt/external/Projects/Transcriber")

from app.celery_app import celery_app
import time
import uuid

task_id = str(uuid.uuid4())
video_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
canonical_id = "dQw4w9WgXcQ"
source_name = "Rick Astley"
client_ip = "127.0.0.1"
user_id = "4f93bc93-3229-441c-80d5-352a5e84761c"

print(f"Triggering Celery task for URL: {video_url} with task_id: {task_id}")

res = celery_app.send_task(
    "app.worker.tasks.ProcessURLTranscriptionTask",
    args=[task_id, video_url, canonical_id, source_name, client_ip, user_id],
    task_id=task_id
)

print(f"Task dispatched. Celery ID: {res.id}")

import redis
redis_client = redis.Redis(host='redis', port=6379, db=0)

print("Polling redis for status...")
for i in range(60):
    status_data = redis_client.hgetall(f"task:{task_id}")
    if status_data:
        status = status_data.get(b"status", b"").decode("utf-8")
        step = status_data.get(b"step", b"").decode("utf-8")
        error = status_data.get(b"error", b"").decode("utf-8")
        print(f"Status: {status}, Step: {step}, Error: {error}")
        if status in ("completed", "failed"):
            break
    time.sleep(5)

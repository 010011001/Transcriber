import sys
import os
sys.path.append("/mnt/external/Projects/Transcriber/backend")
# Wait, backend folder doesn't exist. It's /mnt/external/Projects/Transcriber
sys.path.append("/mnt/external/Projects/Transcriber")

from app.services.supabase_client import get_supabase_client

try:
    client = get_supabase_client()
    res = client.table("transcriptions").select("duration_seconds", count="exact").limit(1).execute()
    print("Transcriptions ok", res)
except Exception as e:
    print("Error:", e)


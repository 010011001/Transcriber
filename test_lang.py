import sys
import asyncio
from app.services.synthesis_service import detect_transcript_language
from app.services.supabase_client import get_supabase_client

client = get_supabase_client()
res = client.table("transcriptions").select("id, task_id, transcript, source_language").is_("source_language", "null").limit(5).execute()

if not res.data:
    print("No transcriptions with null source_language found.")
    sys.exit(0)

for row in res.data:
    if row.get("transcript"):
        print(f"Testing transcript: {row['task_id']}")
        try:
            result = detect_transcript_language(row["transcript"])
            print("Detection result:", result)
        except Exception as e:
            print("Error:", e)
        break

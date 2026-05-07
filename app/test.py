import sys
sys.path.append("/app")
from app.services.supabase_client import get_supabase_client
try:
    client = get_supabase_client()
    res = client.table("transcriptions").select("*").ilike("title", "%Sino Ba Ang Utak%").execute()
    if res.data:
        t = res.data[0]
        print(f"Found transcription: ID={t.get('id')}, TaskID={t.get('task_id')}")
        try:
            upsert_res = client.table("transcript_translations").upsert({
                "transcription_id": t.get("id"),
                "source_language": t.get("source_language", "Unknown"),
                "source_language_code": t.get("source_language_code", "??"),
                "translated_text": "Test translation"
            }, on_conflict="transcription_id").execute()
            print("Upsert result:", upsert_res)
        except Exception as e:
            print("Upsert failed:", e)
    else:
        print("Transcription not found.")
except Exception as e:
    print("Error:", e)

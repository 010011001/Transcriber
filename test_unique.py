import sys
from app.services.supabase_client import get_supabase_client
try:
    client = get_supabase_client()
    # Try inserting two records with the same transcription_id
    res1 = client.table("transcript_translations").insert({
        "transcription_id": "test-id-1234",
        "source_language": "Test",
        "source_language_code": "ts",
        "translated_text": "Text 1",
    }).execute()
    print("Insert 1:", res1)
    
    res2 = client.table("transcript_translations").insert({
        "transcription_id": "test-id-1234",
        "source_language": "Test",
        "source_language_code": "ts",
        "translated_text": "Text 2",
    }).execute()
    print("Insert 2:", res2)
except Exception as e:
    print("Error:", e)

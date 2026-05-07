import sys
from app.services.supabase_client import get_supabase_client
try:
    client = get_supabase_client()
    res = client.table("transcript_translations").select("*").limit(5).execute()
    print("Table data:", res)
except Exception as e:
    print("Error:", e)

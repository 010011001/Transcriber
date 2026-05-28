import sys
sys.path.insert(0, "/mnt/external/Projects/Transcriber")
from dotenv import load_dotenv
load_dotenv()

from app.services.supabase_client import get_supabase_client

client = get_supabase_client()
res = client.table("profiles").select("*").limit(1).execute()
print("--- Schema of profiles (from first row) ---")
if res.data:
    for k, v in res.data[0].items():
        print(f"{k}: {type(v).__name__} = {v}")
else:
    print("No rows found in profiles table.")

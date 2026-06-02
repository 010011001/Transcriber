import asyncio
from app.services.supabase_client import get_supabase_client

client = get_supabase_client()
for table in ["generated_outputs", "user_card_preferences", "user_card_seen_versions", "user_paid_translations"]:
    try:
        res = client.table(table).select("*").limit(1).execute()
        if res.data:
            print(f"{table} columns: {list(res.data[0].keys())}")
        else:
            print(f"{table} is empty, can't infer schema.")
    except Exception as e:
        print(f"Error checking {table}: {e}")

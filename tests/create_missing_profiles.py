import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.supabase_client import get_supabase_client

ACCOUNTS = [
    {"tier": "Free", "email": "qa_free@soundinked-test.com", "id": "479eaa0c-4388-4019-a8fe-2e041e967d7f", "name": "Free User"},
    {"tier": "Free Trial", "email": "qa_freetrial@soundinked-test.com", "id": "7ccaab48-f27d-4efc-a77c-372f5f0b777a", "name": "Free Trial User"},
    {"tier": "Basic", "email": "qa_basic@soundinked-test.com", "id": "bc128371-a1c5-4939-a2ac-15f58f929b6f", "name": "Basic User"},
    {"tier": "Pro", "email": "reymark.fallorina@gmail.com", "id": "4f93bc93-3229-441c-80d5-352a5e84761c", "name": "Pro User"}
]

def main():
    client = get_supabase_client()
    for acc in ACCOUNTS:
        print(f"Checking/Inserting profile for {acc['email']} ({acc['id']})...")
        # Check if profile exists
        res = client.from_("profiles").select("*").eq("id", acc["id"]).execute()
        if not res.data:
            print("  Profile missing! Inserting...")
            insert_data = {
                "id": acc["id"],
                "email": acc["email"],
                "full_name": acc["name"],
                "subscription_tier": acc["tier"].lower().replace(" ", "_"),
                "free_credits": 500.0,
                "basic_credits": 500.0,
                "pro_credits": 500.0
            }
            res_insert = client.from_("profiles").insert(insert_data).execute()
            print("  Insert response:", res_insert.data)
        else:
            print("  Profile exists. Updating credits...")
            update_data = {
                "free_credits": 500.0,
                "basic_credits": 500.0,
                "pro_credits": 500.0
            }
            res_update = client.from_("profiles").update(update_data).eq("id", acc["id"]).execute()
            print("  Update response:", res_update.data)

if __name__ == "__main__":
    main()

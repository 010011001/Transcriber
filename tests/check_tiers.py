from supabase import create_client
import os

env = {}
with open(".env", "r") as f:
    for line in f:
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.strip().split("=", 1)
            env[k.strip()] = v.strip().strip("'").strip('"')

supabase = create_client(env["SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"])

emails = [
    "qa_free@soundinked-test.com",
    "qa_freetrial@soundinked-test.com",
    "qa_basic@soundinked-test.com"
]

for email in emails:
    res = supabase.table("profiles").select("email, subscription_tier").eq("email", email).execute()
    print(res.data)

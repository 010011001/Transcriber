from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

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
    _test_environ['SOUNDINK_TEST_FREE_EMAIL'],
    _test_environ['SOUNDINK_TEST_BASIC_EMAIL'],
    _test_environ['SOUNDINK_TEST_TRIAL_EMAIL']
]

for email in emails:
    res = supabase.table("profiles").select("email, subscription_tier").eq("email", email).execute()
    print(res.data)

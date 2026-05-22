import requests
import jwt
from datetime import datetime, timedelta, timezone

user_id = '4f93bc93-3229-441c-80d5-352a5e84761c'
payload = {
    "sub": user_id,
    "role": "authenticated",
    "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())
}
# Try with a valid token from Supabase if we can get one, or just hit the route

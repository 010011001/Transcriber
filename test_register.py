import os
import requests
import uuid
import pg8000.native
from dotenv import load_dotenv

load_dotenv()

API_URL = "http://localhost:8002"
email = f"test_{uuid.uuid4().hex[:8]}@example.com"
password = 'REDACTED_PRIVATE_CREDENTIAL'

print(f"Registering new user {email}...")
res = requests.post(f"{API_URL}/auth/register", json={
    "email": email,
    "password": password,
    "full_name": "Test User",
    "birthdate": "2000-01-01",
    "gender": "male"
})

if res.status_code != 200:
    print("Registration failed:", res.text)
else:
    print("Registration OK.")
    
DB_URL = os.getenv("SUPABASE_DB_URL")
DB_URL = DB_URL.replace("postgresql://", "")
user_pass, host_port_db = DB_URL.split("@")
user, password = user_pass.split(":")
host_port, dbname = host_port_db.split("/")
host, port = host_port.split(":")

con = pg8000.native.Connection(
    user=user,
    password=password,
    host=host,
    port=int(port),
    database=dbname,
    timeout=10
)

print("\nVerifying DB...")
rows = con.run("SELECT email, terms_accepted_at FROM profiles ORDER BY created_at DESC LIMIT 1;")
for row in rows:
    print(row)

con.close()

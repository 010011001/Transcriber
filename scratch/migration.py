import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

db_url = os.getenv("SUPABASE_DB_URL")
if not db_url:
    print("Error: SUPABASE_DB_URL is not set.")
    exit(1)

print(f"Connecting to database...")
conn = psycopg2.connect(db_url)
try:
    with conn.cursor() as cur:
        # Add welcome_email_sent column
        print("Adding welcome_email_sent column to profiles table...")
        cur.execute("ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS welcome_email_sent BOOLEAN DEFAULT FALSE;")
        conn.commit()
        print("Column added successfully or already existed.")
except Exception as e:
    conn.rollback()
    print(f"Error executing migration: {e}")
    exit(1)
finally:
    conn.close()

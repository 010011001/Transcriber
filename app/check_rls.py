import psycopg2
import os

db_url = os.environ.get("SUPABASE_DB_URL")
if not db_url:
    print("No DB URL")
    exit()

try:
    conn = psycopg2.connect(db_url)
    cur = conn.cursor()
    cur.execute("SELECT polname, polcmd, polroles, polqual, polwithcheck FROM pg_policy WHERE polrelid = 'public.transcript_translations'::regclass;")
    rows = cur.fetchall()
    print("Policies on transcript_translations:")
    for r in rows:
        print(f"Name: {r[0]}, Cmd: {r[1]}, Roles: {r[2]}, Qual: {r[3]}, WithCheck: {r[4]}")
except Exception as e:
    print("Error:", e)

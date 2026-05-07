import os
import pg8000.native
from dotenv import load_dotenv

load_dotenv()

DB_URL = os.getenv("SUPABASE_DB_URL")
if not DB_URL:
    print("SUPABASE_DB_URL not found")
    exit(1)

DB_URL = DB_URL.replace("postgresql://", "")
user_pass, host_port_db = DB_URL.split("@")
user, password = user_pass.split(":")
host_port, dbname = host_port_db.split("/")
host, port = host_port.split(":")

print(f"Connecting to {host}:{port}...")

try:
    con = pg8000.native.Connection(
        user=user,
        password=password,
        host=host,
        port=int(port),
        database=dbname,
        timeout=15
    )
    
    print("Running migration...")
    
    con.run("""
    ALTER TABLE transcriptions
    ADD COLUMN IF NOT EXISTS source_language TEXT,
    ADD COLUMN IF NOT EXISTS source_language_code TEXT;
    """)
    
    con.run("""
    CREATE TABLE IF NOT EXISTS transcript_translations (
      id                UUID DEFAULT gen_random_uuid() PRIMARY KEY,
      transcription_id  UUID NOT NULL,
      source_language   TEXT NOT NULL,
      source_language_code TEXT NOT NULL,
      translated_text   TEXT NOT NULL,
      created_at        TIMESTAMPTZ DEFAULT now(),
      UNIQUE (transcription_id)
    );
    """)
    
    con.run("""
    CREATE INDEX IF NOT EXISTS idx_transcript_translations_lookup
    ON transcript_translations (transcription_id);
    """)
    
    print("Migration complete. Verifying...")
    
    cols1 = con.run("""
    SELECT column_name, data_type
    FROM information_schema.columns
    WHERE table_name = 'transcriptions'
    AND column_name IN ('source_language', 'source_language_code');
    """)
    print("\ntranscriptions table new columns:")
    for row in cols1:
        print(row)
        
    cols2 = con.run("""
    SELECT column_name, data_type
    FROM information_schema.columns
    WHERE table_name = 'transcript_translations'
    ORDER BY ordinal_position;
    """)
    print("\ntranscript_translations table columns:")
    for row in cols2:
        print(row)

    con.close()
except Exception as e:
    print("Error:", e)

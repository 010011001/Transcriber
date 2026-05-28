import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

db_url = os.getenv("SUPABASE_DB_URL")
conn = psycopg2.connect(db_url)
try:
    with conn.cursor() as cur:
        # Check all foreign keys
        cur.execute("""
            SELECT
                tc.constraint_name,
                tc.table_name AS source_table,
                ccu.table_name AS target_table,
                rc.delete_rule
            FROM 
                information_schema.table_constraints AS tc 
                JOIN information_schema.referential_constraints AS rc
                  ON tc.constraint_name = rc.constraint_name
                  AND tc.table_schema = rc.constraint_schema
                JOIN information_schema.constraint_column_usage AS ccu
                  ON ccu.constraint_name = tc.constraint_name
                  AND ccu.table_schema = tc.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
            ORDER BY target_table, source_table;
        """)
        for row in cur.fetchall():
            print(f"FK: {row[0]} | Source: {row[1]} -> Target: {row[2]} | Delete Rule: {row[3]}")
finally:
    conn.close()

import psycopg2
import sys

def main():
    try:
        conn = psycopg2.connect("postgres://postgres.rlmvwqbnmqlqojdxrpzr:fallorina_0000@aws-1-ap-southeast-2.pooler.supabase.com:5432/postgres")
        cur = conn.cursor()
        
        # Check url_cache
        cur.execute("SELECT source_url, hit_count FROM public.url_cache WHERE source_url = 'jNQXAC9IVRw';")
        cache_row = cur.fetchone()
        if cache_row:
            print(f"URL Cache found: ID={cache_row[0]}, hit_count={cache_row[1]}")
        else:
            print("No url_cache entry found for jNQXAC9IVRw")
            
        # Check transcriptions
        cur.execute("SELECT task_id, from_cache FROM public.transcriptions WHERE source_url LIKE '%jNQXAC9IVRw%' ORDER BY created_at DESC LIMIT 2;")
        rows = cur.fetchall()
        for i, row in enumerate(rows):
            print(f"Transcription {i+1}: task_id={row[0]}, from_cache={row[1]}")
            
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()

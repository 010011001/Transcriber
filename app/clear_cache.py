import psycopg2
import sys

def main():
    try:
        conn = psycopg2.connect("postgres://postgres.rlmvwqbnmqlqojdxrpzr:fallorina_0000@aws-1-ap-southeast-2.pooler.supabase.com:5432/postgres")
        conn.autocommit = True
        cur = conn.cursor()
        
        # Clear specific video
        video_id = 'dQw4w9WgXcQ'
        
        cur.execute("DELETE FROM public.url_cache WHERE source_url = %s;", (video_id,))
        cur.execute("DELETE FROM public.transcriptions WHERE source_url LIKE %s;", (f"%{video_id}%",))
        
        print(f"Successfully cleared cache and transcriptions for {video_id}.")
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()

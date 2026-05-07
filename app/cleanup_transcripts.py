"""One-time script to clean raw JSON segments from existing transcriptions."""
import sys
import os
sys.path.insert(0, "/app")

from app.services.supabase_client import get_supabase_client
from app.services.transcript_stitcher import segments_to_plain_text

client = get_supabase_client()

# Fetch all transcriptions
print("Fetching transcriptions...")
response = client.table("transcriptions").select("id, transcript").execute()
records = response.data or []
print(f"Found {len(records)} records in transcriptions")

fixed = 0
skipped = 0

for record in records:
    raw = record.get("transcript", "") or ""
    if not raw.strip().startswith("["):
        skipped += 1
        continue
    clean = segments_to_plain_text(raw)
    if clean and clean != raw:
        client.table("transcriptions").update(
            {"transcript": clean}
        ).eq("id", record["id"]).execute()
        fixed += 1
        print(f"Fixed record {record['id'][:8]}...")

print(f"\nTranscriptions Done. Fixed: {fixed}, Skipped (already clean): {skipped}")

print("\nFetching url_cache...")
response = client.table("url_cache").select("id, transcript").execute()
records = response.data or []
print(f"Found {len(records)} records in url_cache")

fixed_cache = 0
skipped_cache = 0

for record in records:
    raw = record.get("transcript", "") or ""
    if not raw.strip().startswith("["):
        skipped_cache += 1
        continue
    clean = segments_to_plain_text(raw)
    if clean and clean != raw:
        client.table("url_cache").update(
            {"transcript": clean}
        ).eq("id", record["id"]).execute()
        fixed_cache += 1
        print(f"Fixed url_cache record {record['id'][:8]}...")

print(f"\nurl_cache Done. Fixed: {fixed_cache}, Skipped (already clean): {skipped_cache}")

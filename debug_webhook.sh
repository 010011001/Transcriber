# Step 1
echo "=== STEP 1: lines 400-450 ==="
sed -n '400,450p' app/worker/tasks.py
echo "=== URL TASK: lines 690-730 ==="
sed -n '690,730p' app/worker/tasks.py
echo "==="

# Step 2
echo "=== STEP 2: Trigger transcription ==="
export API_KEY="YOUR_API_KEY"
curl -s -X POST https://api.soundinked.com/api/v1/transcribe/url \
  -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}' \
  | python3 -m json.tool
echo "==="

# Step 3
echo "=== STEP 3: Check worker logs ==="
docker compose logs --tail=60 worker
echo "==="

# Step 4
echo "=== STEP 4: Test deliver_webhook directly ==="
docker exec transcriber_api python3 -c "
from app.services.webhook_service import deliver_webhook
from app.services.supabase_client import get_supabase_client

# Get your user_id
sb = get_supabase_client()
result = sb.table('profiles').select('id,email,webhook_url').eq('email', 'REDACTED_PRIVATE_CREDENTIAL').execute()
user = result.data[0]
print('user_id:', user['id'])
print('webhook_url:', user.get('webhook_url'))

# Call deliver_webhook directly
try:
    deliver_webhook(
        user_id=user['id'],
        event='transcription.completed',
        payload={
            'task_id': 'test-123',
            'source_name': 'Test Video',
            'transcript': 'Hello world',
            'duration_seconds': 30,
        }
    )
    print('deliver_webhook called without exception')
except Exception as e:
    print('deliver_webhook RAISED:', type(e).__name__, str(e))
"

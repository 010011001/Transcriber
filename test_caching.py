import requests

API_URL = "http://localhost:8000/api"
PRO_USER_ID = "4f93bc93-3229-441c-80d5-352a5e84761c" # the owner
FREE_TRIAL_USER_ID = "df1b7d85-98e2-4788-9aab-e7ebbe84285b"
TASK_ID = "8bbd2927-d870-4a6a-9f99-84486d06875e"

def generate_card(user_id):
    # This matches POST /api/generate/{task_id}/card endpoint
    # wait, we need the exact payload
    # Let's check app.routes.generate.py for the card regeneration endpoint payload
    pass

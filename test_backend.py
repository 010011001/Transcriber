import urllib.request
import urllib.error
import json

try:
    req = urllib.request.Request("http://localhost:8000/auth/login", data=json.dumps({"email": "test_split_credits@test.com", "password": 'REDACTED_PRIVATE_CREDENTIAL'}).encode('utf-8'), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req) as res:
        print("Login status:", res.getcode())
        data = json.loads(res.read().decode())
        token = data.get("access_token")
        
        req2 = urllib.request.Request("http://localhost:8000/auth/me", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req2) as res2:
            print("Me status:", res2.getcode())
except urllib.error.HTTPError as e:
    print("HTTP Error:", e.code, e.read().decode())
except Exception as e:
    print("Error:", str(e))

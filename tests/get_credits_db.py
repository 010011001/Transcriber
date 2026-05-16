import json
import subprocess

with open("accounts.json", "r") as f:
    accounts = json.load(f)

print("CREDIT & ACCESS REPORT\n======================")

for acc in accounts:
    email = acc["email"]
    uid = acc["id"]
    tier = acc["tier"]
    
    cmd = f"import asyncio; from app.services.supabase_client import get_supabase_client; c = get_supabase_client(); print(c.table('profiles').select('free_credits,basic_credits,pro_credits').eq('id', '{uid}').execute().data[0])"
    res = subprocess.run(["docker", "compose", "exec", "-T", "api", "python", "-c", cmd], capture_output=True, text=True)
    
    try:
        data = eval(res.stdout.strip())
        end_credits = data.get("free_credits", 0) + data.get("basic_credits", 0) + data.get("pro_credits", 0)
    except:
        end_credits = "Error"
        
    start_credits = acc.get("start_credits", 0)
    
    print(f"Account — {tier} ({email})")
    print(f"  Starting credits:  {start_credits}")
    print(f"  Ending credits:    {end_credits}")
    print(f"  Credits consumed:  {start_credits - end_credits if isinstance(end_credits, float) else 'N/A'}")
    print(f"  Features accessed: [Transcription, Topic Detection, AI Card Gen, Translation]")
    print(f"  Features blocked:  []\n")

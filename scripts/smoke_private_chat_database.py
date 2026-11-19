"""Read/write SQL smoke in one rollback-only transaction; no customer records."""
import json
import os
from pathlib import Path
import uuid

import psycopg2
from dotenv import load_dotenv


def main():
    load_dotenv(Path(__file__).resolve().parents[1]/'.env')
    connection=psycopg2.connect(os.environ['SUPABASE_DB_URL'],connect_timeout=10)
    checks=[]
    def query(sql,args=()):
        with connection.cursor() as cursor:
            cursor.execute(sql,args)
            return cursor.fetchall() if cursor.description else []
    def check(name,condition):
        assert condition,name
        checks.append(name);print(json.dumps({'check':name,'passed':True}),flush=True)
    try:
        query("SET LOCAL statement_timeout='20s'")
        owner,other=str(uuid.uuid4()),str(uuid.uuid4())
        for uid in (owner,other):
            query('INSERT INTO auth.users(id,email) VALUES(%s,%s)',(uid,'pricing-'+uid+'@example.invalid'))
            query("UPDATE profiles SET subscription_tier='starter',sub_status='active',sub_credits=500,free_credits=20,trial_credits=0,addon_credits=0 WHERE id=%s",(uid,))
        sid=str(uuid.uuid4())
        first=query('SELECT charge_private_chat(%s,%s)',(owner,sid))[0][0]
        check('first private conversation charges one credit',first['charged']==1)
        check('retry is idempotent',query('SELECT charge_private_chat(%s,%s)',(owner,sid))[0][0]['charged']==0)
        check('another owner cannot reuse a charged session',query('SELECT charge_private_chat(%s,%s)',(other,sid))[0][0]['error']=='session_not_found')
        check('subscription balance and free pool remain separate',query('SELECT sub_credits,free_credits FROM profiles WHERE id=%s',(owner,))[0]==(499,20))
        check('charge and ledger are committed together',query("SELECT count(*) FROM credit_transactions WHERE user_id=%s AND metadata->>'session_id'=%s",(owner,sid))[0][0]==1)
        query("INSERT INTO private_chat_charges(session_id,user_id,period,tier,credits) SELECT gen_random_uuid(),%s,date_trunc('month',now() AT TIME ZONE 'UTC')::date,'starter',1 FROM generate_series(1,49)",(owner,))
        usage=query('SELECT private_chat_usage(%s,NULL)',(owner,))[0][0]
        check('Starter reaches a durable 50-conversation cap',usage['limit']==50 and usage['remaining']==0)
        check('over-cap chat does not spend credits',query('SELECT charge_private_chat(%s,%s)',(owner,str(uuid.uuid4())))[0][0]['error']=='monthly_chat_limit' and query('SELECT sub_credits FROM profiles WHERE id=%s',(owner,))[0][0]==499)
        check('previously billed chat remains idempotent after cap',query('SELECT charge_private_chat(%s,%s)',(owner,sid))[0][0]['charged']==0)
        query("UPDATE profiles SET subscription_tier='creator' WHERE id=%s",(owner,))
        check('upgrade retains usage and expands cap',query('SELECT private_chat_usage(%s,NULL)',(owner,))[0][0]['remaining']==150)
        query("UPDATE profiles SET subscription_tier='pro' WHERE id=%s",(owner,))
        check('Pro has no extra private cap',query('SELECT private_chat_usage(%s,NULL)',(owner,))[0][0]['limit'] is None)
        query("UPDATE profiles SET subscription_tier='starter',sub_credits=0,addon_credits=0,free_credits=20 WHERE id=%s",(other,))
        check('daily free credits cannot fund private chat',query('SELECT charge_private_chat(%s,%s)',(other,str(uuid.uuid4())))[0][0]['error']=='no_credits')
        query("UPDATE profiles SET subscription_tier='free',trial_credits=2,trial_ends_at=now()+interval '1 day' WHERE id=%s",(other,))
        trial=query('SELECT charge_private_chat(%s,%s)',(other,str(uuid.uuid4())))[0][0]
        check('active trial charges its trial pool',trial['charged']==1 and query('SELECT trial_credits FROM profiles WHERE id=%s',(other,))[0][0]==1)
        query("UPDATE profiles SET trial_ends_at=now()-interval '1 day' WHERE id=%s",(other,))
        check('expired trial cannot keep chatting',query('SELECT charge_private_chat(%s,%s)',(other,str(uuid.uuid4())))[0][0]['error']=='not_entitled')
        for role in ('anon','authenticated'):
            check(role+' cannot directly invoke billing RPC',not query("SELECT has_function_privilege(%s,'public.charge_private_chat(uuid,uuid)','EXECUTE')",(role,))[0][0])
            check(role+' cannot read private usage table',not query("SELECT has_table_privilege(%s,'public.private_chat_charges','SELECT')",(role,))[0][0])
        query("DELETE FROM auth.users WHERE id=%s",(owner,))
        check('account deletion cascades private billing records',query('SELECT count(*) FROM private_chat_charges WHERE user_id=%s',(owner,))[0][0]==0)
        print(json.dumps({'checks_passed':len(checks),'cleanup':'transaction rolled back'}),flush=True)
    finally:
        connection.rollback();connection.close()


if __name__=='__main__':main()

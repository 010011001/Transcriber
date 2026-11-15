"""Real PostgreSQL library smoke. All synthetic rows roll back, including users.

No customer data, LLM, credits, appointments, email or webhook calls.
Run with the host venv after migrations 38 and 39 are applied.
"""
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import Json
from app.services.knowledge_library import chunks_for


def main():
    load_dotenv(Path(__file__).resolve().parents[1]/'.env')
    conn=psycopg2.connect(os.environ['SUPABASE_DB_URL'],connect_timeout=10)
    checks=[]
    def check(name,condition):
        assert condition,name
        checks.append(name);print(json.dumps({'check':name,'passed':True}),flush=True)
    def query(sql,params=()):
        with conn.cursor() as c:
            c.execute(sql,params)
            return c.fetchall() if c.description else []
    a,b,p,q=[str(uuid.uuid4()) for _ in range(4)]
    try:
        query("SET LOCAL statement_timeout='20s'")
        for owner in (a,b):
            query('INSERT INTO auth.users(id,email) VALUES(%s,%s)',(owner,'kb-smoke-'+owner+'@example.invalid'))
        for pid,owner in ((p,a),(q,b)):
            query("INSERT INTO assistant_profiles(id,user_id,name,mode) VALUES(%s,%s,'Synthetic knowledge smoke','voice')",(pid,owner))
        documents=[]
        for i in range(17):
            text=f'Project Quasar{i}: built a workflow dashboard using React. Unique reference marker Zeta{i}.\n'+('Ordered workflow: collect, validate, submit, confirm.\n'*45)
            checksum=hashlib.sha256(text.encode()).hexdigest()
            doc=query('SELECT stage_knowledge_document(%s,%s,%s,%s,%s,%s)',(a,p,f'Quasar{i}',f'quasar{i}.txt',text,checksum))[0][0]
            documents.append((doc,text))
            assert query('SELECT finish_knowledge_document(%s,%s,%s)',(doc['id'],doc['job_token'],Json(chunks_for(text))))[0][0]
        count=query('SELECT count(*) FROM knowledge_documents WHERE user_id=%s',(a,))[0][0]
        check('17 complete documents indexed',count==17)
        check('draft documents are not searched',query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'Quasar0'))==[])
        query('UPDATE assistant_document_links SET enabled=true WHERE user_id=%s',(a,))
        covered=0;times=[]
        for i in range(17):
            start=time.monotonic()
            hits=query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,f'Quasar{i}'))
            times.append(time.monotonic()-start)
            covered+=any(f'Zeta{i}' in row[4] for row in hits)
        check('every document discoverable with full workflow context',covered==17)
        query("UPDATE knowledge_documents SET tags=ARRAY['customeronboarding'] WHERE id=%s",(documents[0][0]['id'],))
        check('search tags match terms absent from source text',bool(query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'customeronboarding'))))
        catalogue=query('SELECT retrieve_assistant_knowledge(%s,%s,%s,true)',(a,p,'List all projects'))[0][0]
        check('catalogue contains all 17 enabled documents',catalogue['total']==17 and len(catalogue['hits'])==17)
        query("INSERT INTO knowledge_documents(user_id,title,filename,revision,status) SELECT %s,'Extra catalogue '||i,'extra.txt',1,'ready' FROM generate_series(1,50) i",(a,))
        query("INSERT INTO assistant_document_links(document_id,profile_id,user_id,enabled) SELECT id,%s,%s,true FROM knowledge_documents WHERE user_id=%s AND title LIKE 'Extra catalogue %%'",(p,a,a))
        page1=query('SELECT retrieve_assistant_knowledge(%s,%s,%s,true)',(a,p,'List projects page 1'))[0][0]
        page2=query('SELECT retrieve_assistant_knowledge(%s,%s,%s,true)',(a,p,'List projects page 2'))[0][0]
        check('large catalogues paginate completely without repeated sources',page1['total']==67 and len(page1['hits'])==60 and len(page2['hits'])==7 and not ({d['document_id'] for d in page1['hits']}&{d['document_id'] for d in page2['hits']}))
        check('other owner cannot search this profile',query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(b,p,'React'))==[])
        doc,text=documents[0]
        duplicate=query('SELECT stage_knowledge_document(%s,%s,%s,%s,%s,%s)',(a,p,'duplicate','other.txt',text,hashlib.sha256(text.encode()).hexdigest()))[0][0]
        check('duplicate upload is idempotent',duplicate['id']==doc['id'] and duplicate['duplicate'])
        replacement='Replacement Quasar0 uses PostgreSQL. Updated reference Omega.'
        staged=query('SELECT stage_knowledge_document(%s,%s,%s,%s,%s,%s,%s)',(a,p,'Quasar0','quasar0.txt',replacement,hashlib.sha256(replacement.encode()).hexdigest(),doc['id']))[0][0]
        check('old revision searchable while replacement queues',bool(query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'Zeta0'))))
        query('SELECT finish_knowledge_document(%s,%s,%s)',(doc['id'],staged['job_token'],Json(chunks_for(replacement))))
        check('replacement swaps atomically',not query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'Zeta0')) and bool(query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'Omega'))))
        check('stale job cannot overwrite revision',query('SELECT finish_knowledge_document(%s,%s,%s)',(doc['id'],doc['job_token'],Json(chunks_for(text))))[0][0] is False)
        query('UPDATE assistant_document_links SET enabled=false WHERE document_id=%s',(doc['id'],))
        check('disabled document disappears immediately',not query('SELECT * FROM search_assistant_knowledge(%s,%s,%s)',(a,p,'Omega')))
        query('DELETE FROM knowledge_documents WHERE id=%s',(doc['id'],))
        check('deleting document removes links and chunks',query('SELECT count(*) FROM knowledge_chunks WHERE document_id=%s',(doc['id'],))[0][0]==0 and query('SELECT count(*) FROM assistant_document_links WHERE document_id=%s',(doc['id'],))[0][0]==0)
        query('SAVEPOINT isolation')
        try:
            query('INSERT INTO assistant_document_links(document_id,profile_id,user_id) VALUES(%s,%s,%s)',(documents[1][0]['id'],q,a))
        except psycopg2.Error:
            query('ROLLBACK TO SAVEPOINT isolation');isolated=True
        else:isolated=False
        check('database rejects cross-owner profile links',isolated)
        query('SAVEPOINT anonymous_access')
        try:
            query('SET LOCAL ROLE anon');query('SELECT * FROM knowledge_documents')
        except psycopg2.Error:
            query('ROLLBACK TO SAVEPOINT anonymous_access');private=True
        else:private=False
        check('anonymous Data API role cannot read documents',private)
        print(json.dumps({'checks_passed':len(checks),'retrieval_p95_ms':round(sorted(times)[int(.95*(len(times)-1))]*1000,2),'median_ms':round(statistics.median(times)*1000,2),'synthetic_rows':'rolled back'}))
    finally:
        conn.rollback();conn.close()


if __name__=='__main__':main()

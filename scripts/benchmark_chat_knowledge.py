"""Controlled 1/5/10 concurrent Luna+retrieval probes with background indexing.

Requires a private, verified {user_id,profile_id} mapping file. Adds one disabled
synthetic source, indexes/replaces it while probing, then deletes it. No chats,
credits, transcripts, tool actions or customer messages are created.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


async def main(mapping):
    from app.config import settings
    from app.services import assistant_service as engine,knowledge_library as kb
    from app.services.voice_tools import ToolContext
    from app.services.supabase_client import get_supabase_client
    settings.VOICE_TOOLS_ENABLED=False
    owner=mapping['user_id'];profile=mapping['profile_id'];document=None
    results=[]
    async def probe():
        context=ToolContext(user_id=owner,profile_id=profile,channel='chat')
        started=time.monotonic()
        try:
            reply=await engine.generate_reply('Reply with the single word READY.',[],
                'This is a synthetic connectivity test. Respond READY without any other text.',
                channel='chat',tool_context=context)
            return {'seconds':time.monotonic()-started,'passed':bool(reply),
                    'acknowledged': 'ready' in reply.lower()}
        except Exception as exc:
            return {'seconds':time.monotonic()-started,'passed':False,'error':type(exc).__name__}
    try:
        for concurrency in (1,5,10):
            staged=await asyncio.to_thread(kb.stage,owner,profile,'synthetic-benchmark-'+uuid.uuid4().hex+'.txt',
                'Synthetic disabled workflow: collect, validate, submit, confirm. '+str(concurrency),document)
            document=staged['id']
            started=time.monotonic()
            responses=await asyncio.gather(asyncio.to_thread(kb.index_document,document,staged['job_token']),
                                           *[probe() for _ in range(concurrency)])
            results_for_round=responses[1:]
            times=sorted(r['seconds'] for r in results_for_round)
            row={'concurrency':concurrency,'passed':sum(r['passed'] for r in results_for_round),
                 'failed':sum(not r['passed'] for r in results_for_round),
                 'errors':[r.get('error','empty_reply') for r in results_for_round if not r['passed']],
                 'elapsed_seconds':round(time.monotonic()-started,2),
                 'median_seconds':round(times[len(times)//2],2),'max_seconds':round(max(times),2)}
            results.append(row);print(json.dumps(row),flush=True)
    finally:
        if document:get_supabase_client().from_('knowledge_documents').delete().eq('id',document).eq('user_id',owner).execute()
    return results


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--mapping',type=Path,required=True)
    args=parser.parse_args();results=asyncio.run(main(json.loads(args.mapping.read_text())))
    raise SystemExit(1 if any(row['failed'] for row in results) else 0)

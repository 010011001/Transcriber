"""Import a local TXT/Markdown collection into an explicitly chosen account.

Same ingestion/indexing service as browser uploads. Disabled by default; --enable
allows the selected assistant and its visitors to use the imported material.
Never discovers/guesses an owner from filesystem names. Prints counts, not text.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    from app.services.supabase_client import get_supabase_client
    from app.services import knowledge_library as kb
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account-email',required=True)
    parser.add_argument('--assistant-name',required=True)
    parser.add_argument('--folder',type=Path,required=True)
    parser.add_argument('--include-markdown',action='store_true')
    parser.add_argument('--enable',action='store_true')
    args=parser.parse_args();client=get_supabase_client()
    owners=client.from_('profiles').select('id').eq('email',args.account_email).execute().data or []
    if len(owners)!=1:raise SystemExit('Account must match exactly one existing user.')
    owner=owners[0]['id']
    profiles=client.from_('assistant_profiles').select('id').eq('user_id',owner).eq('mode','voice').eq('name',args.assistant_name).execute().data or []
    if len(profiles)!=1:raise SystemExit('Assistant name must match exactly one assistant in that account.')
    profile=profiles[0]['id'];extensions={'.txt','.md'} if args.include_markdown else {'.txt'}
    files=sorted(p for p in args.folder.rglob('*') if p.is_file() and not p.is_symlink() and p.suffix.lower() in extensions)
    if not files:raise SystemExit('No matching text files found.')
    count=0
    for path in files:
        if path.stat().st_size>kb.MAX_FILE_BYTES:raise SystemExit('A file exceeds the upload limit; source files were not changed.')
        text=kb.extract_text(path.name,path.read_bytes());doc=kb.stage(owner,profile,path.name,text)
        if doc.get('job_token'):kb.index_document(doc['id'],doc['job_token'])
        if args.enable:
            client.from_('assistant_document_links').update({'enabled':True}).eq('document_id',doc['id']).eq('profile_id',profile).eq('user_id',owner).execute()
        count+=1
        print(json.dumps({'processed':count,'total':len(files),'enabled':args.enable}),flush=True)
    print(json.dumps({'imported_or_reused':count,'source_files_changed':False}))


if __name__=='__main__':main()

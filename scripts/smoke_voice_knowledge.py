"""Synthetic DOCX -> active Luna parser -> Voice/Chat reference smoke.

Run inside the API container, or with the host venv. Database lookups are
replaced by in-memory fixtures in this process only. No customer records,
credits, speech services or external tools are used. Makes three LLM calls.
"""
import asyncio
import io
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main():
    from docx import Document
    from fastapi import UploadFile
    from app.routes import assistant
    from app.services import voice_agent_service as va
    from app.services.codex_client import CodexClient, using_codex

    assert using_codex(), 'Active provider must already be Codex'
    assert CodexClient().status()['ready'], 'Codex worker is not ready'
    profile_id = uuid.uuid4()
    document = Document()
    document.add_paragraph(
        'Alex Example is a software engineer at Sample Co, 2021 to 2024. '
        'Skills: Python and React. Reduced deployment time by 30%. '
        'BSc Computing, 2020. Builds accessible web applications.'
    )
    data = io.BytesIO()
    document.save(data)
    data.seek(0)
    started = time.monotonic()
    with patch.object(assistant, 'get_supabase_client', return_value=object()), \
         patch.object(assistant, '_get_owned_profile', return_value={'id': str(profile_id)}):
        result = await assistant.parse_cv(
            profile_id, UploadFile(filename='synthetic-cv.docx', file=data),
            {'sub': 'synthetic-smoke-user'},
        )
    sections = result['sections']
    assert 'Python' in sections['skills']
    print(json.dumps({'check': 'DOCX upload and active CV parser',
                      'seconds': round(time.monotonic() - started, 2)}), flush=True)
    rows = [{'section': section, 'content': content} for section, content in sections.items()]
    rows.append({'section': 'projects', 'content':
                 'Atlas: an inventory dashboard built with React and PostgreSQL.'})

    class FixtureKnowledge:
        def from_(self, table):
            assert table == 'assistant_knowledge'
            return self

        def select(self, columns):
            return self

        def eq(self, field, value):
            assert (field, value) == ('profile_id', str(profile_id))
            return self

        def in_(self, field, values):
            self.sections = values
            return self

        def order(self, field, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=[r for r in rows if r['section'] in self.sections])

    with patch('app.services.supabase_client.get_supabase_client', return_value=FixtureKnowledge()):
        persona = await va.get_persona(str(profile_id))
    assert 'Python' in persona and 'Atlas' in persona
    for channel in (va.CHAT_CHANNEL, va.VOICE_CHANNEL):
        started = time.monotonic()
        reply = await va.generate_reply(
            'What is the Atlas project, and what technologies were used?',
            [], persona, channel=channel,
        )
        assert 'atlas' in reply.lower() and 'react' in reply.lower(), reply
        print(json.dumps({'check': f'{channel} uses saved project reference',
                          'seconds': round(time.monotonic() - started, 2)}), flush=True)


if __name__ == '__main__':
    asyncio.run(main())

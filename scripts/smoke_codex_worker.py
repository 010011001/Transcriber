"""Synthetic integration smoke for a running local Codex worker.

Run from the project root: venv/bin/python scripts/smoke_codex_worker.py
Only this test process selects Codex. No .env changes, DB writes or real tools.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from app.config import settings
    from app.services.codex_client import CodexClient, using_codex
    from app.services.ollama_processor import OllamaProcessor
    from app.services.coaching_tips_service import _hermes_chat
    from hermes.agent import _default_chat_fn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--socket', help='Override the local worker socket for this smoke only')
    parser.add_argument('--require-active-provider', action='store_true',
                        help='Fail unless the application already selects Codex')
    args = parser.parse_args()
    if args.require_active_provider:
        if not using_codex():
            raise RuntimeError('Active application provider is not Codex')
    else:
        settings.LLM_PROVIDER = 'codex'
    if args.socket:
        settings.CODEX_WORKER_SOCKET = args.socket
    status = CodexClient().status()
    if not status['ready']:
        raise RuntimeError('Codex worker is not ready; check service, sign-in and plan allowance')
    processor = OllamaProcessor()
    results = []

    def check(name, call):
        started = time.monotonic()
        result = call()
        results.append({'name': name, 'seconds': round(time.monotonic() - started, 2)})
        print(json.dumps(results[-1]), flush=True)
        return result

    cv = ('Alex Example worked as a software engineer at Example Co from 2021 to 2024. '
          'Skills: Python, SQL and Docker. Reduced deployment time by 30%. '
          'BSc Computer Science 2020. Languages: English and Arabic.')
    parsed = check('CV parser', lambda: processor.parse_cv_to_sections(cv))
    assert set(parsed) == {'experience', 'skills', 'about_me', 'achievements', 'free_text'}
    assert all(isinstance(value, str) for value in parsed.values())
    assert 'Python' in parsed['skills'] and '30%' in parsed['achievements']

    summary = check('Summariser', lambda: processor.summarise(
        'Maya and Omar agreed to cap the pilot budget at $5,000. The proposed June 15 launch '
        'is not approved. Leah will finish the security review by Friday. Omar will send '
        'a revised proposal by Thursday. The vendor agreement is not signed.'))
    assert '5,000' in summary[0] or '5000' in summary[0]
    assert 'Friday' in summary[0] and 'Thursday' in summary[0]

    tools = [{'type': 'function', 'function': {
        'name': 'get_local_time', 'description': 'Look up current local time for a timezone.',
        'parameters': {'type': 'object', 'properties': {'timezone': {'type': 'string'}},
                       'required': ['timezone']}}}]
    messages = [{'role': 'system', 'content': 'Use get_local_time for current times; do not invent '
                 'a time. After receiving a tool result answer the user plainly.'},
                {'role': 'user', 'content': 'What time is it in UTC?'}]
    proposal = check('Tool proposal', lambda: processor.chat_with_tools('legacy-model', messages, tools))
    assert proposal['tool_calls'] and proposal['tool_calls'][0]['name'] == 'get_local_time'
    assert proposal['tool_calls'][0]['arguments'].get('timezone') == 'UTC'
    messages += [
        {'role': 'assistant', 'content': proposal['content'], 'tool_calls': [
            {'function': {'name': 'get_local_time', 'arguments': {'timezone': 'UTC'}}}]},
        {'role': 'tool', 'name': 'get_local_time',
         'content': 'The current time is 14:30 UTC on 2040-06-12.'}]
    reply = check('Tool result answer', lambda: processor.chat_with_tools('legacy-model', messages, tools))
    assert not reply['tool_calls'] and '14:30' in reply['content']

    findings = check('Hermes', lambda: _default_chat_fn('legacy-model', [
        {'role': 'system', 'content': 'Return only JSON with severity and root_cause.'},
        {'role': 'user', 'content': 'A synthetic CV was read successfully, but the old model '
         'provider returned HTTP 402 Payment Required.'}], None))
    assert json.loads(findings['content'])['root_cause']
    category = check('Coaching tips', lambda: _hermes_chat('Return only interview, sales or discovery.',
                     'The speaker is practicing an answer about their work achievements.'))
    assert category.strip().lower() == 'interview'
    print(json.dumps({'passed': len(results), 'model': status['model'], 'checks': results}), flush=True)


if __name__ == '__main__':
    main()

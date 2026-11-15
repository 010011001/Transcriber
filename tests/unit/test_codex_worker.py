"""Worker transport, routing, tool round trips and failure isolation."""
import json
import os
from pathlib import Path
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from app.config import settings
from app.services.codex_client import CodexClient, CodexPool, CodexWorkerError, using_codex
from app.services.codex_worker import CodexRunner, WorkerServer, validate_job


def job(budget=200, **changes):
    value = {'method': 'generate', 'messages': [{'role': 'user', 'content': 'hello'}],
             'tools': [], 'num_predict': budget, 'timeout': 1, 'queue_wait': 0}
    value.update(changes)
    return value


class FakeRunner:
    def authenticated(self):
        return True

    def run(self, payload, names, timeout):
        return {'content': 'answer', 'tool_calls': [], 'input_tokens': 7, 'output_tokens': 2,
                'model': 'gpt-6-luna'}


@pytest.fixture
def worker(monkeypatch, tmp_path):
    path = tmp_path / 'worker.sock'
    monkeypatch.setattr(settings, 'CODEX_WORKER_SOCKET', str(path))
    server = WorkerServer(path, runner=FakeRunner())
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def test_socket_generate_chat_and_status(worker):
    client = CodexClient(max_wait=0)
    result = client.generate(model='old-ollama-name', prompt='hello')
    assert result == {'response': 'answer', 'prompt_eval_count': 7, 'eval_count': 2}
    assert client.chat(model='old', messages=[{'role': 'user', 'content': 'hello'}])['message']['content'] == 'answer'
    status = client.status()
    assert status['ready'] and status['completed'] == 2
    assert status['active'] == {'live': 0, 'batch': 0}
    assert os.stat(settings.CODEX_WORKER_SOCKET).st_mode & 0o777 == 0o600


def test_missing_worker_fails_without_provider_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, 'CODEX_WORKER_SOCKET', str(tmp_path / 'missing.sock'))
    with pytest.raises(CodexWorkerError, match='unavailable'):
        CodexClient().generate(model='old', prompt='hello')
    assert not CodexPool().has_capacity()


@pytest.mark.parametrize('payload', [job(num_predict=0), job(method='shell'), job(timeout=-1),
                                     job(queue_wait=float('nan')), job(messages=[]),
                                     job(messages=[{'role': 'root', 'content': 'x'}]),
                                     job(tools=[{'function': {'name': 'same'}}, {'function': {'name': 'same'}}])])
def test_bad_jobs_rejected_before_model(payload):
    with pytest.raises((ValueError, TypeError)):
        validate_job(payload)


def test_batch_cannot_hold_live_lane(worker):
    occupied = threading.Event()
    release = threading.Event()
    original = worker.runner.run

    def blocked(payload, names, timeout):
        if payload['num_predict'] > 1024:
            occupied.set()
            release.wait(timeout=3)
        return original(payload, names, timeout)

    worker.runner.run = blocked
    thread = threading.Thread(target=lambda: worker.execute(job(4096)), daemon=True)
    thread.start()
    assert occupied.wait(timeout=1)
    try:
        assert worker.execute(job(200))['content'] == 'answer'
        with pytest.raises(TimeoutError, match='queue_timeout'):
            worker.execute(job(4096))
    finally:
        release.set()
        thread.join(timeout=2)
    assert worker.status()['pending'] == 0


def test_subscription_limit_shared_and_does_not_retry(worker):
    calls = []

    def exhausted(*args):
        calls.append(1)
        raise RuntimeError('subscription_limit')

    worker.runner.run = exhausted
    with pytest.raises(RuntimeError, match='subscription_limit'):
        worker.execute(job())
    with pytest.raises(RuntimeError, match='worker_not_ready'):
        worker.execute(job())
    assert len(calls) == 1
    assert not worker.status()['ready']
    assert not CodexPool().has_capacity()


def fake_popen(monkeypatch, output, events=None, returncode=0, stderr=''):
    recorded = {}

    class Process:
        pid = 123456

        def __init__(self, cmd, **kwargs):
            recorded.update(cmd=cmd, kwargs=kwargs)
            self.returncode = returncode
            path = Path(cmd[cmd.index('-o') + 1])
            path.write_text(json.dumps(output))

        def communicate(self, prompt=None, timeout=None):
            recorded['prompt'] = prompt
            return '\n'.join(json.dumps(e) for e in (events or [])), stderr

    monkeypatch.setattr('app.services.codex_worker.subprocess.Popen', Process)
    return recorded


def test_runner_strips_app_secrets_and_never_enables_model_tools(monkeypatch):
    monkeypatch.setenv('SUPABASE_SERVICE_ROLE_KEY', 'never-pass-to-child')
    monkeypatch.setenv('OPENAI_API_KEY', 'never-use-api-billing')
    monkeypatch.setenv('CODEX_API_KEY', 'never-use-api-billing')
    record = fake_popen(monkeypatch, {'response': '{"experience":"Engineer"}'}, [
        {'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 4}}])
    result = CodexRunner('codex').run(job(), set(), 1)
    assert json.loads(result['content']) == {'experience': 'Engineer'}
    assert result['input_tokens'] == 10
    env = record['kwargs']['env']
    assert not any(name in env for name in ('SUPABASE_SERVICE_ROLE_KEY', 'OPENAI_API_KEY', 'CODEX_API_KEY'))
    assert '--ignore-user-config' in record['cmd'] and '--ephemeral' in record['cmd']
    assert record['cmd'][record['cmd'].index('--model') + 1] == 'gpt-6-luna'
    assert 'model_reasoning_effort="none"' in record['cmd']
    assert record['kwargs']['start_new_session'] is True


def test_tool_requests_are_proposals_for_the_app_to_execute(monkeypatch):
    fake_popen(monkeypatch, {'content': '', 'tool_calls': [
        {'name': 'get_time', 'arguments': '{"timezone":"UTC"}'}]})
    payload = job(method='chat', tools=[{'type': 'function', 'function': {
        'name': 'get_time', 'parameters': {'type': 'object', 'properties': {'timezone': {'type': 'string'}}}}}])
    result = CodexRunner().run(payload, {'get_time'}, 1)
    assert result['tool_calls'] == [{'name': 'get_time', 'arguments': {'timezone': 'UTC'}}]


def test_unknown_tool_not_forwarded_to_application(monkeypatch):
    fake_popen(monkeypatch, {'content': '', 'tool_calls': [{'name': 'shell', 'arguments': '{}'}]})
    with pytest.raises(RuntimeError, match='invalid_tool_call'):
        CodexRunner().run(job(method='chat'), {'get_time'}, 1)


def test_model_tool_execution_rejected(monkeypatch):
    fake_popen(monkeypatch, {'response': 'answer'}, [
        {'type': 'item.completed', 'item': {'type': 'command_execution', 'command': 'whoami'}}])
    with pytest.raises(RuntimeError, match='unexpected_tool_execution'):
        CodexRunner().run(job(), set(), 1)


def test_backend_failure_does_not_leak_stderr(monkeypatch, worker):
    worker.runner.run = lambda *args: (_ for _ in ()).throw(RuntimeError('secret document text'))
    with pytest.raises(CodexWorkerError) as exc:
        CodexClient(max_wait=0).generate(model='old', prompt='hello')
    assert 'secret document' not in str(exc.value)
    assert worker.status()['last_error'] == 'generation_failed'


def test_provider_factory_preserves_explicit_ollama_rollback(monkeypatch):
    from app.services.ollama_key_pool import get_ollama_key_pool, OllamaKeyPool
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'codex')
    assert isinstance(get_ollama_key_pool(), CodexPool)
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'ollama')
    assert isinstance(get_ollama_key_pool(), OllamaKeyPool)
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'typo')
    with pytest.raises(ValueError, match='LLM_PROVIDER'):
        using_codex()


def test_all_processor_entrypoints_use_worker_without_retry(monkeypatch, worker):
    from app.services.ollama_processor import OllamaProcessor
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'codex')
    processor = OllamaProcessor()
    assert processor._generate('hello') == ('answer', 7, 2)
    assert processor._generate_with_model('old', 'hello', num_predict=160) == ('answer', 7, 2)
    assert processor.chat_with_tools('old', [{'role': 'user', 'content': 'hello'}]) == {
        'content': 'answer', 'tool_calls': []}
    assert worker.status()['completed'] == 3


def test_hermes_and_learning_bypass_ollama_http(monkeypatch, worker):
    from hermes.agent import _default_chat_fn
    from app.services.coaching_tips_service import _hermes_chat
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'codex')
    monkeypatch.setattr('httpx.post', lambda *a, **k: pytest.fail('Ollama HTTP called'))
    assert _default_chat_fn('old', [{'role': 'user', 'content': 'hello'}], None) == {'content': 'answer'}
    assert _hermes_chat('system', 'hello') == 'answer'


def test_monitoring_checks_status_without_generating(monkeypatch, worker):
    from app.services.dependency_canary import _probe_ollama_models
    from hermes.sentry.checks import _coaching_model_alive
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'codex')
    assert _probe_ollama_models()[0]['ok'] is True
    assert _coaching_model_alive() is None
    assert worker.status()['completed'] == 0


def test_nonfatal_cli_diagnostic_is_not_mistaken_for_a_tool(monkeypatch):
    fake_popen(monkeypatch, {'response': 'answer'}, [
        {'type': 'item.completed', 'item': {'type': 'error', 'message': 'nonfatal startup diagnostic'}},
        {'type': 'turn.completed', 'usage': {'input_tokens': 7, 'output_tokens': 2}}])
    assert CodexRunner().run(job(), set(), 1)['content'] == 'answer'


def test_generation_timeout_kills_child_process_group(monkeypatch):
    import subprocess
    import signal
    calls = []

    class HungProcess:
        pid = 54321
        returncode = -9

        def __init__(self, *args, **kwargs):
            self.first = True

        def communicate(self, *args, **kwargs):
            if self.first:
                self.first = False
                raise subprocess.TimeoutExpired('codex', 1)
            return '', ''

    monkeypatch.setattr('app.services.codex_worker.subprocess.Popen', HungProcess)
    monkeypatch.setattr('app.services.codex_worker.os.killpg', lambda *args: calls.append(args))
    runner = CodexRunner()
    with pytest.raises(TimeoutError, match='generation_timeout'):
        runner.run(job(), set(), 1)
    assert calls == [(54321, signal.SIGKILL)]
    assert runner._processes == set()


def test_backup_matches_manifest_and_contains_only_recorded_source():
    import hashlib
    import tarfile
    root = Path('archive/ollama-2026-11-10')
    manifest = json.loads((root / 'manifest.json').read_text())
    with tarfile.open(root / 'source.tar.gz') as archive:
        assert set(archive.getnames()) == {entry['path'] for entry in manifest['files']}
        assert all(Path(member).name != '.env' for member in archive.getnames())
        for entry in manifest['files']:
            assert hashlib.sha256(archive.extractfile(entry['path']).read()).hexdigest() == entry['sha256']


def test_cv_inference_does_not_block_api_event_loop(monkeypatch):
    import asyncio
    import io
    import uuid
    from fastapi import UploadFile
    from app.routes import assistant

    main_thread = threading.get_ident()
    seen = []

    class Processor:
        def parse_cv_to_sections(self, text):
            seen.append(threading.get_ident())
            return {'skills': 'Python'}

    monkeypatch.setattr(assistant, 'get_supabase_client', lambda: object())
    monkeypatch.setattr(assistant, '_get_owned_profile', lambda *args: {})
    monkeypatch.setattr(assistant, '_extract_docx_text', lambda raw: 'Sample CV text. ' * 20)
    monkeypatch.setattr('app.services.ollama_processor.OllamaProcessor', Processor)
    file = UploadFile(filename='cv.docx', file=io.BytesIO(b'synthetic'))
    result = asyncio.run(assistant.parse_cv(uuid.uuid4(), file=file, user={'sub': str(uuid.uuid4())}))
    assert result == {'sections': {'skills': 'Python'}}
    assert seen and seen[0] != main_thread


def test_background_short_calls_use_batch_lane(worker):
    observed = []
    original = worker.runner.run

    def inspect(payload, names, timeout):
        observed.append(dict(worker.status()['active']))
        return original(payload, names, timeout)

    worker.runner.run = inspect
    assert CodexClient(max_wait=0, lane='batch').generate(
        model='legacy', prompt='classify', options={'num_predict': 256})['response'] == 'answer'
    assert observed == [{'live': 0, 'batch': 1}]
    with pytest.raises(ValueError, match='invalid_lane'):
        validate_job(job(4096, lane='live'))


def test_text_chat_uses_scalable_pool_without_relaxing_live_deadline(monkeypatch,worker):
    from app.services import assistant_service as engine
    monkeypatch.setattr(settings,'LLM_PROVIDER','codex')
    observed=[]
    original=worker.runner.run
    def inspect(payload,names,timeout):
        observed.append({'active':dict(worker.status()['active']),'timeout':payload['timeout'],'wait':payload['queue_wait']})
        return original(payload,names,timeout)
    worker.runner.run=inspect
    assert engine._generate_reply_sync('Hello',[],'Friendly assistant.',channel='chat')=='answer'
    assert observed[0]['active']=={'live':0,'batch':1}
    assert observed[0]['timeout']==settings.CODEX_LIVE_TIMEOUT_SECONDS
    assert observed[0]['wait']==30
    from app.services.ollama_processor import OllamaProcessor
    processor=OllamaProcessor();processor.codex_lane='batch';processor.codex_queue_wait=30.0
    assert processor.chat_with_tools('legacy',[{'role':'user','content':'Hello'}])['content']=='answer'
    assert observed[1]==observed[0]

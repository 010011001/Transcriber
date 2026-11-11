"""Reusable process isolation, bounded scaling, resource guards and reconnects."""
import concurrent.futures
import json
from pathlib import Path
import threading
import time

import pytest

from app.config import settings
from app.services.codex_pool import AppServerProcess, BackendPool


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    assert predicate()


class Backend:
    def __init__(self):
        self.closed = False

    def run(self, job, names, timeout):
        if 'release' in job:
            job['release'].wait(3)
        return job.get('answer', 'answer')

    def close(self):
        self.closed = True


def test_pool_scales_to_eight_reuses_processes_and_shrinks_to_two():
    pool = BackendPool(2, 8, .08, factory=Backend, can_grow=lambda: True, interval=.01)
    release = threading.Event()
    try:
        pool.wait_ready()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(pool.run, {'queue_wait': 2, 'release': release, 'answer': i}, set(), 1)
                       for i in range(8)]
            wait_for(lambda: pool.status()['busy'] == 8)
            assert pool.status()['high_watermark'] == 8
            release.set()
            assert [f.result() for f in futures] == list(range(8))
        wait_for(lambda: pool.status()['workers'] == 2)
        assert pool.status()['retired'] == 6
        created = pool.status()['created']
        assert pool.run({'queue_wait': 1}, set(), 1) == 'answer'
        assert pool.status()['created'] == created
    finally:
        release.set()
        pool.close()


def test_memory_guard_stops_growth_and_bounds_queue_wait():
    pool = BackendPool(2, 8, 10, factory=Backend, can_grow=lambda: False, interval=.01)
    try:
        pool.wait_ready()
        first, second = pool.acquire(1), pool.acquire(1)
        with pytest.raises(TimeoutError, match='queue_timeout'):
            pool.acquire(.03)
        assert pool.status()['workers'] == 2
        pool.release(first)
        pool.release(second)
    finally:
        pool.close()


def test_batch_saturation_does_not_consume_reserved_live_worker():
    batch = BackendPool(2, 2, 10, factory=Backend, interval=.01)
    live = BackendPool(1, 1, 10, factory=Backend, interval=.01)
    try:
        batch.wait_ready()
        live.wait_ready()
        entries = [batch.acquire(1), batch.acquire(1)]
        assert live.run({'queue_wait': 0}, set(), 1) == 'answer'
        assert batch.status()['busy'] == 2
        for entry in entries:
            batch.release(entry)
    finally:
        batch.close()
        live.close()


def test_failed_backend_is_retired_and_minimum_is_restored():
    pool = BackendPool(1, 1, 10, factory=Backend, interval=.01)
    try:
        pool.wait_ready()
        entry = pool.acquire(1)
        backend = entry['backend']
        pool.release(entry, healthy=False)
        assert backend.closed
        wait_for(lambda: pool.status()['created'] == 2)
        assert pool.run({'queue_wait': 1}, set(), 1) == 'answer'
    finally:
        pool.close()


def test_shutdown_closes_backends_and_wakes_waiters():
    pool = BackendPool(1, 1, 10, factory=Backend, interval=.01)
    pool.wait_ready()
    entry = pool.acquire(1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(pool.acquire, 30)
        wait_for(lambda: pool.status()['waiting'] == 1)
        pool.close()
        with pytest.raises(RuntimeError, match='worker_not_ready'):
            future.result(timeout=1)
    assert entry['backend'].closed


@pytest.fixture
def executable(tmp_path):
    trace = tmp_path / 'trace.jsonl'
    script = tmp_path / 'fake-codex'
    script.write_text('''#!/usr/bin/env python3
import json,os,sys
n=0
trace=''' + repr(str(trace)) + '''
with open(trace,'a') as f:f.write(json.dumps({'env_names':list(os.environ),'argv':sys.argv})+'\\n')
def send(value):print(json.dumps(value),flush=True)
for line in sys.stdin:
 m=json.loads(line);method=m.get('method');rid=m.get('id');p=m.get('params',{})
 with open(trace,'a') as f:f.write(json.dumps(m)+'\\n')
 if method=='initialize':send({'id':rid,'result':{}})
 elif method=='thread/start':
  n+=1;tid='thread'+str(n);send({'id':rid,'result':{'thread':{'id':tid}}})
 elif method=='turn/start':
  send({'id':rid,'result':{'turn':{'id':'turn'+str(n)}}})
  text=p['input'][0]['text']
  if 'simulate_timeout' in text:continue
  if 'simulate_host_tool' in text:
   send({'method':'item/started','params':{'threadId':tid,'item':{'type':'commandExecution'}}});continue
  value={'response':'answer'}
  if 'tool_calls' in p['outputSchema']['properties']:
   value={'content':'','tool_calls':[{'name':'get_time','arguments':'{"timezone":"UTC"}'}]}
  item={'type':'agentMessage','text':json.dumps(value),'phase':'final_answer'}
  send({'method':'thread/tokenUsage/updated','params':{'threadId':tid,'tokenUsage':{'total':{'inputTokens':12,'outputTokens':3}}}})
  send({'method':'turn/completed','params':{'threadId':tid,'turn':{'status':'completed','items':[item]}}})
 elif method=='thread/unsubscribe':send({'id':rid,'result':{'status':'unsubscribed'}})
''')
    script.chmod(0o700)
    return script, trace


def payload(text='hello'):
    return {'method': 'generate', 'messages': [{'role': 'user', 'content': text}],
            'tools': [], 'num_predict': 200, 'queue_wait': 1}


def test_reusable_backend_uses_fresh_ephemeral_threads_and_isolated_config(executable, monkeypatch):
    script, trace = executable
    monkeypatch.setenv('OPENAI_API_KEY', 'not-for-child')
    monkeypatch.setenv('SUPABASE_SERVICE_ROLE_KEY', 'not-for-child')
    backend = AppServerProcess(str(script))
    try:
        pid = backend.process.pid
        for _ in range(2):
            result = backend.run(payload(), set(), 2)
            assert result['content'] == 'answer' and result['input_tokens'] == 12
            assert backend.process.pid == pid
        rows = [json.loads(line) for line in trace.read_text().splitlines()]
        assert 'OPENAI_API_KEY' not in rows[0]['env_names']
        assert 'SUPABASE_SERVICE_ROLE_KEY' not in rows[0]['env_names']
        for feature in ('apps', 'shell_tool', 'multi_agent', 'plugins', 'code_mode'):
            assert feature in rows[0]['argv']
        starts = [row['params'] for row in rows if row.get('method') == 'thread/start']
        assert len(starts) == 2 and starts[0]['cwd'] != starts[1]['cwd']
        assert all(p['ephemeral'] and p['approvalPolicy'] == 'never' and p['sandbox'] == 'read-only' for p in starts)
        assert len([row for row in rows if row.get('method') == 'thread/unsubscribe']) == 2
        assert (backend.work / 'home/auth.json').is_symlink()
        directory = backend.work
    finally:
        backend.close()
    assert backend.process.poll() is not None and not directory.exists()


def test_persistent_backend_returns_only_application_tool_proposals(executable):
    backend = AppServerProcess(str(executable[0]))
    try:
        job = payload()
        job.update(method='chat', tools=[{'type': 'function', 'function': {'name': 'get_time'}}])
        result = backend.run(job, {'get_time'}, 2)
        assert result['tool_calls'] == [{'name': 'get_time', 'arguments': {'timezone': 'UTC'}}]
    finally:
        backend.close()


def test_scale_out_seeds_only_explicit_peer_metadata(executable, tmp_path, monkeypatch):
    source_home = tmp_path / 'operator'
    source_home.mkdir()
    (source_home / 'config.toml').write_text('user-config-must-not-be-imported')
    (source_home / 'models_cache.json').write_text('another-cli-version')
    peer = tmp_path / 'peer-models.json'
    peer.write_text('{"client_version":"tested-peer","models":[]}')
    monkeypatch.setenv('CODEX_HOME', str(source_home))
    backend = AppServerProcess(str(executable[0]), catalog=peer)
    try:
        home = backend.work / 'home'
        assert (home / 'models_cache.json').read_bytes() == peer.read_bytes()
        assert not (home / 'config.toml').exists()
        assert (home / 'auth.json').readlink() == source_home / 'auth.json'
    finally:
        backend.close()


@pytest.mark.parametrize('text,error', [('simulate_host_tool', 'unexpected_tool_execution'),
                                        ('simulate_timeout', 'generation_timeout')])
def test_protocol_tool_violation_and_deadline_discard_backend(executable, text, error):
    backend = AppServerProcess(str(executable[0]))
    try:
        with pytest.raises((RuntimeError, TimeoutError), match=error):
            backend.run(payload(text), set(), .1)
    finally:
        backend.close()
    assert backend.process.poll() is not None


def test_client_reconnect_preserves_job_id(monkeypatch):
    from app.services import codex_client
    requests = []

    class Socket:
        def __init__(self, *args):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def settimeout(self, timeout):
            pass
        def connect(self, path):
            pass
        def sendall(self, value):
            requests.append(json.loads(value))

    def receive(sock, timeout):
        if len(requests) == 1:
            raise codex_client.CodexWorkerError('disconnected')
        return {'ok': True, 'result': {'content': 'answer', 'input_tokens': 1, 'output_tokens': 1}}

    monkeypatch.setattr(codex_client.socket, 'socket', Socket)
    monkeypatch.setattr(codex_client, 'read_message', receive)
    monkeypatch.setattr(codex_client.time, 'sleep', lambda seconds: None)
    assert codex_client.CodexClient().generate('ignored', 'hello')['response'] == 'answer'
    assert len(requests) == 2 and requests[0]['request_id'] == requests[1]['request_id']

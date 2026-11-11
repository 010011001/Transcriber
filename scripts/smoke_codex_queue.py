"""Exercise Redis inference recovery/admission with synthetic jobs, no model calls."""
import concurrent.futures
import json
from pathlib import Path
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings
from app.services import codex_queue
import redis


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    assert predicate()


def main():
    client = redis.from_url(codex_queue.queue_redis_url(), decode_responses=True,
                            socket_connect_timeout=3, socket_timeout=3)
    prefix = 'codex:queue-smoke:' + uuid.uuid4().hex + ':'
    codex_queue.PREFIX = prefix
    queues = []
    settings.CODEX_QUEUE_MAX_JOBS = 3
    checks = []
    def job():
        return {'request_id': uuid.uuid4().hex, 'method': 'generate', 'messages': [],
                'num_predict': 4096, 'queue_wait': 30, 'timeout': 1}
    def make(execute, batch=1, live=1):
        q = codex_queue.RedisJobQueue(execute, lambda: True, batch, live, client=client)
        queues.append(q)
        return q
    try:
        calls = []
        q = make(lambda value: calls.append(value['request_id']) or {'content': 'answer'})
        request = job()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(q.submit_wait, request, 'batch') for _ in range(2)]
            assert [f.result(timeout=5) for f in futures] == [{'content': 'answer'}] * 2
        assert calls == [request['request_id']]
        q.close()
        checks.append('duplicate request id executes once and returns the same result')

        q = make(lambda value: {'content': 'unused'}, batch=0, live=0)
        queued = job()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            waiting = executor.submit(q.submit_wait, queued, 'batch')
            wait_for(lambda: q.status()['pending'] == 1)
            # Mimic a coordinator disappearing after Redis has claimed the job.
            assert client.rpoplpush(prefix + 'batch:waiting', prefix + 'batch:processing') == queued['request_id']
            q.close()
            try:
                waiting.result(timeout=3)
                raise AssertionError('stopped coordinator unexpectedly returned a result')
            except RuntimeError as exc:
                assert str(exc) == 'queue_unavailable'
        recovered_calls = []
        recovered = make(lambda value: recovered_calls.append(value['request_id']) or {'content': 'recovered'})
        assert recovered.submit_wait(queued, 'batch') == {'content': 'recovered'}
        assert recovered_calls == [queued['request_id']]
        recovered.close()
        checks.append('processing claim survives coordinator replacement and is recovered')

        q = make(lambda value: {'content': 'unused'}, batch=0, live=0)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            batch = executor.submit(q.submit_wait, job(), 'batch')
            wait_for(lambda: q.status()['pending'] == 1)
            try:
                q.submit_wait(job(), 'batch')
                raise AssertionError('batch admission consumed reserved live slots')
            except RuntimeError as exc:
                assert str(exc) == 'queue_full'
            live = [executor.submit(q.submit_wait, job(), 'live') for _ in range(2)]
            wait_for(lambda: q.status()['pending'] == 3)
            try:
                q.submit_wait(job(), 'live')
                raise AssertionError('global queue cap was exceeded')
            except RuntimeError as exc:
                assert str(exc) == 'queue_full'
            q.close()
            for future in [batch] + live:
                try:
                    future.result(timeout=3)
                except RuntimeError as exc:
                    assert str(exc) == 'queue_unavailable'
        checks.append('bounded admission reserves live capacity and enforces the global cap')
        print(json.dumps({'passed': len(checks), 'checks': checks}), flush=True)
    finally:
        for q in queues:
            q.close()
        keys = list(client.scan_iter(match=prefix + '*'))
        if keys:
            client.delete(*keys)


if __name__ == '__main__':
    main()

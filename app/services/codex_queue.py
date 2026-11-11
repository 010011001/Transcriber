"""Redis-backed inference queue. Prompts/results stay inside the private broker."""
import http.client
import json
import re
import socket
import threading
import time
import uuid

import redis

from app.config import settings

PREFIX = settings.CODEX_QUEUE_PREFIX
RETENTION_SECONDS = 900
SUBMIT = """
if redis.call('EXISTS', KEYS[1]) == 1 or redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', ARGV[5])
redis.call('ZREMRANGEBYSCORE', KEYS[5], '-inf', ARGV[5])
if redis.call('ZCARD', KEYS[3]) >= tonumber(ARGV[3]) then return -1 end
if redis.call('ZCARD', KEYS[5]) >= tonumber(ARGV[7]) then return -1 end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[4])
redis.call('ZADD', KEYS[3], ARGV[2], ARGV[6])
redis.call('ZADD', KEYS[5], ARGV[2], ARGV[6])
redis.call('LPUSH', KEYS[4], ARGV[6])
return 1
"""
FINISH = """
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
redis.call('DEL', KEYS[2])
redis.call('ZREM', KEYS[3], ARGV[3])
redis.call('ZREM', KEYS[5], ARGV[3])
redis.call('LREM', KEYS[4], 1, ARGV[3])
return 1
"""


def queue_redis_url():
    if settings.CODEX_QUEUE_REDIS_URL:
        return settings.CODEX_QUEUE_REDIS_URL
    # The worker is on the host; compose's Redis DNS only exists in containers.
    # Discover its current bridge address without publishing a new Redis port.
    class DockerConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(3)
            self.sock.connect('/var/run/docker.sock')
    connection = DockerConnection('localhost', timeout=3)
    try:
        connection.request('GET', '/containers/transcriber_redis/json')
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError('queue_unavailable')
        info = json.loads(response.read())
        for network in info['NetworkSettings']['Networks'].values():
            if network.get('IPAddress'):
                return f"redis://{network['IPAddress']}:6379/0"
        raise RuntimeError('queue_unavailable')
    finally:
        connection.close()


class RedisJobQueue:
    def __init__(self, execute, ready, batch_workers, live_workers, client=None):
        self.execute, self.ready = execute, ready
        self.client = client or redis.from_url(queue_redis_url(), decode_responses=True,
                                               socket_connect_timeout=3, socket_timeout=3)
        self.client.ping()
        self.maximum = settings.CODEX_QUEUE_MAX_JOBS
        if not 1 <= self.maximum <= 100:
            raise ValueError('Codex queue maximum must be between 1 and 100')
        self.stop = threading.Event()
        self.healthy = True
        self.threads = []
        for lane, count in (('batch', batch_workers), ('live', live_workers)):
            processing = PREFIX + lane + ':processing'
            waiting = PREFIX + lane + ':waiting'
            # There is one coordinator, protected by the existing worker socket.
            # Recover claims left by a previous coordinator before accepting jobs.
            while self.client.rpoplpush(processing, waiting):
                pass
            for _ in range(count):
                thread = threading.Thread(target=self._consume, args=(lane,), daemon=True)
                self.threads.append(thread)
                thread.start()

    def _consume(self, lane):
        waiting, processing = PREFIX + lane + ':waiting', PREFIX + lane + ':processing'
        while not self.stop.is_set():
            job_id = None
            try:
                job_id = self.client.brpoplpush(waiting, processing, timeout=1)
                self.healthy = True
                if self.stop.is_set():
                    if job_id:
                        with self.client.pipeline() as retry:
                            retry.lrem(processing, 1, job_id)
                            retry.lpush(waiting, job_id)
                            retry.execute()
                    return
                if not job_id:
                    continue
                raw = self.client.get(PREFIX + 'request:' + job_id)
                if not raw or self.client.exists(PREFIX + 'result:' + job_id):
                    self.client.lrem(processing, 1, job_id)
                    self.client.zrem(PREFIX + 'pending', job_id)
                    self.client.zrem(PREFIX + 'pending:' + lane, job_id)
                    continue
                record = json.loads(raw)
                remaining = record['queue_deadline'] - time.time()
                if remaining < 0:
                    result = {'ok': False, 'code': 'queue_timeout'}
                elif not self.ready():
                    result = {'ok': False, 'code': 'worker_not_ready'}
                else:
                    job = dict(record['job'], queue_wait=min(300, remaining))
                    try:
                        result = {'ok': True, 'result': self.execute(job)}
                    except Exception as exc:
                        from app.services.codex_worker import ERROR_CODES
                        code = str(exc)
                        result = {'ok': False, 'code': code if code in ERROR_CODES else 'generation_failed'}
                if self.stop.is_set():
                    return  # Leave the claim for recovery; shutdown is not a job failure.
                # A transient Redis failure must not cause another model call.
                while not self.stop.is_set():
                    try:
                        self.client.eval(FINISH, 5, PREFIX + 'result:' + job_id,
                                         PREFIX + 'request:' + job_id, PREFIX + 'pending', processing,
                                         PREFIX + 'pending:' + lane,
                                         json.dumps(result), RETENTION_SECONDS, job_id)
                        self.healthy = True
                        break
                    except redis.RedisError:
                        self.healthy = False
                        self.stop.wait(1)
            except redis.RedisError:
                self.healthy = False
                self.stop.wait(1)
                if job_id and not self.stop.is_set():
                    try:
                        with self.client.pipeline() as retry:
                            retry.lrem(processing, 1, job_id)
                            retry.lpush(waiting, job_id)
                            retry.execute()
                    except redis.RedisError:
                        pass  # The claim remains recoverable on coordinator restart.
            except (ValueError, KeyError, TypeError):
                self.healthy = False
                self.stop.wait(1)

    def submit_wait(self, job, lane):
        job_id = job.get('request_id') or uuid.uuid4().hex
        if not isinstance(job_id, str) or not re.fullmatch('[0-9a-f]{32}', job_id):
            raise ValueError('invalid_request')
        started = time.time()
        record = {'job': job, 'queue_deadline': started + job['queue_wait']}
        try:
            # Reserve admission space as well as execution capacity for live work.
            lane_limit = self.maximum if lane == 'live' else max(1, self.maximum - 2)
            admitted = self.client.eval(SUBMIT, 5, PREFIX + 'request:' + job_id,
                                         PREFIX + 'result:' + job_id, PREFIX + 'pending',
                                         PREFIX + lane + ':waiting', PREFIX + 'pending:' + lane,
                                         json.dumps(record), started, self.maximum,
                                         RETENTION_SECONDS, started - RETENTION_SECONDS, job_id, lane_limit)
            if admitted < 0:
                raise RuntimeError('queue_full')
            deadline = time.monotonic() + job['queue_wait'] + job['timeout'] + 5
            while not self.stop.is_set() and time.monotonic() < deadline:
                raw = self.client.get(PREFIX + 'result:' + job_id)
                if raw:
                    result = json.loads(raw)
                    if not result.get('ok'):
                        raise RuntimeError(result.get('code', 'generation_failed'))
                    return result['result']
                self.stop.wait(.05)
            raise RuntimeError('queue_unavailable')
        except redis.RedisError:
            self.healthy = False
            raise RuntimeError('queue_unavailable') from None

    def status(self):
        try:
            pending = self.client.zcard(PREFIX + 'pending')
            waiting = {lane: self.client.llen(PREFIX + lane + ':waiting') for lane in ('batch', 'live')}
            return {'backend': 'redis', 'healthy': self.healthy, 'pending': pending,
                    'waiting': waiting, 'maximum': self.maximum}
        except redis.RedisError:
            self.healthy = False
            return {'backend': 'redis', 'healthy': False, 'pending': 0, 'waiting': {}, 'maximum': self.maximum}

    def close(self):
        self.stop.set()
        deadline = time.monotonic() + 1.5
        for thread in self.threads:
            thread.join(timeout=max(0, deadline - time.monotonic()))

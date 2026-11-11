"""Private reusable Codex backends and a bounded pool for each workload lane."""
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import tempfile
import threading
import time

from app.config import settings
from app.services.codex_client import MAX_MESSAGE_BYTES
from app.services.codex_worker import CodexRunner


def failure_code(error):
    text = json.dumps(error).lower()
    if any(term in text for term in ('usage limit', 'usagelimit', 'rate limit', 'ratelimit', '429', 'quota')):
        return 'subscription_limit'
    if any(term in text for term in ('unauthorized', 'not logged in', '401', 'authentication')):
        return 'authentication_required'
    return 'generation_failed'


class AppServerProcess:
    """One stdio connection, one job at a time, a fresh ephemeral thread per job."""
    def __init__(self, binary=None, catalog=None):
        self.helper = CodexRunner(binary)
        self.directory = tempfile.TemporaryDirectory(prefix='soundinked-codex-pool-')
        self.work = Path(self.directory.name)
        home = self.work / 'home'
        home.mkdir(mode=0o700)
        source_home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))).expanduser()
        # Use the operator login without importing user config, skills or plugins.
        (home / 'auth.json').symlink_to(source_home / 'auth.json')
        if catalog is not None:
            try:
                if catalog.stat().st_size <= MAX_MESSAGE_BYTES:
                    (home / 'models_cache.json').write_bytes(catalog.read_bytes())
            except OSError:
                pass  # A peer may retire while its metadata is being copied.
        env = self.helper.environment()
        env['CODEX_HOME'] = str(home)
        command = [self.helper.binary, 'app-server', '--listen', 'stdio://',
                   '-c', f'model={json.dumps(settings.CODEX_MODEL)}',
                   '-c', 'model_reasoning_effort="none"', '-c', 'web_search="disabled"',
                   '-c', 'history.persistence="none"', '-c', 'feedback.enabled=false',
                   '-c', 'memories.generate_memories=false', '-c', 'memories.use_memories=false']
        for feature in ('apps', 'shell_tool', 'multi_agent', 'plugins', 'view_image',
                        'image_generation', 'code_mode', 'code_mode_host'):
            command += ['--disable', feature]
        self.events = queue.Queue(maxsize=256)
        self.broken = threading.Event()
        self.sequence = 0
        self.process = None
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, cwd=self.work, env=env,
                                            start_new_session=True)
            self.reader = threading.Thread(target=self._read, daemon=True)
            self.reader.start()
            self._rpc('initialize', {'clientInfo': {'name': 'soundinked_worker', 'version': '2.0'},
                                    'capabilities': {'experimentalApi': True}}, time.monotonic() + 30)
            self._send({'method': 'initialized'})
        except Exception:
            self.close()
            raise

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_MESSAGE_BYTES + 1)
                if not line or len(line) > MAX_MESSAGE_BYTES:
                    break
                self.events.put_nowait(json.loads(line))
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            self.broken.set()

    def _send(self, message):
        self.process.stdin.write((json.dumps(message) + '\n').encode())
        self.process.stdin.flush()

    def _next(self, deadline):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('generation_timeout')
            try:
                message = self.events.get(timeout=min(remaining, .1))
            except queue.Empty:
                if self.broken.is_set():
                    raise RuntimeError('generation_failed')
                continue
            if 'id' in message and 'method' in message:
                # There are no host tools or approval flows in this worker.
                self._send({'id': message['id'], 'error': {'code': -32601, 'message': 'Tools disabled'}})
                raise RuntimeError('unexpected_tool_execution')
            return message

    def _rpc(self, method, params, deadline, observe=None):
        self.sequence += 1
        request_id = self.sequence
        self._send({'id': request_id, 'method': method, 'params': params})
        while True:
            message = self._next(deadline)
            if message.get('id') == request_id:
                if 'error' in message:
                    raise RuntimeError(failure_code(message['error']))
                return message['result']
            if observe:
                observe(message)

    def run(self, job, names, timeout):
        schema, prompt = self.helper.prepare_request(job, names)
        deadline = time.monotonic() + timeout
        with tempfile.TemporaryDirectory(prefix='job-', dir=self.work) as cwd:
            started = self._rpc('thread/start', {
                'model': settings.CODEX_MODEL, 'cwd': cwd, 'approvalPolicy': 'never',
                'sandbox': 'read-only', 'ephemeral': True,
                'baseInstructions': 'You are a text-only inference worker for SoundInked. '
                                    'Process only the supplied input. Never execute tools, access files, '
                                    'browse, spawn agents or operate the host. Return structured output.'}, deadline)
            thread_id = started['thread']['id']
            state = {'turn': None, 'usage': {}}

            def observe(message):
                params = message.get('params', {})
                if params.get('threadId') != thread_id:
                    return
                method = message.get('method')
                if method in ('item/started', 'item/completed'):
                    item = params.get('item', {})
                    if item.get('type') not in ('agentMessage', 'userMessage', 'reasoning', 'error', 'contextCompaction'):
                        raise RuntimeError('unexpected_tool_execution')
                elif method == 'thread/tokenUsage/updated':
                    state['usage'] = params['tokenUsage']['total']
                elif method == 'turn/completed':
                    state['turn'] = params['turn']

            try:
                self._rpc('turn/start', {'threadId': thread_id,
                                        'input': [{'type': 'text', 'text': prompt}],
                                        'effort': 'none', 'outputSchema': schema}, deadline, observe)
                while state['turn'] is None:
                    observe(self._next(deadline))
                turn = state['turn']
                if turn['status'] != 'completed':
                    raise RuntimeError(failure_code(turn.get('error')))
                items = turn.get('items', [])
                if any(item.get('type') not in ('agentMessage', 'userMessage', 'reasoning', 'error', 'contextCompaction')
                       for item in items):
                    raise RuntimeError('unexpected_tool_execution')
                texts = [item['text'] for item in items if item.get('type') == 'agentMessage'
                         and item.get('phase') in (None, 'final_answer')]
                if not texts:
                    raise RuntimeError('empty_output')
                output = json.loads(texts[-1])
                usage = {'input_tokens': state['usage'].get('inputTokens', 0),
                         'output_tokens': state['usage'].get('outputTokens', 0)}
                return self.helper.decode_result(output, usage, names)
            finally:
                # Unsubscribing releases the in-memory conversation. Failed or
                # timed-out connections are killed by the pool before reuse.
                if state['turn'] is not None:
                    self._rpc('thread/unsubscribe', {'threadId': thread_id},
                              min(deadline, time.monotonic() + 3))

    def close(self):
        self.broken.set()
        process = self.process
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()
        self.directory.cleanup()

    def alive(self):
        return self.process.poll() is None and not self.broken.is_set()


def resources_allow_growth():
    try:
        memory = next(line for line in Path('/proc/meminfo').read_text().splitlines()
                      if line.startswith('MemAvailable:'))
        available_mb = int(memory.split()[1]) / 1024
        return (available_mb >= settings.CODEX_POOL_MIN_AVAILABLE_MB
                and os.getloadavg()[0] < (os.cpu_count() or 1))
    except (OSError, StopIteration):
        return False


class BackendPool:
    def __init__(self, minimum, maximum, idle_seconds, factory=AppServerProcess,
                 can_grow=resources_allow_growth, interval=1.0):
        if not 1 <= minimum <= maximum <= 8 or idle_seconds <= 0:
            raise ValueError('Invalid Codex pool bounds')
        self.minimum, self.maximum = minimum, maximum
        self.idle_seconds, self.factory, self.can_grow = idle_seconds, factory, can_grow
        self.condition = threading.Condition()
        self.entries = []
        self.starting = self.waiting = self.created = self.retired = self.high_watermark = 0
        self.start_failures = 0
        self.last_start_error = ''
        self.closed = False
        self.stop = threading.Event()
        self.interval = interval
        self.maintainer = threading.Thread(target=self._maintain, daemon=True)
        with self.condition:
            self._grow(minimum)
        self.maintainer.start()

    def _grow(self, target):
        for _ in range(max(0, min(target, self.maximum) - len(self.entries) - self.starting)):
            self.starting += 1
            threading.Thread(target=self._create, daemon=True).start()

    def _desired_size(self):
        demand = sum(entry['busy'] for entry in self.entries) + self.waiting
        target = self.minimum
        while target < demand:
            target *= 2
        return min(target, self.maximum)

    def _create(self):
        backend = None
        try:
            backend = self.factory()
            with self.condition:
                if not self.closed:
                    self.entries.append({'backend': backend, 'busy': False, 'last_used': time.monotonic()})
                    backend = None
                    self.created += 1
                    self.high_watermark = max(self.high_watermark, len(self.entries))
        except Exception as exc:
            with self.condition:
                self.start_failures += 1
                self.last_start_error = type(exc).__name__
        finally:
            if backend is not None:
                backend.close()
            with self.condition:
                self.starting -= 1
                self.condition.notify_all()

    def wait_ready(self, timeout=35):
        deadline = time.monotonic() + timeout
        with self.condition:
            while len(self.entries) < self.minimum:
                remaining = deadline - time.monotonic()
                if self.closed or remaining <= 0:
                    raise RuntimeError('worker_not_ready')
                self.condition.wait(min(.2, remaining))

    def _maintain(self):
        while not self.stop.wait(self.interval):
            remove = []
            with self.condition:
                if self.closed:
                    return
                for entry in list(self.entries):
                    dead = hasattr(entry['backend'], 'alive') and not entry['backend'].alive()
                    idle = (len(self.entries) > self.minimum
                            and time.monotonic() - entry['last_used'] >= self.idle_seconds)
                    if not entry['busy'] and (dead or idle):
                        self.entries.remove(entry)
                        self.retired += 1
                        remove.append(entry['backend'])
                self._grow(self.minimum)
                if self.waiting and self.can_grow():
                    self._grow(self._desired_size())
                self.condition.notify_all()
            for backend in remove:
                backend.close()

    def acquire(self, timeout):
        deadline = time.monotonic() + timeout
        with self.condition:
            self.waiting += 1
            try:
                while not self.closed:
                    for entry in self.entries:
                        if not entry['busy']:
                            entry['busy'] = True
                            return entry
                    if self.can_grow():
                        self._grow(self._desired_size())
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('queue_timeout')
                    self.condition.wait(min(.2, remaining))
                raise RuntimeError('worker_not_ready')
            finally:
                self.waiting -= 1

    def release(self, entry, healthy=True):
        close = None
        with self.condition:
            if entry in self.entries:
                if not healthy or self.closed:
                    self.entries.remove(entry)
                    self.retired += 1
                    close = entry['backend']
                else:
                    entry.update(busy=False, last_used=time.monotonic())
            self.condition.notify_all()
        if close:
            close.close()

    def run(self, job, names, timeout):
        entry = self.acquire(job.get('queue_wait', 300))
        healthy = False
        try:
            result = entry['backend'].run(job, names, timeout)
            healthy = True
            return result
        finally:
            self.release(entry, healthy)

    def status(self):
        with self.condition:
            return {'workers': len(self.entries), 'busy': sum(e['busy'] for e in self.entries),
                    'starting': self.starting, 'waiting': self.waiting,
                    'minimum': self.minimum, 'maximum': self.maximum,
                    'created': self.created, 'retired': self.retired,
                    'start_failures': self.start_failures, 'last_start_error': self.last_start_error,
                    'high_watermark': self.high_watermark}

    def close(self):
        self.stop.set()
        with self.condition:
            self.closed = True
            entries, self.entries = self.entries, []
            self.condition.notify_all()
        for entry in entries:
            entry['backend'].close()
        self.maintainer.join(timeout=2)


class PooledCodexRunner(CodexRunner):
    def __init__(self, binary=None):
        super().__init__(binary)
        self.pools = {}
        try:
            def factory():
                # Seed only from a warm peer using this exact CLI. The desktop
                # app's model cache can belong to another Codex version.
                catalog = None
                for pool in list(self.pools.values()):
                    with pool.condition:
                        for entry in pool.entries:
                            candidate = entry['backend'].work / 'home/models_cache.json'
                            if candidate.is_file():
                                catalog = candidate
                                break
                    if catalog is not None:
                        break
                return AppServerProcess(self.binary, catalog=catalog)
            self.pools['batch'] = BackendPool(settings.CODEX_BATCH_MIN_WORKERS, settings.CODEX_BATCH_MAX_WORKERS,
                                              settings.CODEX_POOL_IDLE_SECONDS, factory)
            self.pools['live'] = BackendPool(settings.CODEX_LIVE_WORKERS, settings.CODEX_LIVE_WORKERS,
                                             settings.CODEX_POOL_IDLE_SECONDS, factory)
            for pool in self.pools.values():
                pool.wait_ready()
        except Exception:
            self.close()
            raise

    def run(self, job, names, timeout):
        lane = job.get('lane', 'live' if job['num_predict'] <= 1024 else 'batch')
        return self.pools[lane].run(job, names, timeout)

    def status(self):
        return {lane: pool.status() for lane, pool in self.pools.items()}

    def close(self):
        for pool in self.pools.values():
            pool.close()

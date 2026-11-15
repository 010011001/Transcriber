"""Private Unix-socket client for the host's signed-in Codex worker.

Keeps the existing generate/chat result contracts so domain prompts, credit
accounting and application-owned tool execution do not change providers.
"""
import json
import socket
import time
import uuid
from pathlib import Path

from app.config import settings
from app.services.exceptions import OllamaProcessorError

MAX_MESSAGE_BYTES = 2 * 1024 * 1024


class CodexWorkerError(OllamaProcessorError):
    """A worker failure, never a reason to silently call another provider."""


def using_codex() -> bool:
    # Source is bind-mounted; old running processes may still hold Settings
    # from before the transport fields were introduced until recreation.
    provider = getattr(settings, "LLM_PROVIDER", "ollama").strip().lower()
    if provider not in ("ollama", "codex"):
        raise ValueError("LLM_PROVIDER must be ollama or codex")
    return provider == "codex"


def read_message(sock, timeout):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while b"\n" not in data:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Codex worker response deadline exceeded")
        sock.settimeout(remaining)
        chunk = sock.recv(min(65536, MAX_MESSAGE_BYTES + 1 - len(data)))
        if not chunk:
            raise CodexWorkerError("Codex worker disconnected before returning a result")
        data.extend(chunk)
        if len(data) > MAX_MESSAGE_BYTES:
            raise CodexWorkerError("Codex worker message exceeds the size limit")
    return json.loads(bytes(data).split(b"\n", 1)[0])


def encode_message(payload):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n"
    if len(data) > MAX_MESSAGE_BYTES:
        raise CodexWorkerError("Codex worker message exceeds the size limit")
    return data


class CodexClient:
    def __init__(self, max_wait=300.0, lane=None):
        if lane not in (None, "batch", "live"):
            raise ValueError("Invalid Codex lane")
        self.max_wait = max(0.0, min(float(max_wait), 300.0))
        self.lane = lane

    def _request(self, payload, timeout):
        path = str(Path(settings.CODEX_WORKER_SOCKET).expanduser())
        inference = payload.get('method') in ('generate', 'chat')
        if inference:
            payload = dict(payload, request_id=payload.get('request_id') or uuid.uuid4().hex)
        deadline, reconnect_deadline = time.monotonic() + timeout, None
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(min(3.0, max(.01, deadline - time.monotonic())))
                    sock.connect(path)
                    sock.sendall(encode_message(payload))
                    result = read_message(sock, max(.01, deadline - time.monotonic()))
                    if inference and isinstance(result, dict) and result.get('code') == 'queue_unavailable':
                        raise CodexWorkerError('Codex queue reconnecting')
                break
            except (OSError, TimeoutError, CodexWorkerError) as exc:
                # A restarted host can recover the same Redis job. Reconnect
                # with its original id rather than submitting another generation.
                reconnect_deadline = reconnect_deadline or min(deadline, time.monotonic() + 15)
                if not inference or time.monotonic() >= reconnect_deadline:
                    raise CodexWorkerError("Codex worker unavailable or timed out") from exc
                time.sleep(.1)
            except ValueError as exc:
                raise CodexWorkerError("Invalid Codex worker response") from exc
        if not isinstance(result, dict) or not result.get("ok"):
            code = result.get("code", "failed") if isinstance(result, dict) else "invalid_response"
            raise CodexWorkerError(f"Codex worker request failed ({code})")
        return result

    def status(self):
        return self._request({"method": "status"}, 3.0)["status"]

    def generate(self, model, prompt, system=None, options=None, **kwargs):
        options = options or {}
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        result = self._infer(messages, None, options)
        return {"response": result["content"],
                "prompt_eval_count": result["input_tokens"],
                "eval_count": result["output_tokens"]}

    def chat(self, model, messages, tools=None, options=None, **kwargs):
        result = self._infer(messages, tools, options or {})
        return {"message": {"content": result["content"],
                            "tool_calls": [{"function": call} for call in result["tool_calls"]]},
                "prompt_eval_count": result["input_tokens"],
                "eval_count": result["output_tokens"]}

    def _infer(self, messages, tools, options):
        budget = max(1, min(int(options.get("num_predict", 4096)), 16384))
        lane = self.lane or ("live" if budget <= 1024 else "batch")
        timeout = (settings.CODEX_LIVE_TIMEOUT_SECONDS if lane == "live"
                   else settings.CODEX_BATCH_TIMEOUT_SECONDS)
        # Scheduling and execution deadlines are independent: text chat uses
        # the scalable pool while retaining an interactive generation budget.
        if getattr(self,'execution_timeout',None) is not None:
            timeout = min(timeout,max(1,float(self.execution_timeout)))
        result = self._request({"method": "chat" if tools else "generate",
                                "messages": messages, "tools": tools or [],
                                "num_predict": budget, "queue_wait": self.max_wait,
                                "timeout": timeout, "lane": lane},
                               self.max_wait + timeout + 5.0)
        return result["result"]


class CodexPool:
    """Compatibility surface for callers that previously requested a key pool."""
    def get_client(self, max_wait=300.0):
        return CodexClient(max_wait)

    def has_capacity(self):
        try:
            status = self.get_client().status()
            return status["ready"] and status["pending"] < status["max_pending"]
        except CodexWorkerError:
            return False

    def get_current_key_index(self):
        return 0

    def report_rate_limited(self, *args, **kwargs):
        pass  # The host owns the shared subscription cooldown, not API keys.

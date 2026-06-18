"""Hermes's own Ollama key pool — independent of the app's OllamaKeyPool singleton."""
import threading
import time
from hermes.config import HermesConfig


class HermesKeyPool:
    def __init__(self, cfg: HermesConfig):
        self._cfg = cfg
        self._keys = list(cfg.ollama_keys)
        self._index = 0
        self._cooldown_until = {}  # key -> epoch seconds
        self._lock = threading.Lock()

    def next_key(self) -> str:
        with self._lock:
            if not self._keys:
                raise RuntimeError("Hermes has no Ollama keys configured (HERMES_OLLAMA_KEY_*).")
            now = time.time()
            for _ in range(len(self._keys)):
                key = self._keys[self._index % len(self._keys)]
                self._index += 1
                if self._cooldown_until.get(key, 0) <= now:
                    return key
            # All keys cooling — return the soonest-available one anyway.
            return min(self._keys, key=lambda k: self._cooldown_until.get(k, 0))

    def report_rate_limited(self, key: str) -> None:
        with self._lock:
            self._cooldown_until[key] = time.time() + self._cfg.cooldown_sec

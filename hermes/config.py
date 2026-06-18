"""Hermes's own configuration loader. Independent of app.config."""
import os
from dataclasses import dataclass, field
from pathlib import Path
import yaml

_CONFIG_PATH = Path(__file__).parent / "config.yaml"


@dataclass
class HermesConfig:
    model: str
    rpm_limit: int
    rpd_limit: int
    cooldown_sec: int
    max_steps: int
    timeout_sec: int
    persona_prompt: str
    ollama_keys: list = field(default_factory=list)
    sentry: dict = field(default_factory=dict)


def _load_keys_from_env() -> list:
    keys = []
    i = 1
    while True:
        val = os.getenv(f"HERMES_OLLAMA_KEY_{i}")
        if not val:
            break
        keys.append(val.strip())
        i += 1
    return keys


def load_config() -> HermesConfig:
    data = yaml.safe_load(_CONFIG_PATH.read_text())
    return HermesConfig(
        model=data["model"],
        rpm_limit=int(data.get("rpm_limit", 60)),
        rpd_limit=int(data.get("rpd_limit", 1000)),
        cooldown_sec=int(data.get("cooldown_sec", 60)),
        max_steps=int(data.get("max_steps", 2)),
        timeout_sec=int(data.get("timeout_sec", 60)),
        persona_prompt=data["persona_prompt"],
        ollama_keys=_load_keys_from_env(),
        sentry=data.get("sentry", {}) or {},
    )

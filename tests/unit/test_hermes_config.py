import pytest
from hermes import config as hermes_config


def test_loads_behavioral_params_from_yaml():
    cfg = hermes_config.load_config()
    assert cfg.model  # non-empty model tag
    assert cfg.max_steps >= 1
    assert cfg.timeout_sec >= 1
    assert len(cfg.persona_prompt) > 0


def test_loads_secret_keys_from_env(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    monkeypatch.setenv("HERMES_OLLAMA_KEY_2", "k2")
    cfg = hermes_config.load_config()
    assert cfg.ollama_keys[:2] == ["k1", "k2"]


def test_missing_keys_yield_empty_list(monkeypatch):
    for i in range(1, 30):
        monkeypatch.delenv(f"HERMES_OLLAMA_KEY_{i}", raising=False)
    cfg = hermes_config.load_config()
    assert cfg.ollama_keys == []

import pytest
from hermes.key_pool import HermesKeyPool
from hermes.config import HermesConfig


def make_cfg(keys):
    return HermesConfig(
        model="m", rpm_limit=60, rpd_limit=1000, cooldown_sec=60,
        max_steps=2, timeout_sec=60, persona_prompt="p", ollama_keys=keys,
    )


def test_round_robins_keys():
    pool = HermesKeyPool(make_cfg(["a", "b"]))
    assert [pool.next_key() for _ in range(4)] == ["a", "b", "a", "b"]


def test_skips_cooled_down_key():
    pool = HermesKeyPool(make_cfg(["a", "b"]))
    pool.report_rate_limited("a")
    assert pool.next_key() == "b"
    assert pool.next_key() == "b"


def test_raises_when_no_keys():
    pool = HermesKeyPool(make_cfg([]))
    with pytest.raises(RuntimeError):
        pool.next_key()

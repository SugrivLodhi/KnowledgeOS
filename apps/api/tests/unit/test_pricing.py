from decimal import Decimal

import pytest

from app.providers import pricing


@pytest.fixture(autouse=True)
def _reset_cache():
    pricing.pricing_table.cache_clear()
    yield
    pricing.pricing_table.cache_clear()


def test_known_model_is_priced() -> None:
    cost, priced = pricing.estimate_cost("text-embedding-3-small", 1_000_000, 0)
    assert priced is True
    assert cost == Decimal("0.02")


def test_unknown_model_records_zero_and_unpriced() -> None:
    cost, priced = pricing.estimate_cost("some-unlisted-model", 1000, 1000)
    assert priced is False
    assert cost == 0


@pytest.mark.parametrize(
    "raw",
    ['{"my-model": [1.0, 4.0]}', '{"my-model": {"input": 1.0, "output": 4.0}}'],
)
def test_env_override_accepts_list_and_object(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("MODEL_PRICING_JSON", raw)
    cost, priced = pricing.estimate_cost("my-model", 1_000_000, 500_000)
    assert priced is True
    assert cost == Decimal("3.0")

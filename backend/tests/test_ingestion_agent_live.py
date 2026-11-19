"""Optional real-LLM smoke test. Skipped unless --run-live is passed."""

import pytest

from app.config import settings
from app.llm import get_llm


@pytest.mark.live
@pytest.mark.integration
def test_live_llm_round_trip():
    provider = get_llm(settings)
    if provider.name == "fake":
        pytest.skip("No real LLM API key configured")
    answer = provider.complete("Reply with exactly: OK")
    assert answer.strip()

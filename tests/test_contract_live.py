import pytest

from elicznik.config import Config
from elicznik.contract import run_contract_checks


def test_contract_live():
    """Live contract check against the real API.

    Skipped automatically when no credentials are available (e.g. in the CI
    test job); run locally with a `.env` or credentials in the environment.
    """
    cfg = Config()
    if not cfg.username or not cfg.password:
        pytest.skip("no credentials available")
    results = run_contract_checks(cfg)
    failures = [(name, reason) for name, ok, reason in results if not ok]
    assert not failures, f"contract checks failed: {failures}"

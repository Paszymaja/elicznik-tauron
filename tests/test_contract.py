import datetime
from pathlib import Path
from unittest.mock import MagicMock

from elicznik.api import Meter
from elicznik.config import Config
from elicznik.contract import (
    _check_chart,
    _check_hourly_csv,
    _check_meters,
    _check_readings,
    _check_register_readings,
    render,
    run_contract_checks,
)
from elicznik.session import LoginError


def _api(**methods):
    api = MagicMock()
    for name, ret in methods.items():
        getattr(api, name).return_value = ret
    return api


DAY = datetime.date(2026, 8, 24)


def test_check_meters_empty():
    api = _api(list_meters=[])
    name, ok, reason = _check_meters(api)
    assert (name, ok) == ("meters", False)
    assert "no metering points" in reason


def test_check_meters_ok():
    api = _api(list_meters=[Meter("1_2_3", "Some name", "G")])
    assert _check_meters(api) == ("meters", True, "")


def test_check_meters_bad_id():
    api = _api(list_meters=[Meter("not-an-id", "Name", "G")])
    name, ok, reason = _check_meters(api)
    assert not ok
    assert "format" in reason


def test_check_meters_empty_name():
    api = _api(list_meters=[Meter("1_2_3", "", "G")])
    _, ok, _ = _check_meters(api)
    assert not ok


def test_check_hourly_csv_missing_column():
    api = _api(export_csv=[{"Data": "2026-08-24 1:00", "Rodzaj": "pobór [kWh]"}])
    _, ok, reason = _check_hourly_csv(api, DAY)
    assert not ok
    assert "missing column" in reason


def test_check_hourly_csv_ok():
    rows = [
        {"Data": "2026-08-24 1:00", "Strefa": "T1", "Wartość": "0,5", "Rodzaj": "pobór [kWh]"},
        {"Data": "2026-08-24 1:00", "Strefa": "T1", "Wartość": "0,0", "Rodzaj": "oddanie [kWh]"},
    ]
    api = _api(export_csv=rows)
    assert _check_hourly_csv(api, DAY) == ("hourly-csv", True, "")


def test_check_hourly_csv_unknown_rodzaj():
    rows = [{"Data": "2026-08-24 1:00", "Strefa": "T1", "Wartość": "0,5", "Rodzaj": "coś innego [kWh]"}]
    api = _api(export_csv=rows)
    _, ok, reason = _check_hourly_csv(api, DAY)
    assert not ok
    assert "Rodzaj" in reason


def test_check_hourly_csv_unparseable_value():
    rows = [{"Data": "2026-08-24 1:00", "Strefa": "T1", "Wartość": "abc", "Rodzaj": "pobór [kWh]"}]
    api = _api(export_csv=rows)
    _, ok, reason = _check_hourly_csv(api, DAY)
    assert not ok
    assert "value" in reason


def test_check_chart_ok():
    api = _api(chart={"success": True, "data": {"values": [0] * 24}})
    assert _check_chart(api, DAY) == ("chart", True, "")


def test_check_chart_wrong_length():
    api = _api(chart={"success": True, "data": {"values": [0] * 10}})
    _, ok, reason = _check_chart(api, DAY)
    assert not ok
    assert "length" in reason


def test_check_chart_success_false():
    api = _api(chart={"success": False, "data": {"values": [0] * 24}})
    _, ok, reason = _check_chart(api, DAY)
    assert not ok
    assert "success" in reason


def test_check_register_readings_ok():
    api = _api(register_readings={"success": True, "data": [{"Date": "x", "C": 1, "JM": "kWh"}]})
    assert _check_register_readings(api, DAY) == ("register-readings", True, "")


def test_check_readings_ok():
    point = {"timestamp": "x", "consumption": 1.0, "generation": 0.0,
             "net_consumption": None, "net_generation": None}
    api = _api(readings=[point])
    assert _check_readings(api, DAY) == ("readings", True, "")


def test_render_contains_no_sensitive_data():
    results = [
        ("meters", False, "meter id does not match the expected format"),
        ("readings", False, "no normalized readings returned"),
    ]
    out = render(results)
    assert "1234567" not in out
    assert "98765432" not in out
    assert "CITY" not in out
    assert "USERNAME" not in out
    assert "0.027" not in out


def test_run_contract_checks_missing_credentials(monkeypatch):
    monkeypatch.delenv("ELICZNIK_USERNAME", raising=False)
    monkeypatch.delenv("ELICZNIK_PASSWORD", raising=False)
    cfg = Config(project_root=Path("/tmp"))
    results = run_contract_checks(cfg)
    assert results[0] == ("login", False, "missing credentials")
    assert all(not ok for _, ok, _ in results)


def test_run_contract_checks_login_error(monkeypatch):
    import elicznik.contract as contract

    monkeypatch.delenv("ELICZNIK_USERNAME", raising=False)
    monkeypatch.delenv("ELICZNIK_PASSWORD", raising=False)

    def _boom(username, password, session_file):
        raise LoginError("Invalid username or password.")

    monkeypatch.setattr(contract, "authenticated_session", _boom)
    cfg = Config(project_root=Path("/tmp"), username="alice", password="secret")
    results = run_contract_checks(cfg)
    assert results[0] == ("login", False, "Invalid username or password.")
    assert all(r[0] != "login" or not r[1] for r in results)

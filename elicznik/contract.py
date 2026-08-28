"""Contract checks for the Tauron eLicznik web API.

Tauron's API is undocumented and can change without notice. These checks probe
the parts of the API this project depends on and report, structurally, whether
each still behaves as expected.

Privacy: check results contain only a check name, a pass/fail flag and a
generic, structural reason — never metering-point identifiers, addresses,
usernames, or energy values.
"""

import datetime
import re

import requests

from .api import ElicznikApi, RODZAJ_MAP
from .config import Config
from .session import LoginError, authenticated_session

METER_ID_RE = re.compile(r"^\d+_\d+_\d+$")

# Names of the checks run after a successful login, in output order.
_CHECK_NAMES = ("meters", "hourly-csv", "chart", "register-readings", "readings")


def _reference_day() -> datetime.date:
    # Use yesterday: a fully-elapsed day, avoiding "today has no data yet".
    return datetime.date.today() - datetime.timedelta(days=1)


def _check_meters(api: ElicznikApi) -> tuple[str, bool, str]:
    try:
        meters = api.list_meters()
    except Exception as exc:
        return "meters", False, f"unexpected error ({type(exc).__name__})"
    if not meters:
        return "meters", False, "no metering points found"
    for meter in meters:
        if not METER_ID_RE.match(meter.meter_id or ""):
            return "meters", False, "meter id does not match the expected format"
        if not meter.name:
            return "meters", False, "meter name is empty"
    return "meters", True, ""


def _check_hourly_csv(api: ElicznikApi, day: datetime.date) -> tuple[str, bool, str]:
    try:
        rows = api.export_csv(day, day, resolution="godzin")
    except Exception as exc:
        return "hourly-csv", False, f"unexpected error ({type(exc).__name__})"
    if not rows:
        return "hourly-csv", False, "no rows returned"
    for key in ("Data", "Wartość", "Rodzaj", "Strefa"):
        if key not in rows[0]:
            return "hourly-csv", False, f"missing column {key!r}"
    for row in rows:
        rodzaj = (row.get("Rodzaj") or "").split(" [", 1)[0]
        if rodzaj not in RODZAJ_MAP:
            return "hourly-csv", False, "unrecognized 'Rodzaj' value"
        data = row.get("Data") or ""
        try:
            date_part, _time_part = data.split(None, 1)
            datetime.datetime.strptime(date_part, "%Y-%m-%d")
        except (ValueError, IndexError):
            return "hourly-csv", False, "unparseable timestamp"
        value = (row.get("Wartość") or "").replace(",", ".").strip()
        if value:
            try:
                float(value)
            except ValueError:
                return "hourly-csv", False, "unparseable value"
    return "hourly-csv", True, ""


def _check_chart(api: ElicznikApi, day: datetime.date) -> tuple[str, bool, str]:
    try:
        data = api.chart("consum", day, day)
    except Exception as exc:
        return "chart", False, f"unexpected error ({type(exc).__name__})"
    if not isinstance(data, dict) or data.get("success") is not True:
        return "chart", False, "success flag is false"
    values = (data.get("data") or {}).get("values")
    if not isinstance(values, list):
        return "chart", False, "missing 'values' list"
    if not 23 <= len(values) <= 25:
        return "chart", False, f"values list has unexpected length ({len(values)})"
    return "chart", True, ""


def _check_register_readings(api: ElicznikApi, day: datetime.date) -> tuple[str, bool, str]:
    try:
        data = api.register_readings(day - datetime.timedelta(days=7), day)
    except Exception as exc:
        return "register-readings", False, f"unexpected error ({type(exc).__name__})"
    if not isinstance(data, dict) or data.get("success") is not True:
        return "register-readings", False, "success flag is false"
    entries = data.get("data")
    if not isinstance(entries, list) or not entries:
        return "register-readings", False, "no reading entries returned"
    for key in ("Date", "C", "JM"):
        if key not in entries[0]:
            return "register-readings", False, f"missing field {key!r}"
    return "register-readings", True, ""


def _check_readings(api: ElicznikApi, day: datetime.date) -> tuple[str, bool, str]:
    try:
        points = api.readings(day, day, resolution="hour")
    except Exception as exc:
        return "readings", False, f"unexpected error ({type(exc).__name__})"
    if not isinstance(points, list) or not points:
        return "readings", False, "no normalized readings returned"
    for key in ("timestamp", "consumption", "generation",
                "net_consumption", "net_generation"):
        if key not in points[0]:
            return "readings", False, f"missing field {key!r}"
    return "readings", True, ""


def run_contract_checks(cfg: Config) -> list[tuple[str, bool, str]]:
    """Run all contract checks and return (name, ok, reason) tuples."""
    results: list[tuple[str, bool, str]] = []

    username = cfg.username
    password = cfg.password
    if not username or not password:
        results.append(("login", False, "missing credentials"))
        for name in _CHECK_NAMES:
            results.append((name, False, "skipped (login failed)"))
        return results

    session = None
    try:
        session, _body = authenticated_session(username, password, cfg.session_file)
        results.append(("login", True, ""))
    except LoginError as exc:
        results.append(("login", False, str(exc)))
    except requests.RequestException as exc:
        results.append(("login", False, f"network error ({type(exc).__name__})"))

    if session is None:
        for name in _CHECK_NAMES:
            results.append((name, False, "skipped (login failed)"))
        return results

    api = ElicznikApi(session)
    day = _reference_day()
    results.append(_check_meters(api))
    results.append(_check_hourly_csv(api, day))
    results.append(_check_chart(api, day))
    results.append(_check_register_readings(api, day))
    results.append(_check_readings(api, day))
    return results


def render(results: list[tuple[str, bool, str]]) -> str:
    lines = [
        f"[{'PASS' if ok else 'FAIL'}] {name}"
        + (f"  ({reason})" if reason else "")
        for name, ok, reason in results
    ]
    passed = sum(1 for _, ok, _ in results if ok)
    lines.append(f"{passed}/{len(results)} passed")
    return "\n".join(lines)

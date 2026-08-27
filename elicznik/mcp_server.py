import datetime
import json
import time

from .api import ElicznikApi, METRICS
from .config import Config
from .session import LoginError, authenticated_session

try:
    from mcp.server import MCPServer
except ImportError:  # pragma: no cover
    raise SystemExit(
        "The MCP server requires the 'mcp' extra. Install with:\n"
        "  uv sync --extra mcp"
    )

mcp = MCPServer("elicznik")

_config = Config()
_api: ElicznikApi | None = None
_api_built_at: float = 0.0

# Re-validate the cached session at most this often so a long-running server
# re-authenticates transparently after the portal session expires.
_SESSION_MAX_AGE_SECONDS = 30 * 60


def _get_api() -> ElicznikApi:
    global _api, _api_built_at
    now = time.monotonic()
    if _api is not None and (now - _api_built_at) < _SESSION_MAX_AGE_SECONDS:
        return _api
    if not _config.username or not _config.password:
        raise RuntimeError(
            "Missing credentials. Set ELICZNIK_USERNAME and ELICZNIK_PASSWORD "
            "in a .env file (see .env.example) or in the environment."
        )
    try:
        session, _body = authenticated_session(
            _config.username, _config.password, _config.session_file
        )
    except LoginError as exc:
        raise RuntimeError(f"eLicznik login failed: {exc}") from exc
    _api = ElicznikApi(session)
    if _config.site:
        _api.select_meter(_config.site)
    _api_built_at = now
    return _api


def _parse_date(value: str) -> datetime.date:
    return datetime.datetime.strptime(value, "%Y-%m-%d").date()


@mcp.tool()
def list_meters() -> str:
    """List the metering points (PPE / points of delivery) available on the
    eLicznik account. Returns meter id, type and display name for each."""
    meters = _get_api().list_meters()
    return json.dumps(
        [{"meter_id": m.meter_id, "meter_type": m.meter_type, "name": m.name}
         for m in meters],
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def get_energy(metric: str, start_date: str, end_date: str,
               resolution: str = "hour") -> str:
    """Fetch energy readings for one metric over an inclusive date range.

    Args:
        metric: one of consumption, generation, net_consumption, net_generation.
        start_date: ISO date (YYYY-MM-DD).
        end_date: ISO date (YYYY-MM-DD).
        resolution: one of hour, day, month, year (default hour).

    Returns JSON with "metric", "sum" (total over the range) and "points" (a
    list of {"timestamp": ISO datetime, "value": float}).
    """
    if metric not in METRICS:
        raise ValueError(f"Unknown metric {metric!r}. Use one of {sorted(METRICS)}.")
    if resolution not in ("hour", "day", "month", "year"):
        raise ValueError(f"Unknown resolution {resolution!r}.")
    _type, field = METRICS[metric]
    points = _get_api().readings(
        _parse_date(start_date), _parse_date(end_date), resolution=resolution
    )
    rows = [
        {"timestamp": p["timestamp"].isoformat(), "value": p[field]}
        for p in points
        if p.get(field) is not None
    ]
    total = round(sum(r["value"] for r in rows), 3)
    return json.dumps(
        {"metric": metric, "sum": total, "points": rows},
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def get_readings(start_date: str, end_date: str, resolution: str = "hour") -> str:
    """Fetch readings for all four metrics (consumption, generation,
    net_consumption, net_generation) over an inclusive date range.

    Args:
        start_date: ISO date (YYYY-MM-DD).
        end_date: ISO date (YYYY-MM-DD).
        resolution: one of hour, day, month, year (default hour).

    Returns JSON: a list of {"timestamp", "consumption", "generation",
    "net_consumption", "net_generation"} (plus "zone" for hourly data).
    """
    if resolution not in ("hour", "day", "month", "year"):
        raise ValueError(f"Unknown resolution {resolution!r}.")
    points = _get_api().readings(
        _parse_date(start_date), _parse_date(end_date), resolution=resolution
    )
    rows = []
    for p in points:
        row = {"timestamp": p["timestamp"].isoformat()}
        for f in ("consumption", "generation", "net_consumption", "net_generation"):
            row[f] = p.get(f)
        if p.get("zone") is not None:
            row["zone"] = p["zone"]
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False, indent=2)


@mcp.tool()
def get_meter_readings(start_date: str, end_date: str,
                       generation: bool = False) -> str:
    """Fetch the energy meter's cumulative register readings (billing readings)
    for a date range.

    Args:
        start_date: ISO date (YYYY-MM-DD).
        end_date: ISO date (YYYY-MM-DD).
        generation: fetch returned-energy readings instead of consumed.

    Returns JSON with a "data" list of {"Date", "C" (cumulative value),
    "JM" (unit), "S1"}.
    """
    data = _get_api().register_readings(
        _parse_date(start_date), _parse_date(end_date), generation=generation
    )
    return json.dumps(data, ensure_ascii=False, indent=2)


def main() -> int:
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

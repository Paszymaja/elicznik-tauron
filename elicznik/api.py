import csv
import datetime
import io
import re
from collections import namedtuple

import requests

from .session import SERVICE_URL

ENERGY_API = f"{SERVICE_URL}/energia/api"
SELECT_METER_API = f"{SERVICE_URL}/ustaw_punkt"
READINGS_API = f"{SERVICE_URL}/odczyty/api"
CSV_API = f"{SERVICE_URL}/energia/do/dane"

TIMEOUT = 30

# Friendly metric name -> (chart API type, normalized field)
METRICS = {
    "consumption": ("consum", "consumption"),
    "generation": ("oze", "generation"),
    "net_consumption": ("netto", "net_consumption"),
    "net_generation": ("netto_oze", "net_generation"),
}

# CSV "Rodzaj" (with the " [kWh]" suffix stripped) -> normalized field
RODZAJ_MAP = {
    "pobór": "consumption",
    "oddanie": "generation",
    "pobrana po zbilansowaniu": "net_consumption",
    "oddana po zbilansowaniu": "net_generation",
}

FIELDS = ["consumption", "generation", "net_consumption", "net_generation"]

RESOLUTIONS = ("hour", "day", "month", "year")

Meter = namedtuple("Meter", "meter_id name meter_type")


class ElicznikApi:
    """Thin client for the Tauron eLicznik (https://elicznik.tauron-dystrybucja.pl)
    web application API. Requires an authenticated `requests.Session`."""

    def __init__(self, session: requests.Session):
        self._session = session

    # -- metering points -----------------------------------------------------

    def list_meters(self) -> list[Meter]:
        resp = self._session.get(SERVICE_URL, timeout=TIMEOUT)
        resp.raise_for_status()
        return _parse_meters(resp.text)

    def select_meter(self, meter_id: str) -> None:
        resp = self._session.post(
            SELECT_METER_API,
            data={"site[client]": meter_id},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()

    # -- raw chart data ------------------------------------------------------

    def chart(self, type_: str, start: datetime.date, end: datetime.date,
              profile: str = "full time") -> dict:
        resp = self._session.post(
            ENERGY_API,
            data={
                "type": type_,
                "from": _fmt(start),
                "to": _fmt(end),
                "profile": profile,
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    # -- meter register readings ---------------------------------------------

    def register_readings(self, start: datetime.date, end: datetime.date,
                          generation: bool = False) -> dict:
        resp = self._session.post(
            READINGS_API,
            data={
                "from": _fmt(start),
                "to": _fmt(end),
                "type": "energia-oddana" if generation else "energia-pobrana",
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    # -- raw CSV export ------------------------------------------------------

    def export_csv(self, start: datetime.date, end: datetime.date,
                   resolution: str = "godzin") -> list[dict]:
        """Download readings as raw parsed CSV rows.

        `resolution` is "godzin" (hourly) or "dzien" (daily)."""
        resp = self._session.get(
            CSV_API,
            params={
                "form[from]": _fmt(start),
                "form[to]": _fmt(end),
                "form[type]": resolution,
                "form[energy][consum]": 1,
                "form[energy][oze]": 1,
                "form[energy][netto]": 1,
                "form[energy][netto_oze]": 1,
                "form[fileType]": "CSV",
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        rows = []
        for rec in csv.DictReader(io.StringIO(resp.text), delimiter=";"):
            rows.append({k.strip(): v.strip() for k, v in rec.items()})
        return rows

    # -- normalized readings -------------------------------------------------

    def readings(self, start: datetime.date, end: datetime.date,
                 resolution: str = "hour") -> list[dict]:
        """Normalized readings for an inclusive date range.

        `resolution` is one of "hour", "day", "month" or "year". Returns a list
        of dicts: {"timestamp", "consumption", "generation", "net_consumption",
        "net_generation", "zone"} (zone only present for hourly data). Missing
        values are None."""
        if resolution not in RESOLUTIONS:
            raise ValueError(f"Unknown resolution {resolution!r}. Use one of {RESOLUTIONS}.")
        if start > end:
            raise ValueError(f"start date ({start}) must not be after end date ({end}).")

        if resolution == "hour":
            raw = self.export_csv(start, end, resolution="godzin")
            points = _pivot(raw, hour=True)
        else:
            raw = self.export_csv(start, end, resolution="dzien")
            points = _pivot(raw, hour=False)

        if resolution in ("month", "year"):
            return _aggregate(points, resolution)
        return sorted(points.values(), key=lambda p: p["timestamp"])


def _fmt(date: datetime.date) -> str:
    return date.strftime("%d.%m.%Y")


def _parse_meters(text: str) -> list[Meter]:
    meters: list[Meter] = []
    for opt in re.finditer(r"<option\b[^>]*>.*?</option>", text, re.DOTALL):
        tag = opt.group(0)
        m_id = re.search(r'value="([\d_]+)"', tag)
        m_type = re.search(r'"type"\s*:\s*"([^"]*)"', tag)
        if m_id is None or m_type is None:
            continue
        name = re.sub(r"<[^>]+>", "", tag).strip()
        meters.append(Meter(m_id.group(1), name, m_type.group(1)))
    return meters


def _parse_value(raw: str) -> float | None:
    try:
        return float(raw.replace(",", "."))
    except (ValueError, AttributeError):
        return None


def _parse_csv_timestamp(data: str, hour: bool) -> datetime.datetime:
    if hour:
        date_part, time_part = data.split()
        dt = datetime.datetime.strptime(date_part, "%Y-%m-%d")
        # The CSV "H:00" labels the hour *ending* at H; shift to a 0-indexed
        # start-of-hour timestamp to match the chart API `values` convention.
        hour_index = int(time_part.split(":")[0]) - 1
        return dt + datetime.timedelta(hours=hour_index)
    return datetime.datetime.strptime(data, "%Y-%m-%d")


def _pivot(rows: list[dict], hour: bool) -> dict[datetime.datetime, dict]:
    points: dict[datetime.datetime, dict] = {}
    for row in rows:
        rodzaj = (row.get("Rodzaj") or "").split(" [", 1)[0]
        field = RODZAJ_MAP.get(rodzaj)
        if field is None:
            continue
        data = row.get("Data") or ""
        try:
            ts = _parse_csv_timestamp(data, hour)
        except (ValueError, IndexError):
            continue
        if ts not in points:
            points[ts] = {
                "timestamp": ts,
                **{f: None for f in FIELDS},
            }
            if hour:
                points[ts]["zone"] = row.get("Strefa") or None
        points[ts][field] = _parse_value(row.get("Wartość", ""))
    return points


def _aggregate(points: dict[datetime.datetime, dict], resolution: str) -> list[dict]:
    groups: dict[datetime.date, dict] = {}
    for ts, point in points.items():
        if resolution == "month":
            key = datetime.date(ts.year, ts.month, 1)
        else:
            key = datetime.date(ts.year, 1, 1)
        g = groups.setdefault(key, {f: None for f in FIELDS})
        for f in FIELDS:
            if point[f] is not None:
                g[f] = (g[f] or 0.0) + point[f]
    return [
        {
            "timestamp": datetime.datetime.combine(k, datetime.time()),
            **{f: (round(g[f], 3) if g[f] is not None else None) for f in FIELDS},
        }
        for k, g in sorted(groups.items())
    ]

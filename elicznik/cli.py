import argparse
import csv
import datetime
import io
import json
import sys

import requests

from .api import ElicznikApi, METRICS
from .config import Config
from .contract import render, run_contract_checks
from .session import LoginError, authenticated_session

RESOLUTIONS = ["hour", "day", "month", "year"]


def _parse_date(value: str) -> datetime.date:
    return datetime.datetime.strptime(value, "%Y-%m-%d").date()


def _client(cfg: Config) -> ElicznikApi:
    cfg.require_credentials()
    assert cfg.username and cfg.password
    session, _body = authenticated_session(
        cfg.username, cfg.password, cfg.session_file
    )
    api = ElicznikApi(session)
    if cfg.site:
        api.select_meter(cfg.site)
    return api


def _cmd_meters(cfg: Config, args) -> int:
    api = _client(cfg)
    meters = api.list_meters()
    if not meters:
        print("No metering points found.")
        return 0
    for m in meters:
        print(f"{m.meter_id}\t{m.meter_type}\t{m.name}")
    return 0


def _cmd_energy(cfg: Config, args) -> int:
    api = _client(cfg)
    _type, field = METRICS[args.metric]
    points = api.readings(args.start, args.end, resolution=args.resolution)
    date_only = args.resolution != "hour"
    rows = [
        (
            p["timestamp"].date().isoformat() if date_only else p["timestamp"].isoformat(),
            p[field],
        )
        for p in points
        if p.get(field) is not None
    ]
    _emit(rows, args.format)
    return 0


def _cmd_readings(cfg: Config, args) -> int:
    api = _client(cfg)
    data = api.register_readings(args.start, args.end, generation=args.generation)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def _cmd_contract_check(cfg: Config, args) -> int:
    results = run_contract_checks(cfg)
    print(render(results))
    return 0 if all(ok for _, ok, _ in results) else 1


def _emit(rows, fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(
            [{"timestamp": ts, "value": v} for ts, v in rows],
            ensure_ascii=False,
            indent=2,
        ))
        return
    if fmt == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["timestamp", "value"])
        for ts, v in rows:
            w.writerow([ts, v])
        print(out.getvalue(), end="")
        return
    width = max((len(str(ts)) for ts, _ in rows), default=0)
    for ts, v in rows:
        print(f"{str(ts):<{width}}  {v}")


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:  # pragma: no cover
        pass

    parser = argparse.ArgumentParser(
        prog="elicznik",
        description="Fetch energy data from Tauron eLicznik.",
    )
    parser.add_argument("--site", help="metering point id (overrides ELICZNIK_SITE)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("meters", help="list available metering points")

    sub.add_parser("contract-check", help="verify the Tauron API contract is intact")

    p_energy = sub.add_parser("energy", help="energy data for a date range")
    p_energy.add_argument("--metric", choices=sorted(METRICS), default="consumption")
    p_energy.add_argument("--resolution", choices=RESOLUTIONS, default="hour")
    p_energy.add_argument("--from", dest="start", type=_parse_date,
                          default=datetime.date.today())
    p_energy.add_argument("--to", dest="end", type=_parse_date,
                          default=datetime.date.today())
    p_energy.add_argument("--format", choices=["table", "csv", "json"], default="table")

    p_readings = sub.add_parser("readings", help="meter register readings")
    p_readings.add_argument("--from", dest="start", type=_parse_date,
                            default=datetime.date.today())
    p_readings.add_argument("--to", dest="end", type=_parse_date,
                            default=datetime.date.today())
    p_readings.add_argument("--generation", action="store_true",
                            help="fetch returned-energy readings instead of consumed")

    args = parser.parse_args(argv)
    cfg = Config()
    if args.site:
        cfg.site = args.site

    try:
        if args.command == "meters":
            return _cmd_meters(cfg, args)
        if args.command == "energy":
            return _cmd_energy(cfg, args)
        if args.command == "readings":
            return _cmd_readings(cfg, args)
        if args.command == "contract-check":
            return _cmd_contract_check(cfg, args)
    except (LoginError, requests.RequestException, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    parser.error(f"unknown command: {args.command}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

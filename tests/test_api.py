import datetime

from elicznik.api import (
    ElicznikApi,
    Meter,
    _aggregate,
    _fmt,
    _parse_csv_timestamp,
    _parse_meters,
    _parse_value,
    _pivot,
)


class FakeResponse:
    def __init__(self, json_data=None, text=""):
        self._json = json_data
        self.text = text

    def json(self):
        return self._json

    def raise_for_status(self):
        pass


class FakeSession:
    def __init__(self, post_json=None, get_text=""):
        self._post_json = post_json
        self._get_text = get_text
        self.posts = []
        self.gets = []

    def post(self, url, data=None, **kwargs):
        self.posts.append((url, data))
        return FakeResponse(json_data=self._post_json)

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return FakeResponse(text=self._get_text)


METER_HTML = (
    '<select><option value="123456_123_123" '
    'data-data=\'{"type": "G"}\'>My home</option>'
    '<option value="999999_999_999" data-data=\'{"type": "WO"}\'>Business</option></select>'
)

HOURLY_CSV = (
    "Data;Strefa;Wartość;Rodzaj;Status\n"
    "2026-08-24 19:00;T2;0,021;pobór [kWh];licznik\n"
    "2026-08-24 19:00;T2;0,000;oddanie [kWh];licznik\n"
    "2026-08-24 20:00;T3;0,006;pobór [kWh];licznik\n"
    "2026-08-24 20:00;T3;0,010;oddanie [kWh];licznik\n"
)

DAILY_CSV = (
    "Data;Wartość;Rodzaj\n"
    "2026-08-01;0,500;pobór [kWh]\n"
    "2026-08-01;0,200;oddanie [kWh]\n"
    "2026-08-02;0,300;pobór [kWh]\n"
)


def test_parse_meters():
    meters = _parse_meters(METER_HTML)
    assert meters == [
        Meter("123456_123_123", "My home", "G"),
        Meter("999999_999_999", "Business", "WO"),
    ]


def test_fmt():
    assert _fmt(datetime.date(2026, 8, 5)) == "05.08.2026"


def test_parse_value():
    assert _parse_value("0,021") == 0.021
    assert _parse_value("") is None


def test_parse_csv_timestamp_hour():
    assert _parse_csv_timestamp("2026-08-24 19:00", hour=True) == (
        datetime.datetime(2026, 8, 24, 18, 0)
    )


def test_parse_csv_timestamp_day():
    assert _parse_csv_timestamp("2026-08-24", hour=False) == (
        datetime.datetime(2026, 8, 24, 0, 0)
    )


def test_select_meter():
    s = FakeSession()
    api = ElicznikApi(s)
    api.select_meter("123456_123_123")
    url, data = s.posts[0]
    assert url.endswith("/ustaw_punkt")
    assert data == {"site[client]": "123456_123_123"}


def test_chart_posts_expected_payload():
    s = FakeSession(post_json={"success": True, "data": {"values": [1.0]}})
    api = ElicznikApi(s)
    result = api.chart("consum", datetime.date(2026, 8, 5), datetime.date(2026, 8, 5))
    url, data = s.posts[0]
    assert url.endswith("/energia/api")
    assert data == {"type": "consum", "from": "05.08.2026", "to": "05.08.2026", "profile": "full time"}
    assert result == {"success": True, "data": {"values": [1.0]}}


def test_readings_hourly():
    api = ElicznikApi(FakeSession(get_text=HOURLY_CSV))
    points = api.readings(datetime.date(2026, 8, 24), datetime.date(2026, 8, 24), resolution="hour")
    assert points == [
        {
            "timestamp": datetime.datetime(2026, 8, 24, 18, 0),
            "consumption": 0.021,
            "generation": 0.0,
            "net_consumption": None,
            "net_generation": None,
            "zone": "T2",
        },
        {
            "timestamp": datetime.datetime(2026, 8, 24, 19, 0),
            "consumption": 0.006,
            "generation": 0.010,
            "net_consumption": None,
            "net_generation": None,
            "zone": "T3",
        },
    ]


def test_readings_daily():
    api = ElicznikApi(FakeSession(get_text=DAILY_CSV))
    points = api.readings(datetime.date(2026, 8, 1), datetime.date(2026, 8, 2), resolution="day")
    assert points[0] == {
        "timestamp": datetime.datetime(2026, 8, 1, 0, 0),
        "consumption": 0.5,
        "generation": 0.2,
        "net_consumption": None,
        "net_generation": None,
    }
    assert points[1]["timestamp"] == datetime.datetime(2026, 8, 2, 0, 0)
    assert points[1]["consumption"] == 0.3


def test_aggregate_month():
    pts = {
        datetime.datetime(2026, 8, 1): {"timestamp": datetime.datetime(2026, 8, 1), "consumption": 1.0, "generation": None, "net_consumption": None, "net_generation": None},
        datetime.datetime(2026, 8, 2): {"timestamp": datetime.datetime(2026, 8, 2), "consumption": 2.0, "generation": None, "net_consumption": None, "net_generation": None},
        datetime.datetime(2026, 9, 1): {"timestamp": datetime.datetime(2026, 9, 1), "consumption": 3.0, "generation": None, "net_consumption": None, "net_generation": None},
    }
    out = _aggregate(pts, "month")
    assert out[0]["timestamp"] == datetime.datetime(2026, 8, 1)
    assert out[0]["consumption"] == 3.0
    assert out[1]["timestamp"] == datetime.datetime(2026, 9, 1)
    assert out[1]["consumption"] == 3.0


def test_aggregate_year():
    pts = {
        datetime.datetime(2026, 3, 1): {"timestamp": datetime.datetime(2026, 3, 1), "consumption": 1.0, "generation": None, "net_consumption": None, "net_generation": None},
        datetime.datetime(2027, 1, 1): {"timestamp": datetime.datetime(2027, 1, 1), "consumption": 2.0, "generation": None, "net_consumption": None, "net_generation": None},
    }
    out = _aggregate(pts, "year")
    assert out[0]["timestamp"] == datetime.datetime(2026, 1, 1)
    assert out[0]["consumption"] == 1.0
    assert out[1]["timestamp"] == datetime.datetime(2027, 1, 1)
    assert out[1]["consumption"] == 2.0


def test_pivot_ignores_unknown_rodzaj():
    rows = [{"Data": "2026-08-24", "Wartość": "1,0", "Rodzaj": "coś [kWh]"}]
    assert _pivot(rows, hour=False) == {}


def test_pivot_skips_malformed_data():
    rows = [
        {"Data": "garbage", "Wartość": "1,0", "Rodzaj": "pobór [kWh]"},
        {"Data": "2026-08-24", "Wartość": "2,0", "Rodzaj": "pobór [kWh]"},
    ]
    points = _pivot(rows, hour=False)
    assert len(points) == 1
    ts = list(points)[0]
    assert points[ts]["consumption"] == 2.0


def test_readings_rejects_unknown_resolution():
    api = ElicznikApi(FakeSession())
    try:
        api.readings(datetime.date(2026, 8, 1), datetime.date(2026, 8, 2), resolution="foo")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_readings_rejects_start_after_end():
    api = ElicznikApi(FakeSession())
    try:
        api.readings(datetime.date(2026, 8, 2), datetime.date(2026, 8, 1))
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")

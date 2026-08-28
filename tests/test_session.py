import json

from requests.cookies import RequestsCookieJar

from elicznik import session as session_mod
from elicznik.session import (
    LoginError,
    _landing_if_valid,
    authenticated_session,
    load_cached_cookies,
    login,
    save_cookies,
    session_is_valid,
)


class FakeResponse:
    def __init__(self, text="", url="", status_code=200):
        self.text = text
        self.url = url
        self.status_code = status_code
        self.cookies = {}


class FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.cookies = RequestsCookieJar()
        self.headers = {}
        self.hooks = {"response": []}
        self.posted = []

    def get(self, url, **kwargs):
        return self._responses.pop(0)

    def post(self, url, data=None, **kwargs):
        self.posted.append((url, data))
        return self._responses.pop(0)


LOGIN_FORM_HTML = (
    '<html><form id="kc-form-login" action="https://logowanie.tauron-dystrybucja.pl/'
    'realms/ext/login-actions/authenticate?session_code=abc&amp;execution=1" '
    'method="post"></form></html>'
)

LOGIN_FORM_HTML_ACTION_FIRST = (
    '<html><form action="https://logowanie.tauron-dystrybucja.pl/'
    'realms/ext/login-actions/authenticate?session_code=xyz&amp;execution=2" '
    'id="kc-form-login" method="post"></form></html>'
)


def test_login_extracts_form_and_posts_credentials():
    s = FakeSession([
        FakeResponse(text=LOGIN_FORM_HTML, url="https://logowanie.tauron-dystrybucja.pl/login"),
        FakeResponse(text="welcome alice"),
    ])
    body = login(s, "alice", "secret")
    assert body == "welcome alice"
    url, data = s.posted[0]
    assert url == ("https://logowanie.tauron-dystrybucja.pl/realms/ext/"
                   "login-actions/authenticate?session_code=abc&execution=1")
    assert data == {"username": "alice", "password": "secret", "credentialId": ""}


def test_login_form_action_before_id():
    s = FakeSession([
        FakeResponse(text=LOGIN_FORM_HTML_ACTION_FIRST),
        FakeResponse(text="welcome alice"),
    ])
    body = login(s, "alice", "secret")
    assert body == "welcome alice"
    url, data = s.posted[0]
    assert url == ("https://logowanie.tauron-dystrybucja.pl/realms/ext/"
                   "login-actions/authenticate?session_code=xyz&execution=2")


def test_login_missing_form_raises():
    s = FakeSession([FakeResponse(text="<html>no form</html>")])
    try:
        login(s, "alice", "secret")
    except LoginError:
        pass
    else:
        raise AssertionError("expected LoginError")


def test_login_invalid_credentials_raises():
    s = FakeSession([
        FakeResponse(text=LOGIN_FORM_HTML),
        FakeResponse(text='<form id="kc-form-login" action="x">'),
    ])
    try:
        login(s, "alice", "wrong")
    except LoginError:
        pass
    else:
        raise AssertionError("expected LoginError")


def test_login_too_many_attempts_raises():
    s = FakeSession([
        FakeResponse(text=LOGIN_FORM_HTML),
        FakeResponse(text="Przekroczono maksymalną liczbę logowań."),
    ])
    try:
        login(s, "alice", "secret")
    except LoginError:
        pass
    else:
        raise AssertionError("expected LoginError")


def test_load_cached_cookies(tmp_path):
    f = tmp_path / "session.json"
    f.write_text(json.dumps([
        {"name": "a", "value": "1", "domain": "x", "path": "/"},
        {"name": "b", "value": "", "domain": "x", "path": "/"},
        {"name": "c", "value": "3", "domain": "x", "path": "/"},
    ]))
    assert load_cached_cookies(f) == [
        {"name": "a", "value": "1", "domain": "x", "path": "/"},
        {"name": "c", "value": "3", "domain": "x", "path": "/"},
    ]


def test_load_cached_cookies_missing(tmp_path):
    assert load_cached_cookies(tmp_path / "nope.json") == []


def test_load_cached_cookies_invalid(tmp_path):
    f = tmp_path / "session.json"
    f.write_text("{oops")
    assert load_cached_cookies(f) == []


def test_load_cached_cookies_non_list(tmp_path):
    f = tmp_path / "session.json"
    f.write_text('{"a": "1"}')
    assert load_cached_cookies(f) == []


def test_save_cookies_writes_list(tmp_path):
    from requests.cookies import RequestsCookieJar

    s = FakeSession([])
    s.cookies = RequestsCookieJar()
    s.cookies.set("PHPSESSID", "abc", domain="elicznik.tauron-dystrybucja.pl")
    f = tmp_path / "session.json"
    save_cookies(s, f)
    saved = json.loads(f.read_text())
    assert saved == [
        {"name": "PHPSESSID", "value": "abc",
         "domain": "elicznik.tauron-dystrybucja.pl", "path": "/"}
    ]


def test_save_cookies_restricts_permissions(tmp_path):
    from requests.cookies import RequestsCookieJar

    s = FakeSession([])
    s.cookies = RequestsCookieJar()
    s.cookies.set("PHPSESSID", "abc", domain="elicznik.tauron-dystrybucja.pl")
    f = tmp_path / "session.json"
    save_cookies(s, f)
    assert (f.stat().st_mode & 0o777) == 0o600


def test_authenticated_session_reuses_valid_cookies(tmp_path, monkeypatch):
    from requests.cookies import RequestsCookieJar

    f = tmp_path / "session.json"
    f.write_text(json.dumps([
        {"name": "PHPSESSID", "value": "abc",
         "domain": "elicznik.tauron-dystrybucja.pl", "path": "/"}
    ]))

    monkeypatch.setattr(
        session_mod, "_landing_if_valid", lambda s, u: "welcome alice"
    )
    s = FakeSession([FakeResponse(text="welcome alice")])
    s.cookies = RequestsCookieJar()
    monkeypatch.setattr(session_mod, "_build_session", lambda: s)

    sess, body = authenticated_session("alice", "secret", f)
    assert body == "welcome alice"
    assert s.posted == []
    assert sess.cookies.get("PHPSESSID") == "abc"


def test_landing_if_valid_ok():
    s = FakeSession([FakeResponse(text="welcome alice", status_code=200)])
    assert _landing_if_valid(s, "alice") == "welcome alice"


def test_landing_if_valid_redirect_is_invalid():
    s = FakeSession([FakeResponse(text="", status_code=302)])
    assert _landing_if_valid(s, "alice") is None


def test_landing_if_valid_username_missing():
    s = FakeSession([FakeResponse(text="no user here", status_code=200)])
    assert _landing_if_valid(s, "alice") is None


def test_session_is_valid():
    s = FakeSession([FakeResponse(text="hello alice", status_code=200)])
    assert session_is_valid(s, "alice") is True

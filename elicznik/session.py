import json
import os
import re
import ssl
from pathlib import Path

import requests
from urllib3 import poolmanager

from ._version import __version__

LOGIN_URL = "https://logowanie.tauron-dystrybucja.pl/login"
SERVICE_URL = "https://elicznik.tauron-dystrybucja.pl"
BLOCK_URL = "https://elicznik.tauron-dystrybucja.pl/blokada"


class LoginError(RuntimeError):
    """Raised when authentication fails or the account is blocked."""


# Workaround for https://github.com/psf/requests/issues/4775 — the eLicznik
# servers negotiate a cipher suite that Python's default OpenSSL policy rejects.
class TLSAdapter(requests.adapters.HTTPAdapter):
    def init_poolmanager(self, connections, maxsize, block=False):
        ctx = ssl.create_default_context()
        ctx.set_ciphers("DEFAULT@SECLEVEL=1")
        self.poolmanager = poolmanager.PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            ssl_version=ssl.PROTOCOL_TLS,
            ssl_context=ctx,
        )


def _handle_ban_and_auth(resp: requests.Response, *args, **kwargs):
    if resp.url == BLOCK_URL:
        raise LoginError("Account has been blocked by Tauron (too many logins?).")


def _build_session() -> requests.Session:
    session = requests.Session()
    session.hooks = {"response": [_handle_ban_and_auth]}
    session.mount("https://", TLSAdapter())
    session.headers.update(
        {
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "pl",
            "User-Agent": f"elicznik-tauron/{__version__} (+https://github.com/Paszymaja/elicznik-tauron)",
        }
    )
    return session


def login(session: requests.Session, username: str, password: str) -> str:
    """Log into eLicznik via Keycloak and return the response body of the
    landing page (used to parse the list of metering points)."""
    r1 = session.get(
        f"{LOGIN_URL}?service={SERVICE_URL}",
        allow_redirects=True,
        timeout=30,
    )

    form_match = re.search(r'<form[^>]*id="kc-form-login"[^>]*>', r1.text)
    if form_match is None:
        raise LoginError("Keycloak login form not found (service changed?).")

    action_match = re.search(r'action="([^"]+)"', form_match.group(0))
    if action_match is None:
        raise LoginError("Keycloak login form has no action URL (service changed?).")

    form_action = action_match.group(1).replace("&amp;", "&")

    r2 = session.post(
        form_action,
        data={"username": username, "password": password, "credentialId": ""},
        allow_redirects=True,
        timeout=30,
    )

    if "Przekroczono maksymalną liczbę logowań." in r2.text:
        raise LoginError("Too many login attempts.")
    if 'id="kc-form-login"' in r2.text or "Login lub has" in r2.text:
        raise LoginError("Invalid username or password.")

    return r2.text


def _landing_if_valid(session: requests.Session, username: str) -> str | None:
    """Return the landing-page body if the session is still authenticated,
    otherwise None."""
    try:
        resp = session.get(SERVICE_URL, allow_redirects=False, timeout=30)
    except requests.RequestException:
        return None
    if resp.status_code in (301, 302, 303, 307, 308):
        return None
    text = resp.text
    if username in text or username.upper() in text.upper():
        return text
    return None


def session_is_valid(session: requests.Session, username: str) -> bool:
    return _landing_if_valid(session, username) is not None


def load_cached_cookies(session_file: Path) -> list[dict]:
    if not session_file.exists():
        return []
    try:
        with open(session_file) as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [c for c in data if isinstance(c, dict) and c.get("name") and c.get("value")]


def save_cookies(session: requests.Session, session_file: Path) -> None:
    cookies = [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in session.cookies
    ]
    if not cookies:
        return
    try:
        # The session file holds live auth cookies — keep it owner-readable only.
        fd = os.open(session_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(cookies, f, indent=2)
        os.chmod(session_file, 0o600)
    except OSError:
        # Session caching is best-effort (e.g. read-only containers); a failed
        # write must not break an otherwise successful login.
        pass


def authenticated_session(username: str, password: str, session_file: Path) -> tuple[requests.Session, str]:
    """Return a logged-in requests.Session and the landing-page body.

    Reuses cached session cookies when they are still valid, otherwise performs
    a full Keycloak login.
    """
    session = _build_session()
    for cookie in load_cached_cookies(session_file):
        session.cookies.set(
            cookie["name"],
            cookie["value"],
            domain=cookie.get("domain", ""),
            path=cookie.get("path", "/"),
        )

    if session.cookies:
        body = _landing_if_valid(session, username)
        if body is not None:
            return session, body

    body = login(session, username, password)
    save_cookies(session, session_file)
    return session, body

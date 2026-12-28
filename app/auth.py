"""Sign-in sessions for the optional built-in login.

Browsers get a signed cookie from the sign-in page. Monitors and scripts keep using Basic Auth.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from time import monotonic, time

from fastapi import Request, Response


COOKIE_NAME = "sakurarr_session"
SESSION_SECONDS = 7 * 24 * 3600
RENEW_BELOW_SECONDS = SESSION_SECONDS - 3600
MAX_FAILURES = 10
FAILURE_WINDOW_SECONDS = 5 * 60
# The sign-in page and the Home Screen app need these before anyone has signed in.
PUBLIC_PATHS = {
    "/login",
    "/logout",
    "/sw.js",
    "/static/manifest.webmanifest",
    "/static/offline.html",
    "/static/styles.css",
    "/static/js/login.js",
    "/static/js/offline.js",
    "/static/js/pose.js",
}
PUBLIC_PREFIXES = ("/static/fonts/", "/static/branding/")

_failures: dict[tuple[str, str], list[float]] = {}


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or (path.startswith(PUBLIC_PREFIXES) and ".." not in path)


def is_browser(request: Request) -> bool:
    """Browsers send Sec-Fetch-Mode over HTTPS and localhost, which monitors and scripts do not."""
    return "sec-fetch-mode" in request.headers


def looks_like_browser(request: Request) -> bool:
    """Also catches browsers on plain HTTP home addresses, where Sec-Fetch-Mode is missing."""
    return is_browser(request) or request.headers.get("user-agent", "").startswith("Mozilla/")


def wants_page(request: Request) -> bool:
    return request.method in {"GET", "HEAD"} and "text/html" in request.headers.get("accept", "")


def credentials_match(username: str, password: str, expected_username: str, expected_password: str) -> bool:
    name_matches = hmac.compare_digest(username.encode(), expected_username.encode())
    password_matches = hmac.compare_digest(password.encode(), expected_password.encode())
    return name_matches and password_matches


def read_basic_header(header: str) -> tuple[str, str] | None:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        username, separator, password = base64.b64decode(encoded, validate=True).decode().partition(":")
    except ValueError:
        return None
    return (username, password) if separator else None


def load_secret(data_dir: Path) -> bytes:
    """Return the key that signs sessions, creating it once so that restarts keep people signed in."""
    path = data_dir / "session.key"
    try:
        saved = path.read_bytes()
        if len(saved) >= 32:
            return saved
    except FileNotFoundError:
        pass
    secret = secrets.token_bytes(32)
    data_dir.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(secret)
    temporary.replace(path)
    return secret


def _sign(payload: str, secret: bytes, username: str, password: str) -> str:
    # The username and password are part of the key, so changing either signs everyone out.
    key = hmac.new(secret, f"{len(username)}:{username}{password}".encode(), hashlib.sha256).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_session(secret: bytes, username: str, password: str, remember: bool) -> str:
    payload = f"{int(time()) + SESSION_SECONDS}.{int(remember)}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(payload, secret, username, password)}"


def read_session(token: str, secret: bytes, username: str, password: str) -> tuple[int, bool] | None:
    """Return the seconds left and the Remember me choice, or None when the session is not valid."""
    payload, _, signature = token.rpartition(".")
    expected = _sign(payload, secret, username, password)
    if not payload or not hmac.compare_digest(signature.encode(), expected.encode()):
        return None
    expires, remember, _ = payload.split(".")
    seconds_left = int(expires) - int(time())
    return (seconds_left, remember == "1") if seconds_left > 0 else None


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return (forwarded or request.url.scheme) == "https"


def set_session_cookie(request: Request, response: Response, token: str, remember: bool) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_SECONDS if remember else None,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
    )


def clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax", secure=_is_https(request))


def is_cross_site(request: Request) -> bool:
    return request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}


def _client(request: Request) -> str:
    # The last address is the one added by the nearest proxy; earlier ones can be made up.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or (request.client.host if request.client else "")


def too_many_failures(request: Request, kind: str) -> bool:
    now = monotonic()
    for key, times in list(_failures.items()):
        recent = [failed for failed in times if now - failed < FAILURE_WINDOW_SECONDS]
        if recent:
            _failures[key] = recent
        else:
            del _failures[key]
    return len(_failures.get((kind, _client(request)), [])) >= MAX_FAILURES


def record_failure(request: Request, kind: str) -> None:
    _failures.setdefault((kind, _client(request)), []).append(monotonic())


def forget_failures(request: Request, kind: str) -> None:
    _failures.pop((kind, _client(request)), None)

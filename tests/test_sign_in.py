from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app import auth, main
from tests.test_reliability import library, request  # noqa: F401


PAGE = {"Accept": "text/html,*/*", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none"}
FETCH = {"Accept": "*/*", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"}
RIGHT = {"username": "reader", "password": "päss:word", "remember": "on"}
BASIC = {"Authorization": httpx.BasicAuth("reader", "päss:word")._auth_header}


@pytest.fixture(autouse=True)
def login_on(library: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: F811
    monkeypatch.setattr(main, "AUTH_USERNAME", "reader")
    monkeypatch.setattr(main, "AUTH_PASSWORD", "päss:word")
    main.session_secret.cache_clear()
    auth._failures.clear()
    yield
    main.session_secret.cache_clear()
    auth._failures.clear()


def sign_in(**changes: str) -> httpx.Response:
    form = {name: value for name, value in {**RIGHT, **changes}.items() if value}
    return request("POST", "/login", data=form, headers=PAGE)


def cookie(response: httpx.Response) -> dict[str, str]:
    return {"Cookie": f"{auth.COOKIE_NAME}={response.cookies[auth.COOKIE_NAME]}"}


def test_browser_goes_to_sign_in_page_without_a_popup() -> None:
    page = request("GET", "/", headers=PAGE)
    assert (page.status_code, page.headers["location"]) == (303, "/login")
    data = request("GET", "/api/series", headers=FETCH)
    assert data.status_code == 401
    assert "www-authenticate" not in data.headers
    plain_http = request("GET", "/api/series", headers={"User-Agent": "Mozilla/5.0"})
    assert "www-authenticate" not in plain_http.headers


def test_sign_in_opens_the_app_and_log_out_closes_it() -> None:
    signed_in = sign_in()
    assert (signed_in.status_code, signed_in.headers["location"]) == (303, "/")
    settings = signed_in.headers["set-cookie"].lower()
    assert "httponly" in settings and "samesite=lax" in settings and "max-age=604800" in settings
    assert "secure" not in settings
    assert request("GET", "/", headers=PAGE | cookie(signed_in)).status_code == 200
    assert request("GET", "/api/series", headers=FETCH | cookie(signed_in)).status_code == 200
    signed_out = request("POST", "/logout", headers=PAGE | cookie(signed_in))
    assert signed_out.headers["location"] == "/login"
    assert "max-age=0" in signed_out.headers["set-cookie"].lower()


def test_cookie_is_secure_over_https_and_short_without_remember_me() -> None:
    form = {"username": "reader", "password": "päss:word"}
    response = request("POST", "/login", data=form, headers=PAGE | {"X-Forwarded-Proto": "https"})
    settings = response.headers["set-cookie"].lower()
    assert "secure" in settings
    assert "max-age" not in settings and "expires" not in settings


@pytest.mark.parametrize("changes", [{"password": "nope"}, {"username": "other"}, {"password": ""}])
def test_wrong_sign_in_is_refused(changes: dict[str, str]) -> None:
    response = sign_in(**changes)
    assert response.headers["location"] == "/login?error=wrong"
    assert "set-cookie" not in response.headers


def test_too_many_wrong_passwords_have_to_wait() -> None:
    for _ in range(auth.MAX_FAILURES):
        sign_in(password="nope")
    assert sign_in().headers["location"] == "/login?error=wait"
    # The monitor signs in its own way and is not held up by it.
    assert request("GET", "/", headers=BASIC).status_code == 200


def test_monitors_keep_using_basic_auth() -> None:
    kuma = {"Accept": "text/html,*/*", "User-Agent": "Uptime-Kuma/2.0"}
    assert request("GET", "/", headers=kuma | BASIC).status_code == 200
    wrong = {"Authorization": httpx.BasicAuth("reader", "nope")._auth_header}
    refused = request("GET", "/", headers=kuma | wrong)
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"].startswith("Basic")


def test_password_kept_by_the_old_popup_does_not_undo_log_out() -> None:
    assert request("GET", "/", headers=PAGE | BASIC).headers["location"] == "/login"
    assert request("GET", "/api/series", headers=FETCH | BASIC).status_code == 401


def test_session_survives_restart_but_not_a_password_change(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = FETCH | cookie(sign_in())
    main.session_secret.cache_clear()
    assert request("GET", "/api/series", headers=headers).status_code == 200
    monkeypatch.setattr(main, "AUTH_PASSWORD", "changed")
    assert request("GET", "/api/series", headers=headers).status_code == 401


def test_changed_expired_and_broken_sessions_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    token = sign_in().cookies[auth.COOKIE_NAME]
    expires, rest = token.split(".", 1)
    for bad in (f"{int(expires) + 60}.{rest}", token[:-1], "", ".", "a.b.c.d"):
        response = request("GET", "/api/series", headers=FETCH | {"Cookie": f"{auth.COOKIE_NAME}={bad}"})
        assert response.status_code == 401
    now = auth.time()
    monkeypatch.setattr(auth, "time", lambda: now + auth.SESSION_SECONDS + 1)
    response = request("GET", "/api/series", headers=FETCH | {"Cookie": f"{auth.COOKIE_NAME}={token}"})
    assert response.status_code == 401


def test_session_is_renewed_while_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = FETCH | cookie(sign_in())
    assert "set-cookie" not in request("GET", "/api/series", headers=headers).headers
    now = auth.time()
    monkeypatch.setattr(auth, "time", lambda: now + 2 * 3600)
    renewed = request("GET", "/api/series", headers=headers)
    assert renewed.status_code == 200
    assert "max-age=604800" in renewed.headers["set-cookie"].lower()


def test_sign_in_page_is_open_and_skipped_when_not_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    page = request("GET", "/login", headers=PAGE)
    assert page.status_code == 200 and "Remember me" in page.text
    assert request("GET", "/login", headers=PAGE | cookie(sign_in())).headers["location"] == "/"
    assert request("GET", "/api/status", headers=BASIC).json()["login_enabled"] is True
    monkeypatch.setattr(main, "AUTH_USERNAME", "")
    assert request("GET", "/login", headers=PAGE).headers["location"] == "/"
    assert request("GET", "/api/status").json()["login_enabled"] is False


def test_other_sites_cannot_sign_in_or_out() -> None:
    other = PAGE | {"Sec-Fetch-Site": "cross-site"}
    assert request("POST", "/login", data=RIGHT, headers=other).status_code == 403
    assert request("POST", "/logout", headers=other).status_code == 403


def test_only_sign_in_files_are_open() -> None:
    assert request("GET", "/static/styles.css", headers=FETCH).status_code == 200
    assert request("GET", "/static/branding/sakurarr-mark.svg", headers=FETCH).status_code == 200
    for path in ("/static/js/main.js", "/static/index.html", "/static/branding/../index.html", "/docs"):
        assert request("GET", path, headers=FETCH).status_code == 401
    assert request("GET", "/static/branding/%2e%2e/index.html", headers=FETCH).status_code == 401

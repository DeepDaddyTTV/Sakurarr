from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import pytest

from app import auth, main
from tests.test_reliability import library, request  # noqa: F401

STATIC = Path(main.__file__).parent / "static"


@pytest.fixture(autouse=True)
def login_on(library: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: F811
    """Devices fetch these files without a session, so every test runs with the login on."""
    monkeypatch.setattr(main, "AUTH_USERNAME", "reader")
    monkeypatch.setattr(main, "AUTH_PASSWORD", "password")
    main.session_secret.cache_clear()
    auth._failures.clear()
    yield
    main.session_secret.cache_clear()
    auth._failures.clear()


def png_size(content: bytes) -> tuple[int, int, int]:
    assert content.startswith(b"\x89PNG")
    return struct.unpack(">IIBB", content[16:26])[:2] + (content[25],)


def test_manifest_opens_the_app_from_the_home_screen() -> None:
    response = request("GET", "/static/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = json.loads(response.text)
    assert (manifest["name"], manifest["start_url"], manifest["scope"], manifest["display"]) == ("Sakurarr", "/", "/", "standalone")
    assert "maskable" in {icon.get("purpose") for icon in manifest["icons"]}
    for icon in manifest["icons"]:
        image = request("GET", icon["src"])
        assert image.status_code == 200
        width, height, _ = png_size(image.content)
        assert f"{width}x{height}" == icon["sizes"]


def test_logo_files_have_no_line_down_the_middle() -> None:
    logos = sorted((STATIC / "branding").glob("*.svg"))
    assert len(logos) == 4
    for logo in logos:
        assert "stroke" not in logo.read_text(encoding="utf-8"), logo.name


@pytest.mark.parametrize("page", ["index.html", "login.html"])
def test_pages_link_the_icon_and_manifest(page: str) -> None:
    markup = (STATIC / page).read_text(encoding="utf-8")
    assert 'rel="manifest" href="/static/manifest.webmanifest"' in markup
    icon = request("GET", re.search(r'rel="apple-touch-icon" href="([^"]+)"', markup)[1])
    width, height, color_type = png_size(icon.content)
    assert (width, height) == (180, 180)
    assert color_type == 2, "iOS paints transparent icons black"


def test_offline_page_and_everything_it_needs_load_without_a_session() -> None:
    worker = request("GET", "/sw.js")
    assert worker.status_code == 200
    assert worker.headers["content-type"].startswith("text/javascript")
    assert worker.headers["cache-control"] == "no-cache"
    kept = {"/static/offline.html", *re.findall(r'"(/static/[^"]+)"', worker.text)}
    page = (STATIC / "offline.html").read_text(encoding="utf-8")
    needed = set(re.findall(r'(?:href|src)="(/static/[^"]+)"', page))
    needed |= {f"/static/js/{name}" for name in re.findall(r'from "\./([^"]+)"', (STATIC / "js" / "offline.js").read_text())}
    assert needed <= kept
    for path in kept:
        assert request("GET", path).status_code == 200, path


def test_page_loads_scripts_of_its_own_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Safari reopened an old page with old scripts after an update, so each version has its own addresses."""
    monkeypatch.setattr(main, "APP_VERSION", "9.8.7")
    signed_in = {"auth": ("reader", "password")}
    page = request("GET", "/", **signed_in)
    assert page.headers["cache-control"] == "no-cache"
    for name in ("styles.css", "js/main.js"):
        assert f'"/static/v/9.8.7/{name}"' in page.text
        assert f'"/static/{name}"' not in page.text
        # An older page still gets files, notices the new version and reloads.
        for version in ("9.8.7", "1.0.0"):
            versioned = request("GET", f"/static/v/{version}/{name}", **signed_in)
            assert versioned.text == (STATIC / name).read_text(encoding="utf-8")
            assert versioned.headers["cache-control"] == "no-cache"
    assert request("GET", "/static/v/9.8.7/js/main.js").status_code == 401
    assert request("GET", "/static/v/9.8.7/../../main.py", **signed_in).status_code == 404


def test_the_rest_of_the_app_still_needs_a_sign_in() -> None:
    assert request("GET", "/static/js/main.js").status_code == 401
    assert request("GET", "/api/series").status_code == 401

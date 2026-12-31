"""Talks to Prowlarr, qBittorrent and SABnzbd."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

CATEGORY = "sakurarr"
# Books, with comics and magazines, which is where indexers list manga.
SEARCH_CATEGORIES = (7000, 7010, 7020, 7030)
TIMEOUT = httpx.Timeout(30, connect=10)
# Prowlarr waits for its slowest indexer.
SEARCH_TIMEOUT = httpx.Timeout(120, connect=10)
MOST_FILE_BYTES = 30 * 1024 * 1024


class ServiceError(Exception):
    """A message for the person about a service that did not do what was asked."""


class ServiceOffline(ServiceError):
    """The service gave no answer. It may only be restarting."""


@dataclass
class ReleaseFile:
    """What Prowlarr hands over for a release: a torrent or NZB file, or a magnet link."""

    content: bytes = b""
    magnet: str = ""


@dataclass
class ClientDownload:
    """How a download is doing. ``state`` is downloading, done, failed or gone."""

    state: str
    progress: float = 0
    note: str = ""
    # Files of a finished download, with the folder they are in.
    folder: str = ""
    files: list[str] = field(default_factory=list)


def new_client(timeout: httpx.Timeout = TIMEOUT) -> httpx.AsyncClient:
    # These are services on the person's own network, so no proxy from the environment applies.
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


async def ask(client: httpx.AsyncClient, service: str, method: str, url: str, **options: Any) -> httpx.Response:
    """Send a request, and say in plain words when nothing sensible comes back."""
    try:
        return await client.request(method, url, **options)
    except httpx.TimeoutException as exc:
        raise ServiceOffline(f"{service} did not answer in time.") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ServiceOffline(f"{service} cannot be reached at this address.") from exc


def read_json(service: str, response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise ServiceError(f"This address does not answer like {service}. Check the address.") from exc


class Prowlarr:
    def __init__(self, url: str, key: str) -> None:
        self.url, self.key = url.rstrip("/"), key

    async def _get(self, path: str, timeout: httpx.Timeout = TIMEOUT, params: Any = None) -> Any:
        async with new_client(timeout) as client:
            response = await ask(
                client, "Prowlarr", "GET", f"{self.url}/api/v1/{path}", params=params, headers={"X-Api-Key": self.key}
            )
        if response.status_code in {401, 403}:
            raise ServiceError("Prowlarr did not accept the API key. Copy it again from Settings, General in Prowlarr.")
        if response.status_code >= 400:
            raise ServiceError(f"Prowlarr answered with error {response.status_code}.")
        return read_json("Prowlarr", response)

    async def count_indexers(self) -> int:
        """How many indexers that are turned on have books or comics."""
        indexers = await self._get("indexer")
        if not isinstance(indexers, list):
            raise ServiceError("This address does not answer like Prowlarr. Check the address.")
        count = 0
        for indexer in indexers:
            categories = (indexer.get("capabilities") or {}).get("categories") or []
            ids = [int(item.get("id") or 0) for item in categories]
            ids += [int(sub.get("id") or 0) for item in categories for sub in item.get("subCategories") or []]
            count += bool(indexer.get("enable")) and any(7000 <= number < 8000 for number in ids)
        return count

    async def search(self, query: str) -> list[dict[str, Any]]:
        params = [("query", query), ("type", "search"), ("limit", 200), *(("categories", item) for item in SEARCH_CATEGORIES)]
        found = await self._get("search", SEARCH_TIMEOUT, params)
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    async def fetch(self, release: dict[str, Any]) -> ReleaseFile:
        """Get the torrent or NZB file. Some indexers lead to a magnet link instead."""
        address = str(release.get("downloadUrl") or release.get("magnetUrl") or "")
        async with new_client() as client:
            for _ in range(6):
                if address.startswith("magnet:"):
                    return ReleaseFile(magnet=address)
                if not address.startswith(("http://", "https://")):
                    raise ServiceError("Prowlarr gave no download link for this release.")
                response = await ask(client, "Prowlarr", "GET", address)
                if response.is_redirect:
                    address = urljoin(address, response.headers.get("location", ""))
                    continue
                if response.status_code >= 400:
                    raise ServiceError(f"The indexer did not hand over this release (error {response.status_code}).")
                if len(response.content) > MOST_FILE_BYTES:
                    raise ServiceError("The indexer sent something far too large for a torrent or NZB file.")
                return ReleaseFile(content=response.content)
        raise ServiceError("The download link of this release leads nowhere.")


class QBittorrent:
    name = "qBittorrent"

    def __init__(self, url: str, username: str, password: str, folder_map: list[tuple[str, str]] | None = None) -> None:
        self.url, self.username, self.password = url.rstrip("/"), username, password
        self.folder_map = folder_map or []
        self._cookies = httpx.Cookies()

    async def _call(self, method: str, path: str, **options: Any) -> httpx.Response:
        async with new_client() as client:
            client.cookies = self._cookies
            client.headers["Referer"] = self.url
            response = await ask(client, self.name, method, f"{self.url}/api/v2/{path}", **options)
            if response.status_code in {401, 403} and self.username:
                await self._sign_in(client)
                self._cookies = client.cookies
                response = await ask(client, self.name, method, f"{self.url}/api/v2/{path}", **options)
        if response.status_code in {401, 403}:
            raise ServiceError("qBittorrent asks for a username and password." if not self.username else "qBittorrent refused the sign-in.")
        return response

    async def _sign_in(self, client: httpx.AsyncClient) -> None:
        response = await ask(
            client, self.name, "POST", f"{self.url}/api/v2/auth/login", data={"username": self.username, "password": self.password}
        )
        if response.status_code == 403:
            raise ServiceError("qBittorrent blocked Sakurarr after too many wrong sign-ins. Restart qBittorrent, or wait an hour.")
        if response.status_code >= 400 or response.text.strip() == "Fails.":
            raise ServiceError("qBittorrent did not accept the username or password.")

    async def save_folder(self) -> str:
        """Where downloads of Sakurarr's category go."""
        version = await self._call("GET", "app/version")
        if version.status_code != 200 or not re.match(r"v?\d", version.text.strip()):
            raise ServiceError("This address does not answer like qBittorrent. Check the address.")
        categories = read_json(self.name, await self._call("GET", "torrents/categories"))
        own = str((categories.get(CATEGORY) or {}).get("savePath") or "").rstrip("/\\")
        preferences = read_json(self.name, await self._call("GET", "app/preferences"))
        base = str(preferences.get("save_path") or "").rstrip("/\\")
        folder = own if is_absolute(own) else join_folder(base, own or CATEGORY)
        return folder if own else await asyncio.to_thread(self._folder_to_open, folder)

    def _folder_to_open(self, folder: str) -> str:
        """The usual folder, or one that Sakurarr was given if it cannot open the usual one."""
        if not can_open(local_folder(folder, self.folder_map)):
            for there, here in self.folder_map:
                if is_windows(there) == is_windows(folder) and Path(here).is_dir():
                    return join_folder(there, CATEGORY)
        return folder

    async def add(self, release: ReleaseFile, name: str) -> str:
        """Start a torrent and return its id."""
        torrent_id = magnet_hash(release.magnet) if release.magnet else torrent_hash(release.content)
        folder = await self.save_folder()
        await self._call("POST", "torrents/createCategory", data={"category": CATEGORY, "savePath": folder})
        existing = await self._info(torrent_id)
        if existing and existing.get("category") != CATEGORY:
            raise ServiceError("qBittorrent already has this torrent, outside Sakurarr's category. Sakurarr leaves it alone.")
        if existing:
            return torrent_id
        # "paused" was renamed "stopped" in qBittorrent 5.
        options = {"category": CATEGORY, "savepath": folder, "autoTMM": "false", "paused": "false", "stopped": "false"}
        if release.magnet:
            response = await self._call("POST", "torrents/add", data={**options, "urls": release.magnet})
        else:
            files = {"torrents": ("release.torrent", release.content, "application/x-bittorrent")}
            response = await self._call("POST", "torrents/add", data=options, files=files)
        if response.status_code >= 400 or response.text.strip() == "Fails.":
            raise ServiceError("qBittorrent did not accept this torrent.")
        return torrent_id

    async def _info(self, torrent_id: str) -> dict[str, Any] | None:
        found = read_json(self.name, await self._call("GET", "torrents/info", params={"hashes": torrent_id}))
        return found[0] if found else None

    async def files(self, torrent_id: str) -> list[dict[str, Any]]:
        response = await self._call("GET", "torrents/files", params={"hash": torrent_id})
        return read_json(self.name, response) if response.status_code == 200 else []

    async def leave_out(self, torrent_id: str, indexes: list[int]) -> None:
        ids = "|".join(str(index) for index in indexes)
        await self._call("POST", "torrents/filePrio", data={"hash": torrent_id, "id": ids, "priority": 0})

    async def look(self, torrent_id: str) -> ClientDownload:
        info = await self._info(torrent_id)
        if not info:
            return ClientDownload("gone")
        state, progress = str(info.get("state") or ""), float(info.get("progress") or 0)
        if state in {"error", "missingFiles"}:
            return ClientDownload("failed", progress, "qBittorrent reports an error with its files.")
        busy = state.startswith("checking") or state in {"moving", "allocating", "metaDL", "forcedMetaDL"}
        if progress < 1 or busy or info.get("amount_left"):
            size, done = int(info.get("size") or 0), int(info.get("completed") or 0)
            if state in {"metaDL", "forcedMetaDL"} or not size:
                note = "Looking for the torrent's details"
            elif state in {"pausedDL", "stoppedDL"}:
                note = "Paused in qBittorrent"
            elif state == "stalledDL":
                note = f"Waiting for seeders, {bytes_done(done, size)}"
            else:
                note = "Checking files" if busy else bytes_done(done, size)
            return ClientDownload("downloading", progress, note)
        files = [str(item["name"]) for item in await self.files(torrent_id) if item.get("priority") != 0]
        return ClientDownload("done", 1, "", str(info.get("save_path") or ""), files)

    async def try_again(self, torrent_id: str) -> str:
        """Check the files of a torrent that stopped with an error, and carry on."""
        await self._call("POST", "torrents/recheck", data={"hashes": torrent_id})
        # "resume" was renamed "start" in qBittorrent 5. The other one answers "not found".
        for action in ("resume", "start"):
            await self._call("POST", f"torrents/{action}", data={"hashes": torrent_id})
        return torrent_id

    async def remove(self, torrent_id: str) -> None:
        info = await self._info(torrent_id)
        if info and info.get("category") == CATEGORY:
            await self._call("POST", "torrents/delete", data={"hashes": torrent_id, "deleteFiles": "true"})


class Sabnzbd:
    name = "SABnzbd"

    def __init__(self, url: str, key: str) -> None:
        self.url, self.key = url.rstrip("/"), key

    async def _call(self, mode: str, files: Any = None, **values: Any) -> dict[str, Any]:
        data = {"mode": mode, "output": "json", "apikey": self.key, **values}
        async with new_client() as client:
            # Sent as a form, so that the key does not end up in a log of addresses.
            response = await ask(client, self.name, "POST", f"{self.url}/api", data=data, files=files)
        if response.status_code == 403 or "API Key" in response.text[:200]:
            raise ServiceError("SABnzbd did not accept the API key. Copy it again from Config, General in SABnzbd.")
        if response.status_code >= 400:
            raise ServiceError(f"SABnzbd answered with error {response.status_code}. Check the address.")
        answer = read_json(self.name, response)
        if not isinstance(answer, dict):
            raise ServiceError("This address does not answer like SABnzbd. Check the address.")
        if answer.get("status") is False and values.get("name") != "delete":
            raise ServiceError(f"SABnzbd refused: {answer.get('error') or 'no reason given'}.")
        return answer

    async def _categories(self) -> dict[str, str]:
        config = (await self._call("get_config", section="categories")).get("config") or {}
        return {str(item.get("name")): str(item.get("dir") or "") for item in config.get("categories") or []}

    async def save_folder(self) -> str:
        """Where downloads of Sakurarr's category go. Adds the category if SABnzbd does not have it yet."""
        categories = await self._categories()
        if CATEGORY not in categories:
            try:
                await self._call("set_config", section="categories", name=CATEGORY, dir=CATEGORY)
                categories = await self._categories()
            except ServiceOffline:
                raise
            except ServiceError:
                pass  # Its settings can be locked.
        if CATEGORY not in categories:
            raise ServiceError(f"SABnzbd did not let Sakurarr add its category. Add one called {CATEGORY} under Config, Categories.")
        if categories[CATEGORY].endswith("*"):
            raise ServiceError(f"Remove the * at the end of the folder of the {CATEGORY} category in SABnzbd, so that downloads stay apart.")
        status = (await self._call("fullstatus", skip_dashboard="1")).get("status") or {}
        base, own = str(status.get("completedir") or "").rstrip("/\\"), categories[CATEGORY]
        return own if is_absolute(own) else join_folder(base, own) if own else base

    async def add(self, release: ReleaseFile, name: str) -> str:
        """Start a Usenet download and return its id."""
        if b"<nzb" not in release.content[:4000].lower():
            raise ServiceError("The indexer did not send an NZB file. You may have reached its daily limit.")
        await self.save_folder()
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f{}]', " ", name).strip()[:150] or "release"
        files = {"name": (f"{safe}.nzb", release.content, "application/x-nzb")}
        ids = (await self._call("addfile", files=files, cat=CATEGORY, nzbname=safe)).get("nzo_ids") or []
        if not ids:
            raise ServiceError("SABnzbd did not accept this NZB file.")
        return str(ids[0])

    async def look(self, job_id: str) -> ClientDownload:
        queue = (await self._call("queue", nzo_ids=job_id)).get("queue") or {}
        for job in queue.get("slots") or []:
            if job.get("nzo_id") == job_id:
                total, left = float(job.get("mb") or 0), float(job.get("mbleft") or 0)
                note = bytes_done((total - left) * 1024**2, total * 1024**2)
                if job.get("status") == "Paused" or queue.get("paused"):
                    note = "Paused in SABnzbd"
                return ClientDownload("downloading", 1 - left / total if total else 0, note)
        history = (await self._call("history", nzo_ids=job_id, limit="200")).get("history") or {}
        for job in history.get("slots") or []:
            if job.get("nzo_id") != job_id:
                continue
            if job.get("status") == "Failed":
                reason = re.sub(r"^Download failed - | - https?://\S+$", "", str(job.get("fail_message") or ""))
                return ClientDownload("failed", 1, f"SABnzbd says: {reason}." if reason else "SABnzbd could not finish this download.")
            if job.get("status") == "Completed":
                return ClientDownload("done", 1, "", str(job.get("storage") or ""))
            return ClientDownload("downloading", 1, {"Extracting": "Unpacking"}.get(str(job.get("status")), str(job.get("status") or "Almost done")))
        return ClientDownload("gone")

    async def try_again(self, job_id: str) -> str:
        """Start a failed job again. SABnzbd gives it a new id."""
        answer = await self._call("retry", value=job_id)
        return str(answer.get("nzo_id") or job_id)

    async def remove(self, job_id: str) -> None:
        """Forget a job. SABnzbd deletes the files of unfinished and failed ones.

        It is in the queue or in the history, and the other one answers that there is no such job.
        """
        await self._call("queue", name="delete", value=job_id, del_files="1")
        await self._call("history", name="delete", value=job_id, del_files="1")


def bytes_done(done: float, total: float) -> str:
    return f"{size_label(done)} of {size_label(total)}"


def size_label(size: float) -> str:
    if size >= 1024**3:
        return f"{size / 1024**3:.1f} GB"
    return f"{size / 1024**2:.0f} MB" if size >= 1024**2 else f"{size / 1024:.0f} KB"


# ---------- torrent files ----------


def magnet_hash(magnet: str) -> str:
    for topic in parse_qs(urlparse(magnet).query).get("xt", []):
        value = topic.removeprefix("urn:btih:")
        if re.fullmatch(r"[0-9a-fA-F]{40}", value):
            return value.lower()
        if re.fullmatch(r"[A-Za-z2-7]{32}", value):
            return base64.b32decode(value.upper()).hex()
    raise ServiceError("The magnet link of this release has no usable id.")


def torrent_hash(content: bytes) -> str:
    """The id every torrent program gives this torrent: a checksum of its "info" part."""
    start, end = read_torrent(content)[1]
    info = content[start:end]
    is_v2_only = b"12:meta versioni2e" in info and b"6:pieces" not in info
    return hashlib.sha256(info).hexdigest()[:40] if is_v2_only else hashlib.sha1(info).hexdigest()  # noqa: S324


def torrent_files(content: bytes) -> list[str]:
    """The files in a torrent, as paths below its own folder."""
    info = read_torrent(content)[0].get(b"info")
    if not isinstance(info, dict):
        return []
    entries = info.get(b"files")
    if isinstance(entries, list):
        return ["/".join(part.decode("utf-8", "replace") for part in item.get(b"path") or []) for item in entries if isinstance(item, dict)]
    return [info[b"name"].decode("utf-8", "replace")] if isinstance(info.get(b"name"), bytes) else []


def read_torrent(content: bytes) -> tuple[dict[bytes, Any], tuple[int, int]]:
    """Decode a torrent file, and say where its "info" part starts and ends."""
    span = (0, 0)

    def read(at: int, depth: int) -> tuple[Any, int]:
        nonlocal span
        if depth > 30:
            raise ValueError("nested too deeply")
        kind = content[at : at + 1]
        if kind == b"i":
            end = content.index(b"e", at)
            return int(content[at + 1 : end]), end + 1
        if kind in {b"l", b"d"}:
            at += 1
            items = []
            while content[at : at + 1] != b"e":
                start = at
                item, at = read(at, depth + 1)
                if kind == b"d" and depth == 0 and len(items) % 2 and items[-1] == b"info":
                    span = (start, at)
                items.append(item)
            return (dict(zip(items[::2], items[1::2])) if kind == b"d" else items), at + 1
        colon = content.index(b":", at)
        end = colon + 1 + int(content[at:colon])
        if end > len(content):
            raise ValueError("cut off")
        return content[colon + 1 : end], end

    try:
        torrent, _ = read(0, 0)
        if not isinstance(torrent, dict) or span == (0, 0):
            raise ValueError("no info part")
    except (ValueError, TypeError) as exc:
        raise ServiceError("The indexer did not send a torrent file. You may have to sign in to it again in Prowlarr.") from exc
    return torrent, span


def is_absolute(folder: str) -> bool:
    """Whether this is a full path, on Linux or on Windows."""
    return folder.startswith(("/", "\\\\")) or bool(re.match(r"[A-Za-z]:[\\/]?", folder))


def is_windows(folder: str) -> bool:
    return not folder.startswith("/") or folder.startswith("//")


def join_folder(base: str, name: str) -> str:
    return f"{base}{'\\' if '\\' in base else '/'}{name}"


def read_folder_map(text: str) -> list[tuple[str, str]]:
    """Read "D:\\Downloads=/downloads", with ; between several of them."""
    pairs = [item.partition("=") for item in re.split(r"[;\n]", text) if "=" in item]
    found = [(there.strip().rstrip("/\\"), here.strip().rstrip("/") or "/") for there, _, here in pairs]
    # The longest one first, so that a folder inside another one wins.
    return sorted((pair for pair in found if pair[0]), key=lambda pair: -len(pair[0]))


def local_folder(folder: str, folder_map: list[tuple[str, str]]) -> str:
    """Where Sakurarr finds a folder of a download client that calls it by another path."""
    plain = folder.replace("\\", "/")
    for there, here in folder_map:
        start = there.replace("\\", "/")
        # Windows does not tell capitals apart.
        same = plain[: len(start)].casefold() == start.casefold() if is_windows(there) else plain.startswith(start)
        if same and plain[len(start) : len(start) + 1] in {"", "/"}:
            return f"{here.rstrip('/')}{plain[len(start) :].rstrip('/')}" or "/"
    return folder


def can_open(folder: str) -> bool:
    """Whether Sakurarr sees a download folder. A new category's own folder appears with its first download."""
    path = Path(folder)
    return path.is_dir() or path.parent.is_dir() and path.name == CATEGORY and len(path.parts) > 2

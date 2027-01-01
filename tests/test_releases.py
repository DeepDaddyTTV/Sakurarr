from __future__ import annotations

import asyncio
import hashlib
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import main, releases as releases_module
from app.release_clients import ClientDownload, ReleaseFile, ServiceError, ServiceOffline, local_folder, magnet_hash, read_folder_map, torrent_files, torrent_hash
from app.release_files import Comic
from app.store import IN_RELEASE
from app.volume_lists import VolumeList
from test_reliability import JPEG, add_series, chapter, library, request  # noqa: F401

NAME = "Example v01-02 (Digital)"


class FakeClient:
    """A download client that does what the test tells it to."""

    name = "qBittorrent"

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.look_at = ClientDownload("downloading", 0.4, "4 MB of 10 MB")
        self.offline = False
        self.added: list[str] = []
        self.removed: list[str] = []
        self.skipped: list[int] = []

    async def add(self, file: ReleaseFile, name: str) -> str:
        self.added.append(name)
        return f"id-{len(self.added)}"

    async def look(self, client_id: str) -> ClientDownload:
        if self.offline:
            raise ServiceOffline("qBittorrent cannot be reached at this address.")
        return self.look_at

    async def files(self, client_id: str) -> list[dict[str, Any]]:
        return [{"index": index, "name": name} for index, name in enumerate(self.names())]

    async def leave_out(self, client_id: str, indexes: list[int]) -> None:
        self.skipped = indexes

    async def remove(self, client_id: str) -> None:
        self.removed.append(client_id)

    async def try_again(self, client_id: str) -> str:
        return client_id

    def names(self) -> list[str]:
        return sorted(str(path.relative_to(self.folder)) for path in self.folder.rglob("*") if path.is_file())

    def finish(self) -> None:
        self.look_at = ClientDownload("done", 1, "", str(self.folder), self.names())


@pytest.fixture
def client(library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClient:  # noqa: F811
    folder = tmp_path / "downloads"
    folder.mkdir()
    fake = FakeClient(folder)
    service = main.releases
    monkeypatch.setattr(service, "client", lambda protocol: fake)
    main.store.set_setting("prowlarr_url", "http://prowlarr:9696")
    main.store.set_setting("prowlarr_key", "secret-key")
    use_results(monkeypatch, [result(NAME)])

    async def fetch(_: object, release: dict[str, Any]) -> ReleaseFile:
        return ReleaseFile(content=b"file")

    async def volumes(_: object) -> VolumeList:
        return VolumeList(volumes={"1": ["1", "2"], "2": ["3", "4"], "3": ["5"]})

    monkeypatch.setattr(releases_module.Prowlarr, "fetch", fetch)
    monkeypatch.setattr(service.volume_lists, "get", volumes)
    monkeypatch.setattr(releases_module, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(releases_module, "SLOWEST_POLL_SECONDS", 0.01)
    return fake


def result(title: str, **values: object) -> dict[str, Any]:
    download = {"downloadUrl": "http://prowlarr:9696/1/download?apikey=secret-key", "protocol": "torrent"}
    return {"title": title, "indexer": "Paperlane", "size": 10_000_000, "seeders": 5, **download, **values}


def use_results(monkeypatch: pytest.MonkeyPatch, results: list[dict[str, Any]]) -> None:
    async def search(_: object, query: str) -> list[dict[str, Any]]:
        return results

    monkeypatch.setattr(releases_module.Prowlarr, "search", search)


def make_series(count: int = 5, title: str = "Example", **values: object) -> int:
    series_id = add_series(title, **values)
    main.store.upsert_chapters(series_id, [chapter(number) for number in range(1, count + 1)], "skipped", monitor_new=True)
    return series_id


def by_key(series_id: int) -> dict[str, dict[str, Any]]:
    return {item["chapter_key"]: item for item in main.store.list_chapters(series_id)}


def comic(path: Path, names: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, JPEG + name.encode())
    return path


def numbered(first: int, last: int) -> list[str]:
    return [f"Example c{number:03d} p{page:03d}.jpg" for number in range(first, last + 1) for page in range(3)]


async def until(condition: Any) -> None:
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("This took too long.")


async def settle() -> None:
    while main.background_tasks:
        await asyncio.gather(*main.background_tasks, return_exceptions=True)
        await asyncio.sleep(0)


async def grab(series_id: int, *, fill_rest: bool = False, index: int = 0) -> int:
    service, series = main.releases, main.store.get_series(series_id)
    found = await service.search(series, "")
    return int((await service.grab(series, found["id"], index, fill_rest))["id"])


def download(series_id: int, client: FakeClient, **options: Any) -> int:
    """Grab the first release with its files already complete, and follow it to the end."""

    async def work() -> int:
        client.finish()
        release_id = await grab(series_id, **options)
        await settle()
        return release_id

    return asyncio.run(work())


# Searching


def test_search_ranks_releases_and_keeps_addresses_on_the_server(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(
        monkeypatch,
        [
            result("Example Vol 1-3 PDF"),
            result("Example v01 (Digital)"),
            result("Example Omnibus 1 (Digital)"),
            result(NAME),
            result("Example v01-03 (Digital)", seeders=0),
            result("Another Story v01"),
        ],
    )
    answer = request("POST", f"/api/series/{make_series()}/releases/search", json={"query": ""})
    found = answer.json()
    assert [(item["title"], item["action"], item["fills"]) for item in found["results"]] == [
        (NAME, "download", 4),
        ("Example v01 (Digital)", "download", 2),
        ("Example Omnibus 1 (Digital)", "check", 0),
        ("Example v01-03 (Digital)", "download", 5),
        ("Example Vol 1-3 PDF", "none", 0),
    ]
    assert [item["best"] for item in found["results"]] == [True, False, False, False, False]
    assert found["missing"] == 5
    assert found["results"][0]["holds"] == "Volumes 1–2"
    assert "secret-key" not in answer.text


def test_a_typed_search_never_makes_another_series_certain(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result("Beispiel v01")])
    found = request("POST", f"/api/series/{make_series()}/releases/search", json={"query": "Beispiel"}).json()
    assert found["results"][0]["action"] == "check"
    assert found["results"][0]["more"] == "it may be another series"


def test_searching_without_prowlarr_says_so(client: FakeClient) -> None:
    series_id = make_series()
    main.store.set_setting("prowlarr_url", "")
    answer = request("POST", f"/api/series/{series_id}/releases/search", json={})
    assert (answer.status_code, answer.json()["detail"]) == (409, "Add Prowlarr in Settings first.")


# While it downloads


def test_a_release_keeps_its_chapters_from_other_downloads(client: FakeClient) -> None:
    series_id = make_series()

    async def work() -> None:
        release_id = await grab(series_id, fill_rest=True)
        await until(lambda: main.store.get_release(release_id)["progress"])
        chapters = by_key(series_id)
        assert [chapters[key]["error"] for key in "1234"] == [IN_RELEASE] * 4
        # The one chapter it lacks comes from the source right away.
        await until(lambda: by_key(series_id)["5"]["status"] == "downloaded")
        assert main.store.mark_missing_pending(series_id) == 0
        assert main.store.list_wanted() == []
        assert main.store.get_series(series_id)["missing_count"] == 0
        row = main.releases.queue()[0]
        assert (row["label"], row["count"], row["note"]) == ("Volumes 1–2", "4 chapters", "4 MB of 10 MB")
        assert main.store.library_counts()["queue"] == 1
        assert await main.releases.discard(release_id) == ""
        await settle()

    asyncio.run(work())
    assert client.removed == ["id-1"]
    assert len(main.store.list_wanted()) == 4


def test_a_service_that_is_offline_is_not_a_failure(client: FakeClient) -> None:
    series_id = make_series()

    async def work() -> None:
        client.offline = True
        release_id = await grab(series_id)
        await until(lambda: "cannot be reached" in main.store.get_release(release_id)["note"])
        assert main.store.get_release(release_id)["state"] == "downloading"
        comic(client.folder / "Example v01.cbz", numbered(1, 2))
        client.offline = False
        client.finish()
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["status"] == "downloaded"


def test_a_removed_or_failed_download_lists_its_chapters_as_missing(client: FakeClient) -> None:
    series_id = make_series()

    async def work() -> int:
        client.look_at = ClientDownload("gone")
        release_id = await grab(series_id)
        await settle()
        return release_id

    release = main.store.get_release(asyncio.run(work()))
    assert (release["state"], release["note"]) == ("failed", "It was removed from qBittorrent.")
    assert len(main.store.list_wanted()) == 5


def test_files_that_are_in_the_library_already_are_not_downloaded(client: FakeClient) -> None:
    series_id = make_series()
    for name in ("Example v01.cbz", "Example v02.cbz"):
        comic(client.folder / name, numbered(1, 1))

    async def work() -> None:
        main.store.mark_selected_pending(series_id, [by_key(series_id)[key]["id"] for key in "12"])
        await main.downloader.download_pending(series_id)
        release_id = await grab(series_id)
        await until(lambda: main.store.get_release(release_id)["files_chosen"])
        await main.releases.discard(release_id)
        await settle()

    asyncio.run(work())
    assert client.skipped == [0]


def test_a_restart_carries_on_and_frees_chapters_of_lost_downloads(client: FakeClient) -> None:
    series_id = make_series()
    main.store.reserve_chapters(series_id, ["1", "2"])

    async def work() -> None:
        main.releases.recover()
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["error"] == "Its download is no longer in the queue."


def test_deleting_a_series_removes_its_downloads(client: FakeClient) -> None:
    series_id = make_series()

    async def work() -> None:
        await grab(series_id)
        await main.delete_series(series_id)
        await settle()

    asyncio.run(work())
    assert client.removed == ["id-1"] and main.store.list_releases() == []


# Importing


def test_a_volume_is_split_into_its_chapters(client: FakeClient, library: Path) -> None:  # noqa: F811
    series_id = make_series()
    comic(client.folder / NAME / "Example v01.cbz", ["cover.jpg", *numbered(1, 2)])
    comic(client.folder / NAME / "Example v02.cbz", numbered(3, 4))
    download(series_id, client)
    chapters = by_key(series_id)
    assert [chapters[key]["status"] for key in "12345"] == ["downloaded"] * 4 + ["skipped"]
    assert [chapters[key]["volume"] for key in "1234"] == ["1", "1", "2", "2"]
    # The cover has no number and stays with the first chapter.
    assert [chapters[key]["page_count"] for key in "1234"] == [4, 3, 3, 3]
    assert sorted(path.name for path in library.rglob("*.cbz")) == [f"Chapter {number}.cbz" for number in range(1, 5)]
    with zipfile.ZipFile(chapters["3"]["cbz_path"]) as archive:
        assert b"<Number>3</Number>" in archive.read("ComicInfo.xml")
        assert archive.read("001.jpg") == JPEG + b"Example c003 p000.jpg"
    assert main.store.list_releases() == [] and client.removed == []
    assert len(client.names()) == 2
    assert not list((library.parent / "work").glob("release-*"))


def test_a_volume_without_chapter_numbers_stays_whole(client: FakeClient, library: Path) -> None:  # noqa: F811
    series_id = make_series()
    source = comic(client.folder / "Example v01.cbz", [f"{page:03d}.jpg" for page in range(150)])
    download(series_id, client)
    chapters = by_key(series_id)
    assert {chapters[key]["cbz_path"] for key in "12"} == {str(library / "Example" / "Example v01.cbz")}
    assert [chapters[key]["whole_volume"] for key in "123"] == [1, 1, 0]
    size = source.stat().st_size
    assert main.store.get_series(series_id)["size_bytes"] in (size, size - 1)
    # The torrent keeps its file, and it takes no space twice.
    assert source.stat().st_nlink == 2
    # Sharing one file is on purpose here, so a scan must not list the chapters as missing.
    asyncio.run(main.downloader.check_files(series_id))
    assert [by_key(series_id)[key]["status"] for key in "12"] == ["downloaded"] * 2
    # Downloading one of them on its own leaves the volume to the other.
    request("POST", f"/api/chapters/{chapters['1']['id']}/retry?replace_file=true")
    chapters = by_key(series_id)
    assert chapters["1"]["cbz_path"].endswith("Chapter 1.cbz")
    assert (chapters["1"]["volume"], chapters["1"]["whole_volume"]) == (None, 0)
    assert chapters["2"]["cbz_path"].endswith("Example v01.cbz")


def test_files_that_are_not_clear_wait_for_the_person(client: FakeClient) -> None:
    series_id = make_series(9)
    comic(client.folder / "Example v01.cbz", [f"{page:03d}.jpg" for page in range(150)])
    comic(client.folder / "Example v07.cbz", [f"{page:03d}.jpg" for page in range(150)])
    comic(client.folder / "Example v07 extras.cbz", ["a1.jpg", "a2.jpg"])
    release_id = download(series_id, client)
    assert main.store.get_release(release_id)["state"] == "needs_you"
    assert all(item["status"] == "skipped" for item in by_key(series_id).values())

    files = request("GET", f"/api/releases/{release_id}/files").json()["files"]
    choices = [{name: item[name] for name in ("action", "first", "last")} for item in files]
    unclear = next(index for index, item in enumerate(files) if not item["sure"])
    assert files[unclear]["name"] == "Example v07.cbz"
    refused = request("POST", f"/api/releases/{release_id}/files", json={"files": choices})
    assert refused.json()["detail"] == "Enter the first and last chapter in Example v07.cbz."
    choices[unclear].update(first="2", last="7")
    refused = request("POST", f"/api/releases/{release_id}/files", json={"files": choices})
    assert "overlap" in refused.json()["detail"]
    choices[unclear].update(first="6", last="7")
    assert request("POST", f"/api/releases/{release_id}/files", json={"files": choices}).status_code == 200

    chapters = by_key(series_id)
    assert [key for key in "123456789" if chapters[key]["status"] == "downloaded"] == ["1", "2", "6", "7"]
    extra = next(item for key, item in chapters.items() if key.startswith("extra-"))
    assert extra["status"] == "downloaded" and extra["page_count"] == 2
    assert main.store.list_releases() == []


def test_an_uncertain_release_is_never_imported_without_asking(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result("Example French v01")])
    series_id = make_series()
    comic(client.folder / "Example v01.cbz", numbered(1, 2))
    release = main.store.get_release(download(series_id, client))
    assert (release["state"], release["note"]) == ("needs_you", "Check the chapters first")


def test_chapters_with_a_file_are_left_alone(client: FakeClient) -> None:
    series_id = make_series()
    request("POST", f"/api/series/{series_id}/queue-chapters", json={"chapter_ids": [by_key(series_id)["1"]["id"]]})
    before = by_key(series_id)["1"]
    comic(client.folder / "Example v01.cbz", numbered(1, 2))
    download(series_id, client)
    assert by_key(series_id)["1"] == before
    assert by_key(series_id)["2"]["volume"] == "1"


def test_what_the_release_lacked_comes_from_the_source_afterwards(client: FakeClient) -> None:
    series_id = make_series()
    comic(client.folder / "Example v01.cbz", numbered(1, 2))
    download(series_id, client, fill_rest=True)
    chapters = by_key(series_id)
    assert [chapters[key]["status"] for key in "12345"] == ["downloaded"] * 5
    assert [chapters[key]["volume"] for key in "345"] == [None] * 3


def test_a_download_that_cannot_be_opened_can_be_tried_again(client: FakeClient) -> None:
    series_id = make_series()
    comic(client.folder / "Example v01.cbz", numbered(1, 2))
    client.finish()
    names, client.look_at = client.look_at.files, ClientDownload("done", 1, "", "/elsewhere/sakurarr", client.look_at.files)

    async def work() -> int:
        release_id = await grab(series_id)
        await settle()
        return release_id

    release_id = asyncio.run(work())
    assert "Sakurarr cannot open /elsewhere/sakurarr" in main.store.get_release(release_id)["note"]
    client.look_at = ClientDownload("done", 1, "", str(client.folder), names)
    request("POST", f"/api/releases/{release_id}/retry")
    assert by_key(series_id)["2"]["status"] == "downloaded" and not main.store.list_releases()


def test_damaged_files_are_named_and_the_others_imported(client: FakeClient) -> None:
    series_id = make_series()
    comic(client.folder / "Example v01.cbz", numbered(1, 2))
    (client.folder / "Example v02.cbz").write_bytes(b"PK not a comic")
    download(series_id, client)
    assert by_key(series_id)["1"]["status"] == "downloaded"
    assert by_key(series_id)["3"]["error"] == "It was not in the release that was downloaded."
    messages = [item["message"] for item in main.store.list_events(50)]
    assert any(message.startswith("Left out Example v02.cbz") for message in messages)


def test_usenet_downloads_are_cleared_but_nothing_else(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result(NAME, protocol="usenet", age=3)])
    series_id = make_series()
    job, other = client.folder / "job", client.folder / "other"
    comic(job / "Example v01.cbz", numbered(1, 2))
    comic(other / "Example v02.cbz", numbered(3, 4))
    (job / "info.nfo").write_text("x")
    client.look_at = ClientDownload("done", 1, "", str(job))

    async def work() -> None:
        await grab(series_id)
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["status"] == "downloaded"
    assert not job.exists() and other.exists() and client.removed == ["id-1"]


def test_the_folder_of_a_single_usenet_file_is_cleared_too(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result(NAME, protocol="usenet", age=3)])
    series_id = make_series()
    file = comic(client.folder / "sakurarr" / "job" / "Example v01.cbz", numbered(1, 2))
    client.look_at = ClientDownload("done", 1, "", str(file))

    async def work() -> None:
        await grab(series_id)
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["status"] == "downloaded"
    assert not file.parent.exists() and file.parent.parent.exists()


def test_links_in_a_download_are_not_followed(client: FakeClient, tmp_path: Path) -> None:
    series_id = make_series()
    outside = comic(tmp_path / "private.cbz", numbered(1, 2))
    (client.folder / "Example v01.cbz").symlink_to(outside)
    release = main.store.get_release(download(series_id, client))
    assert release["state"] == "failed" and by_key(series_id)["1"]["status"] == "skipped"


@pytest.mark.skipif(not shutil.which("bsdtar"), reason="bsdtar is not installed")
def test_archives_that_are_not_zip_files_are_unpacked(client: FakeClient, tmp_path: Path) -> None:
    series_id = make_series()
    pages = tmp_path / "pages"
    pages.mkdir()
    for name in numbered(1, 2):
        (pages / name).write_bytes(JPEG)
    # bsdtar reads RAR but cannot write it, and tells formats apart by their content.
    archive = client.folder / "Example v01.cbr"
    subprocess.run(["bsdtar", "--format=7zip", "-cf", str(archive), "-C", str(pages), "."], check=True)
    download(series_id, client)
    assert [by_key(series_id)[key]["page_count"] for key in "12"] == [3, 3]


@pytest.mark.skipif(not shutil.which("bsdtar"), reason="bsdtar is not installed")
@pytest.mark.parametrize("names", [["Chapter 1/01.jpg", "Chapter 1/02.PNG"], ["01.jpg", "02.PNG"]])
def test_unpacked_pages_have_names_that_readers_skip(tmp_path: Path, names: list[str]) -> None:
    pages, scratch = tmp_path / "pages", tmp_path / "scratch"
    for name in names:
        (pages / name).parent.mkdir(parents=True, exist_ok=True)
        (pages / name).write_bytes(JPEG + name.encode())
    archive = tmp_path / "Example.cbr"
    subprocess.run(["bsdtar", "--format=7zip", "-cf", str(archive), "-C", str(pages), "."], check=True)
    with Comic(archive, scratch) as comic_file:
        assert [comic_file.read(name) for name in comic_file.pages] == [JPEG + name.encode() for name in names]
        unpacked = [path.suffix for path in scratch.rglob("*") if path.is_file()]
    assert unpacked == [".part", ".part"]


# Download clients on Windows


def test_windows_folders_are_found_inside_the_container() -> None:
    folders = read_folder_map("D:\\Files\\1. Done=/downloads; D:\\Files\\1. Done\\nzb\\ = /nzb")
    assert local_folder("d:/files/1. done", folders) == "/downloads"
    assert local_folder("D:\\Files\\1. Done\\sakurarr\\A v01", folders) == "/downloads/sakurarr/A v01"
    assert local_folder("D:\\Files\\1. Done\\nzb\\a.cbz", folders) == "/nzb/a.cbz"
    assert local_folder("D:\\Files\\1. Done old\\a", folders) == "D:\\Files\\1. Done old\\a"
    assert local_folder("/data/a", read_folder_map("/Data=/x")) == "/data/a"


def test_a_download_on_windows_is_imported_and_cleared(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result(NAME, protocol="usenet", age=3)])
    main.releases.folder_map = [("D:\\Downloads", str(client.folder))]
    series_id = make_series()
    file = comic(client.folder / "sakurarr" / "job" / "Example v01.cbz", numbered(1, 2))
    client.look_at = ClientDownload("done", 1, "", "D:\\Downloads\\sakurarr\\job\\Example v01.cbz")

    async def work() -> None:
        await grab(series_id)
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["status"] == "downloaded" and not file.parent.exists()


@pytest.mark.parametrize(("own", "expected"), [("", "D:\\D\\sakurarr"), ("Q:\\manga", "Q:\\manga")])
def test_qbittorrent_folders_on_windows(own: str, expected: str, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"app/version": "v5.0.1", "torrents/categories": {"sakurarr": {"savePath": own}}, "app/preferences": {"save_path": "D:\\D"}}

    async def call(_: object, method: str, path: str, **options: object) -> httpx.Response:
        answer = answers[path]
        return httpx.Response(200, text=answer) if isinstance(answer, str) else httpx.Response(200, json=answer)

    monkeypatch.setattr(releases_module.QBittorrent, "_call", call)
    assert asyncio.run(releases_module.QBittorrent("http://q", "", "").save_folder()) == expected


@pytest.mark.parametrize(
    ("usual", "own", "expected"),
    [
        ("C:\\Else", "", "D:\\Downloads\\sakurarr"),
        ("D:\\Downloads\\torrents", "", "D:\\Downloads\\torrents\\sakurarr"),
        # A folder the person chose stays, and so does one on another kind of computer.
        ("C:\\Else", "C:\\Manga", "C:\\Manga"),
        ("/no-such-folder", "", "/no-such-folder/sakurarr"),
    ],
)
def test_qbittorrent_uses_a_folder_that_can_be_opened(usual: str, own: str, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "torrents").mkdir()
    answers = {"app/version": "v5.0.1", "torrents/categories": {"sakurarr": {"savePath": own}}, "app/preferences": {"save_path": usual}}

    async def call(_: object, method: str, path: str, **options: object) -> httpx.Response:
        answer = answers[path]
        return httpx.Response(200, text=answer) if isinstance(answer, str) else httpx.Response(200, json=answer)

    monkeypatch.setattr(releases_module.QBittorrent, "_call", call)
    client = releases_module.QBittorrent("http://q", "", "", [("D:\\Downloads", str(tmp_path))])
    assert asyncio.run(client.save_folder()) == expected


@pytest.mark.parametrize("is_locked", [False, True])
def test_sabnzbd_gets_its_category(is_locked: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    categories = [{"name": "tv", "dir": "tv"}]

    async def call(_: object, mode: str, files: object = None, **values: str) -> dict[str, Any]:
        if mode == "set_config":
            if is_locked:
                raise ServiceError("SABnzbd refused: Configuration locked.")
            categories.append({"name": values["name"], "dir": values["dir"]})
        return {"config": {"categories": categories}} if mode == "get_config" else {"status": {"completedir": "D:\\Done"}}

    monkeypatch.setattr(releases_module.Sabnzbd, "_call", call)
    client = releases_module.Sabnzbd("http://s", "key")
    if is_locked:
        with pytest.raises(ServiceError, match="Add one called sakurarr"):
            asyncio.run(client.save_folder())
        return
    assert asyncio.run(client.save_folder()) == "D:\\Done\\sakurarr"
    assert asyncio.run(client.save_folder()) == "D:\\Done\\sakurarr"
    assert [item["name"] for item in categories] == ["tv", "sakurarr"]


# Settings


def test_secrets_never_leave_the_app(client: FakeClient) -> None:
    saved = {"prowlarr_url": "prowlarr:9696/", "prowlarr_key": "top-secret", "sabnzbd_url": "http://sab:8080", "sabnzbd_key": "also-secret"}
    answer = request("POST", "/api/settings", json=saved)
    assert (answer.json()["prowlarr_url"], answer.json()["prowlarr_key_saved"]) == ("http://prowlarr:9696", True)
    backup = request("GET", "/api/library/export")
    assert "-secret" not in answer.text and "-secret" not in backup.text
    # Saving again with empty fields keeps the keys, and so does restoring a backup.
    request("POST", "/api/settings", json={**saved, "prowlarr_key": "", "sabnzbd_key": ""})
    request("POST", "/api/library/import", json=backup.json())
    assert main.store.get_setting("prowlarr_key") == "top-secret"
    # Without an address there is nothing left to keep a key for.
    request("POST", "/api/settings", json={"prowlarr_url": ""})
    assert main.store.get_setting("prowlarr_key") == "" and main.store.get_setting("sabnzbd_key") == "also-secret"


def test_backups_keep_which_volume_a_chapter_is_in(client: FakeClient) -> None:
    series_id = make_series()
    comic(client.folder / "Example v01.cbz", [f"{page:03d}.jpg" for page in range(150)])
    download(series_id, client)
    request("POST", "/api/library/import", json=request("GET", "/api/library/export").json())
    assert (by_key(series_id)["1"]["volume"], by_key(series_id)["1"]["whole_volume"]) == ("1", 1)


def test_connection_tests_use_the_values_in_the_form(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def count(self: Any) -> int:
        if self.key != "right":
            raise ServiceError("Prowlarr did not accept the API key.")
        return 5

    async def folder(_: object) -> str:
        return str(client.folder / "sakurarr")

    async def elsewhere(_: object) -> str:
        return "/no-such-folder/sakurarr"

    monkeypatch.setattr(releases_module.Prowlarr, "count_indexers", count)
    monkeypatch.setattr(releases_module.QBittorrent, "save_folder", folder)
    monkeypatch.setattr(releases_module.Sabnzbd, "save_folder", elsewhere)
    form = {"prowlarr_url": "http://p", "prowlarr_key": "right", "qbittorrent_url": "http://q", "sabnzbd_url": "http://s"}
    tests = request("POST", "/api/settings/test-services", json=form).json()
    assert tests["prowlarr"] == {"ok": True, "message": "Connected. 5 indexers have books or comics."}
    assert tests["qbittorrent"]["ok"] and not tests["sabnzbd"]["ok"]
    assert "Give the Sakurarr container the same /no-such-folder folder in Docker." in tests["sabnzbd"]["message"]
    assert main.store.get_setting("qbittorrent_url") is None


# Torrent files


def test_a_torrent_file_gives_its_id_and_files() -> None:
    info = b"d5:filesld6:lengthi5e4:pathl3:v017:one.cbzeee4:name7:Example12:piece lengthi16384e6:pieces0:e"
    content = b"d8:announce10:http://a/b4:info" + info + b"e"
    assert torrent_hash(content) == hashlib.sha1(info).hexdigest()
    assert torrent_files(content) == ["v01/one.cbz"]
    for broken in (b"<html>Sign in</html>", content[:40], b"d4:infoi1", b""):
        with pytest.raises(ServiceError):
            torrent_hash(broken)


def test_a_magnet_link_gives_its_id_in_either_spelling() -> None:
    plain = "aa" * 20
    assert magnet_hash(f"magnet:?xt=urn:btih:{plain.upper()}&dn=x") == plain
    assert magnet_hash("magnet:?xt=urn:btih:" + "A" * 32) == "00" * 20
    with pytest.raises(ServiceError):
        magnet_hash("magnet:?dn=x")

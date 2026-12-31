---
description: The addresses scripts can use to read and change the library.
---
Everything the app does goes through these addresses, and scripts can use them too. Answers are JSON. The API can change between versions, so check your scripts after an update.

If [sign-in](sign-in.html) is on, send the username and password with Basic Auth:

```
curl -u your-name http://localhost:18080/api/wanted
```

## Status

| Request | What it does |
| --- | --- |
| `GET /api/status` | Counts for missing, queued and health, and the version |
| `GET /api/system` | Health in full, the last and next check, and folders |
| `POST /api/system/scan` | Check every monitored series now |

## Series

| Request | What it does |
| --- | --- |
| `GET /api/series` | List every series |
| `POST /api/series` | Add a series |
| `PUT /api/series/{id}` | Change a series |
| `DELETE /api/series/{id}` | Delete a series. The CBZ files stay on disk |
| `GET /api/series/{id}/chapters` | List its chapters |
| `GET /api/series/{id}/waits` | Its queued chapters that wait for their site, and for how long |
| `GET /api/series/{id}/bulk-check?url=…` | Count its missing chapters that another source has |
| `POST /api/series/{id}/check` | Look for new chapters |
| `POST /api/series/{id}/download-missing` | Queue its monitored chapters without a file |
| `POST /api/series/{id}/enabled` | Monitor it or stop, with `{"enabled": true}` |
| `POST /api/series/{id}/naming-format` | Set its naming format, with `{"naming_format": "{ChapterFullTitle}"}` |
| `POST /api/series/{id}/reset` | Clear the chapter list and scan again |

> `reset` with `{"delete_files": true}` deletes the CBZ files of the series.
{: .warning }

## Chapters and queue

| Request | What it does |
| --- | --- |
| `GET /api/wanted` | Monitored chapters without a file |
| `GET /api/queue` | What is downloading and waiting. Add `?site=weebcentral.com` for one source |
| `POST /api/queue/source-check` | Count the queued chapters that another source has, with `{"series_id": 1, "url": "…", "chapter_ids": [1, 2]}` |
| `POST /api/queue/move` | Download queued chapters from another source, with `{"moves": […], "remove_rest": false}`, where each move is like the check above |
| `POST /api/chapters/queue` | Queue chapters, with `{"chapter_ids": [1, 2]}` |
| `POST /api/chapters/monitor` | Monitor chapters, with `{"chapter_ids": [1, 2], "monitored": true}` |
| `POST /api/queue/remove` | Remove chapters from the queue, with `{"chapter_ids": [1, 2]}` |
| `POST /api/chapters/{id}/retry` | Download one chapter. Add `?replace_file=true` to replace its file |
| `GET /api/chapters/{id}/file` | Get the CBZ file |
| `GET /api/events` | History |

Add `hide_nsfw=true` to `wanted`, `queue`, `events` or `status` to leave out NSFW series.

## Torrents and Usenet

| Request | What it does |
| --- | --- |
| `POST /api/series/{id}/releases/search` | Search Prowlarr, with `{"query": "…"}` |
| `POST /api/series/{id}/releases/files` | List the files of a torrent, with `{"search_id": "…", "index": 0}` |
| `POST /api/series/{id}/releases` | Download a release, with `{"search_id": "…", "index": 0, "fill_rest": true}` |
| `GET /api/releases/{id}/files` | The files of a download that waits for you |
| `POST /api/releases/{id}/retry` | Try a failed download again |
| `DELETE /api/releases/{id}` | Discard a download and its files |

## Search and settings

| Request | What it does |
| --- | --- |
| `GET /api/discover?query=…` | Search the sites for a title |
| `GET /api/metadata/catalog?provider=…&query=…` | Search AniList, MangaUpdates or Atsumaru for a match. `provider` is `anilist`, `mangaupdates` or `atsumaru` |
| `POST /api/discover/compare` | Recommend sources, with `{"urls": ["…"]}` |
| `POST /api/discover/more` | Look for a title on more sites, with `{"titles": ["…"], "urls": ["…"]}` |
| `GET /api/source-options?url=…` | List the translators of an Atsumaru series |
| `GET /api/meta` | The version and the supported sites |
| `GET /api/settings` | Read the settings |
| `POST /api/settings` | Change the settings |
| `GET /api/library/found` | Folders that are not in the library, with their matches and any running import |
| `POST /api/library/found/check` | Check the library folders now |
| `GET /api/library/export` | Get a backup |
| `POST /api/library/import` | Restore a backup. This replaces the whole library |

---
description: Every folder, port and environment variable Sakurarr reads.
---
These are set in `compose.yaml`. Run `docker compose up -d` after a change.

## Library folders

`LIBRARY_DIRS` lists the folders you can choose as a root folder, with commas between them. Each one also needs a line under `volumes`:

```yaml
    volumes:
      - ./data:/data
      - /srv/manga:/manga
      - /srv/manhwa:/manhwa
    environment:
      LIBRARY_DIRS: "/manga,/manhwa"
```

If a folder is called `manga`, `manhwa` or `manhua`, **Add new** picks it by itself for that type.

To use [torrents and Usenet](releases.html), add the downloads folder under `volumes` too, but not to `LIBRARY_DIRS`.

## Environment variables

| Name | What it does | Default |
| --- | --- | --- |
| `LIBRARY_DIRS` | Library folders, with commas between them | `/manga` |
| `LIBRARY_DIR` | One library folder. Used only when `LIBRARY_DIRS` is not set | `/manga` |
| `DATA_DIR` | Where the database and backups are kept | `/data` |
| `WORK_DIR` | Where pages are kept while a chapter is put together | `/data/work` |
| `AUTH_USERNAME`, `AUTH_PASSWORD` | Turn on the [sign-in](sign-in.html). Set both or neither | Off |
| `SAKURARR_REQUEST_DELAY` | Seconds to wait between requests to a source, 0.2 at the least | `0.8` |
| `SAKURARR_ATSUMARU_FULL_SPEED` | Atsumaru chapters to download in 24 hours before slowing down | `15` |
| `SAKURARR_ATSUMARU_GAP_MINUTES` | Minutes between Atsumaru chapters after that. `0` turns the slower pace off | `15` |
| `SAKURARR_DOWNLOAD_FOLDERS` | Where Sakurarr finds the downloads of [qBittorrent and SABnzbd](releases.html#when-they-run-on-windows) that use other paths | Same paths |
| `SAKURARR_SCHEDULER_INTERVAL_HOURS` | How often Sakurarr looks whether the daily check is due | Every 30 seconds |
| `CANONICAL_IDENTITIES_FILE` | Where the [canonical names](canonical-names.html) file is | `/data/canonical-identities.json` |
| `TZ` | Time zone of the container. The daily check always uses Eastern time | The image's own |

`SAKURARR_SCHEDULER_INTERVAL_HOURS` does not change when the daily check runs. Set the time in [Settings](settings.html).

Before 2.10.4, the names that start with `SAKURARR_` started with `TCB_`. The old names keep working. If both are set, the new one is used.

## Port

`18080:8080` opens Sakurarr on port 18080. Change the left number to use another port.

## File permissions

The container runs as root unless you say otherwise. To make files belong to your own user, add its user and group number, and make sure that user can write to every folder under `volumes`:

```yaml
    user: "1000:1000"
```

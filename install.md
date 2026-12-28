---
description: Start Sakurarr with Docker Compose and open it in a browser.
---
This page takes you from an empty folder to a running Sakurarr. You need Docker with Compose on a 64-bit Intel or AMD computer. There is no ARM image yet, so a Raspberry Pi will not run it.

## Start it

1. Make a folder for Sakurarr, and save this in it as `compose.yaml`:

   ```yaml
   services:
     sakurarr:
       image: ghcr.io/deepdaddyttv/sakurarr:dev
       container_name: sakurarr
       restart: unless-stopped
       ports:
         - 18080:8080
       volumes:
         - ./data:/data
         - ./manga:/manga
         - ./manhwa:/manhwa
       environment:
         TZ: "America/New_York"
         LIBRARY_DIRS: "/manga,/manhwa"
   ```

2. To use a library you already have, change the left side of its line, for example `/srv/manga:/manga` or `D:/Manga:/manga`.
3. In that folder, run:

   ```
   docker compose up -d
   ```

4. Open `http://localhost:18080`. On another device, use the server's address in place of `localhost`.

Sakurarr opens with an empty library. Next, [add a series](add-a-series.html) or [import what you already have](library-import.html).

> Sakurarr has no sign-in until you set one. If anyone else can reach the address, [turn it on](sign-in.html) first.
{: .warning }

## Which image to use

| Tag | What it is |
| --- | --- |
| `:dev` | The version being tested. This wiki describes it. |
| `:2.10.0` | One exact version. It changes only if that version is built again. |
| `:latest` | The stable version. For now it is still 0.2.66, which is much older than this wiki. |

## What each folder is for

| Folder in the container | What it holds |
| --- | --- |
| `/data` | The database, backups and chapters being put together. Keep this one safe. |
| `/manga` | Finished manga, one folder for each series. |
| `/manhwa` | Finished manhwa. Leave this line out if you want a single library, and shorten `LIBRARY_DIRS` to match. |

Every other option is on [Docker settings](docker-settings.html).

## If you installed it as TCBScanner

Sakurarr used to be called TCBScanner. A service named `tcbscanner` and settings that start with `TCB_` keep working, so you do not have to rename anything.

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
  <img src="docs/logo-light.svg" alt="Sakurarr" width="256">
</picture>

**Manga in bloom.**

Sakurarr watches manga and manhwa sites and saves new chapters to your library as CBZ files.<br>
It runs in Docker and works like Sonarr.

[Install](#install) · [Wiki](https://deepdaddyttv.github.io/Sakurarr/) · [Supported sites](https://deepdaddyttv.github.io/Sakurarr/sources.html) · [What's new](CHANGELOG.md)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://deepdaddyttv.github.io/Sakurarr/assets/img/library-dark.webp">
  <img src="https://deepdaddyttv.github.io/Sakurarr/assets/img/library-light.webp" alt="The Series page, with ten covers. A colored bar under each one shows its state.">
</picture>

## What it does

- **Finds series.** Search by title, or paste a link from any of the 36 supported sites.
- **Keeps up by itself.** Every monitored series is checked once a day, and new chapters download on their own.
- **Fills the gaps.** A backup source steps in when the main one is down or misses a chapter.
- **Takes what you have.** Finds the series folders already on your disk and matches them for you. Or import a reading list from AniList, MyAnimeList and others.
- **Fits your reader.** The files open in Kavita, Komga and any other app that reads CBZ.

## Install

You need Docker with Compose on a 64-bit Intel or AMD computer.

1. Make a folder, and save this in it as `compose.yaml`:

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

2. In that folder, run:

   ```
   docker compose up -d
   ```

3. Open <http://localhost:18080>. You should see an empty library.

> [!WARNING]
> Sakurarr has no sign-in until you set one. If anyone else can reach the address, [turn it on](https://deepdaddyttv.github.io/Sakurarr/sign-in.html) first.

Already have a manga folder, or want another port? See [Install](https://deepdaddyttv.github.io/Sakurarr/install.html) in the wiki.

## Add your first series

1. Open **Add new**, then type a title or paste a link.
2. Press **Add** beside the right result.
3. Choose what to monitor, and press **Add series**.

The first chapters go into the queue and download one at a time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://deepdaddyttv.github.io/Sakurarr/assets/img/add-dark.webp">
  <img src="https://deepdaddyttv.github.io/Sakurarr/assets/img/add-light.webp" alt="Add new, with two results for a search. Each has an Add button.">
</picture>

## See every chapter

Each series page shows what you have, what is missing and where it came from.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://deepdaddyttv.github.io/Sakurarr/assets/img/series-dark.webp">
  <img src="https://deepdaddyttv.github.io/Sakurarr/assets/img/series-light.webp" alt="The page of one series, with its cover, its source and a list of chapters.">
</picture>

## Use it on your phone

Open Sakurarr in the phone's browser, and [add it to the Home Screen](https://deepdaddyttv.github.io/Sakurarr/phones.html) to use it like an app.

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://deepdaddyttv.github.io/Sakurarr/assets/img/phone-dark.webp">
  <img src="https://deepdaddyttv.github.io/Sakurarr/assets/img/phone-light.webp" alt="The library on a phone." width="270">
</picture>
&nbsp;&nbsp;
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://deepdaddyttv.github.io/Sakurarr/assets/img/phone-series-dark.webp">
  <img src="https://deepdaddyttv.github.io/Sakurarr/assets/img/phone-series-light.webp" alt="One series on a phone." width="270">
</picture>
</div>

## Update

Run this in the folder with your `compose.yaml`. Your library, settings and files stay where they are.

```
docker compose pull
docker compose up -d
```

## Get help

| If you want to | Read |
| --- | --- |
| Fix something that stopped working | [Troubleshooting](https://deepdaddyttv.github.io/Sakurarr/troubleshooting.html) |
| Change folders, ports or other options | [Docker settings](https://deepdaddyttv.github.io/Sakurarr/docker-settings.html) |
| Choose how files are named | [Naming formats](https://deepdaddyttv.github.io/Sakurarr/naming.html) |
| Save or restore your library | [Backups](https://deepdaddyttv.github.io/Sakurarr/backups.html) |
| Use Sakurarr from scripts | [API](https://deepdaddyttv.github.io/Sakurarr/api.html) |

## Support

If Sakurarr has been useful, you can support the project here:

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-7f2f4f?style=for-the-badge&logo=buymeacoffee&logoColor=white)](https://buymeacoffee.com/DeepDaddyTTV)

## Before you start

Use Sakurarr only for content you are allowed to keep. It reads public pages and does not get around sign-ins, paywalls or copy protection. The screenshots use made-up series.

Sakurarr is free to use under the [MIT license](LICENSE).

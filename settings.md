---
description: What each option on the Settings page does.
---
**Settings** holds the options that apply to the whole library. Press **Save changes** at the top when you are done.

{% include shot.html name="settings" alt="Settings, with Media management and Sources and metadata." %}

## Media management

- **Naming format:** what new CBZ files are called. See [Naming formats](naming.html).
- **Root folders:** where files go. These are set in Docker. See [Docker settings](docker-settings.html).

## Library folders

Sakurarr looks through your library folders for files you add, rename or remove yourself.

- **Check the folders:** every 6 hours, every hour, once a day, or only when you press **Check folders now** in Library import. Only file names are compared, so a check is quick.
- **When a new series folder appears:** list it in [Library import](library-import.html), or import it if the match is certain. An automatic import does not download missing chapters.
- **When a chapter's file is gone:** list it as missing, or stop monitoring the chapter. It is never downloaded again without asking.
- **When a new file appears in a series:** link it to its chapter, or list it and let you choose. Files named with the series' naming format are always linked.
- **Show the number of new folders in the menu:** the amber number beside Library import.

## Sources and metadata

- **Default metadata:** AniList, MangaUpdates or Atsumaru. It provides names, covers, and Ongoing or Ended. A series can use a different one in **Edit**.
- **Daily check:** when every monitored series is checked. The time is always Eastern time, whatever `TZ` is set to.
- **View supported sites:** the full list, with links.

## Downloads

**Rate-limited downloads** helps with sites that block you for a while when you download too many chapters at once. It is off until you turn it on.

- After 15 chapters from one site in 24 hours, the next ones start 5, 15, 30 or 60 minutes apart. A few new chapters at a time still download right away.
- A [bulk source](sources.html#bulk-downloads) you chose for a series runs at full speed.
- Atsumaru is always spaced out, even with this off. Two [Docker settings](docker-settings.html) change its pace.

It makes a block less likely, but cannot rule one out. If a site still refuses, Sakurarr [pauses it](troubleshooting.html#downloads-from-a-site-are-paused).

## Torrents and Usenet

Connects Prowlarr, qBittorrent and SABnzbd. See [Torrents and Usenet](releases.html).

- **Test all:** tries each connection with what is in the form, before you save it.
- **After importing a torrent:** keep it, so it goes on seeding, or remove it and its files.
- **Search and download without asking:** never, for big backlogs, or only for chapters the sites cannot deliver. See [Let Sakurarr search by itself](releases.html#let-sakurarr-search-by-itself).
- **Largest download:** larger releases are not downloaded by themselves.

## Connect

Enter the address of Kavita or Komga to get a **Read in** button on every series page. `{series}` in the address becomes the title, so a search link works well:

```
https://reader.example.com/search?query={series}
```

The exact address depends on your reader. Search for something there, copy the address, and replace the title with `{series}`.

## Interface

These are saved in your browser and apply right away.

- **Theme:** dark, light, or match your system.
- **Open the library as:** posters or a table.

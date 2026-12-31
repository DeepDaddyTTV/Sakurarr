---
title: Series
description: What the library, its colors and each series page show.
---
**Series** is your library. Each cover opens a page with everything about that series.

## The library

{% include shot.html name="library" alt="The Series page, with ten covers and a colored bar under each." %}

The number under a cover is the chapters you have out of the ones you want. The bar shows the state:

| Bar | Meaning |
| --- | --- |
| <span class="key" style="background:var(--blue)"></span> Blue | **Up to date.** You have every chapter so far, and the series is ongoing. |
| <span class="key" style="background:var(--green)"></span> Green | **Complete, ended.** You have every chapter, and the series has ended. |
| <span class="key" style="background:var(--red)"></span> Red | **Missing, monitored.** Some chapters have no file. |
| <span class="key" style="background:var(--amber)"></span> Amber | **Missing, unmonitored.** Some chapters have no file, and the series is not monitored. |
| <span class="key" style="background:var(--purple)"></span> Purple | **Queued or downloading.** |

- **Posters** or **Table** switches between covers and a list.
- The sort and filter menus are at the right of the toolbar.
- **Select** lets you monitor, unmonitor, download or delete several series at once.
- **Update all** checks every monitored series now.
- Press <code>/</code> to jump to the search box.

## NSFW series

NSFW series are hidden until you ask for them. The **NSFW** button in the toolbar shows or hides them, also in Wanted, Queue and History. It appears once your library has an NSFW series, and each browser remembers your choice.

A series is marked when AniList lists it as adults only, when MangaUpdates lists it as Adult or Hentai, or when it comes from a site for adult series (HentaiHere, nhentai and Omega Scans). To decide yourself, open **Edit** and set **NSFW** to always or never.

Hidden series are still checked and downloaded. A problem with one still shows in System.

## The page of a series

{% include shot.html name="series" alt="A series page, with its details at the top and a group of chapters below." %}

Chapters are in groups of 50 that open and close. The status of each one is **CBZ**, **Downloading**, **Queued**, **Paused**, **Missing**, **Failed** or **Not chosen**. A chapter that failed shows the reason, and one that waits for its site shows when it starts. **Paused** means that the site [refused too many requests](troubleshooting.html#downloads-from-a-site-are-paused).

- **Refresh & scan** looks for new chapters now.
- **Download missing** queues every monitored chapter without a file.
- Click a chapter that has a file to save the CBZ to your device.
- The arrows beside a chapter download it again. The current file stays until the new one is complete.

## Change a series

**Edit** has the same choices as adding a series, and these:

{% include shot.html name="edit" alt="The Edit dialog of a series, with its sources, metadata match and naming format." %}

- **Source:** the site checked first. When you change it or the backup sources, Sakurarr reads the chapter list again right away. Files you already have stay as they are. A chapter without a file is removed from the list if none of the sources list it.
- **Backup sources:** other supported pages, one on each line. They fill in missing chapters, and take over if the main source fails.
- **Bulk downloads from:** the backup source to use when more than 5 chapters are waiting. See [Bulk downloads](sources.html#bulk-downloads).
- **Metadata match:** the right entry on AniList, MangaUpdates or Atsumaru. It sets the cover, the type, and Ongoing or Ended. It does not change where chapters come from.
- **Poster:** pick a different cover.
- **Old files:** tick the box and save to find chapters in the series' folder that are not on the source's list. You see the files first, and nothing is deleted until you confirm.
- **Clear chapter list and rescan:** forgets the chapters and reads the source again. Use it after fixing a wrong source. Your files stay on disk unless you tick the box.

## Files without a chapter

A note on the series page tells you when its folder has files that belong to no chapter. Press **Match files**, choose the chapter for each file, then press **Link**. You can also add a file as a new chapter, or leave it alone. Nothing is renamed or deleted.

## Delete a series

**Delete** removes the series, its chapter list and its history from Sakurarr. The CBZ files stay on disk.

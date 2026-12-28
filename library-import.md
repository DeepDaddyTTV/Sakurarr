---
description: Bring in folders of CBZ files or a reading list from another site.
---
**Library import** brings in what you already have: folders of CBZ files, or a reading list from another site.

{% include shot.html name="import" alt="Library import, a table of folders that are not in the library, each with a suggested series and how many chapters you have." %}

## Folders on disk

Sakurarr looks through your library folders for CBZ files. Every folder that is not in your library yet is listed, with the series it most likely is.

1. Open **Library import**. Folders with a certain match are ticked.
2. Check the series beside each folder. Press the pencil to pick another one.
3. Under **Monitor**, choose which chapters to follow.
4. To fill the gaps as well, tick **Also download the missing chapters** at the bottom.
5. Press **Import**.

You can leave the page while the files are read. Nothing is downloaded for a series until that is done. Your files are never moved, renamed or changed.

If you do not tick the box, chapters that are not in the folder are listed as **Missing** and wait for you. New chapters are still downloaded.

### If a folder says "possible matches" or "No match found"

Sakurarr picks a series only when the title is the same and at least 9 out of 10 files are on the source's list. Otherwise it waits. It also waits for color editions, which have the same title and numbers as the normal one. Press **Choose** or **Search** to:

- pick a series from the list, which shows how many of your files fit
- search by another title, or paste a link to the series
- import the files without a source, which lists them but never downloads anything
- hide the folder. Choose **Hidden folders** at the top right to see it again

### Names Sakurarr understands

A file is linked by the chapter number in its name, such as `Title 012.cbz`, `Title c012.cbz`, `Title - Chapter 12.cbz` or `Title Season 2 Ch. 5.cbz`. The CBZ files have to be directly in the series' folder.

Files without a clear chapter number, such as volumes, extras or two chapters in one file, are not guessed. See [Files without a chapter](library.html#files-without-a-chapter).

### Pick a folder by hand

Press **Browse folders** at the top, open the folder of one series, then press **Import this folder**. Here you can also rename the files with your naming format.

## Reading list

Sakurarr reads lists from AniList, MyAnimeList, MangaUpdates, Atsumaru, Kenmei, Kitsu and Comick. It never asks for your password there.

1. Press **Reading list** at the top. Enter a public AniList username and press **Import list**. For any other site, export your list there and upload the CSV, JSON or XML file.
2. Untick the titles you do not want, then press **Find sources**.
3. Check the source beside each title. Choose **Another link** to paste your own.
4. Press the **Add** button at the bottom.

Titles with a source are monitored, and only new chapters are downloaded. To get older ones, [monitor them](monitoring.html) on the series page. Titles without a source are added without monitoring, and keep your status and progress.

One list can have up to 2,500 titles.

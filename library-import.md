---
description: Bring in folders of CBZ files or a reading list from another site.
---
**Library import** brings in what you already have: folders of CBZ files, or a reading list from another site.

{% include shot.html name="import" alt="Library import, with Folders on disk on the left and Reading list on the right." %}

## Folders on disk

The folder has to be inside one of your library folders, with the CBZ files directly in it.

1. Open **Library import** and press **Browse folders**.
2. Open the folder of one series, then press **Import this folder**.
3. Check the title. To keep getting new chapters, paste a link to the series under **Source link**.
4. Press **Import series**.

The series page opens with every chapter marked **CBZ**. The files are not moved or changed, unless you tick **Rename the files with this naming format**.

If Sakurarr refuses a folder, the message names the file. Usually a CBZ is damaged or has no images, or two files have the same chapter number.

## Reading list

Sakurarr reads lists from AniList, MyAnimeList, MangaUpdates, Atsumaru, Kenmei, Kitsu and Comick. It never asks for your password there.

1. Enter a public AniList username and press **Import list**. For any other site, export your list there and upload the CSV, JSON or XML file.
2. Untick the titles you do not want, then press **Find sources**.
3. Check the source beside each title. Choose **Another link** to paste your own.
4. Press the **Add** button at the bottom.

Titles with a source are monitored, and only new chapters are downloaded. To get older ones, [monitor them](monitoring.html) on the series page. Titles without a source are added without monitoring, and keep your status and progress.

One list can have up to 2,500 titles.

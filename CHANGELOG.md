# Changelog

## 2.7.4

- Covers load without waiting for Jikan, a slower artwork service that delayed each series by about 20 seconds when it was down. It is now asked only when no other source has a cover, or when you change a poster, and skipped for 10 minutes after it fails.
- Covers are looked up two at a time instead of one.

## 2.7.3

### After you update

- Chapters that were left waiting in the queue start downloading again when the app starts.
- The next scan may find chapters that earlier versions missed, such as a second season or a prologue. Monitored series download them.
- Your existing database is upgraded automatically, and CBZ files you already have are left alone.

### Protecting your library

- Importing a file that is not a Sakurarr export no longer erases the library. Every import now saves the current library to `/data/backups` first and keeps the last 10 copies.
- Two chapters that get the same file name no longer overwrite each other. The second one has its chapter number added.
- A web page or error message sent in place of an image no longer ends up inside a CBZ. The chapter is marked failed with the reason.
- Delete, Check now, Queue missing and Monitor no longer appear on a search preview, where they acted on the previously selected series. Delete now names the series it will remove.
- Saving a series' settings keeps the poster you picked and any custom folder.
- "Clear index and rescan" with file deletion now downloads the deleted chapters again.

### Downloads and scans

- Waiting chapters survive a restart. Before, only the chapter being downloaded was resumed.
- Series take turns after each chapter, so one long queue no longer holds up the others or the daily scan.
- A daily scan interrupted by a restart continues with the series it had not reached.
- A chapter that hits an unexpected error is marked failed instead of staying on "Downloading".
- Deleting a series during a download stops it cleanly and leaves no stray file.
- Seasons that restart at chapter 1 are kept apart, and prologues and side stories no longer take a number from their web address. `007` and `7` count as the same chapter.
- Chapters of other series shown on the same page are ignored.
- Sources slightly ahead of the catalog's chapter count are accepted.
- Blank titles, unsupported sites and folders outside the library are refused when you add a series.

### Interface

- The page no longer freezes while chapter files on slow or network drives are checked.
- Automatic refreshes no longer clear unsaved settings, import forms, or your title selection.
- AniList import by username now sends the request and uses AniList's list query.
- Switching series quickly no longer shows the wrong chapter list.
- The queue shows the full number of waiting chapters instead of stopping at 120.
- Activity shows why a scan or download failed, lists finished chapters as downloaded, and no longer shows queued chapters in red.
- Error messages are plain sentences instead of raw server output.
- Phones no longer zoom in when you tap a field, and the time field matches the others. Stray white lines are gone from the bottom bar.

### Speed

- Images are stored in the CBZ without a second round of compression, which did not make them smaller.
- Clearing a series with a long history is much faster. The activity log now keeps the latest 10,000 entries.
- The page reloads chapters and redraws sections only when something changed, and stops refreshing while its tab is hidden.
- Missing artwork is looked up again after an hour instead of on every refresh.

### Security

- Optional login: set `AUTH_USERNAME` and `AUTH_PASSWORD` to require a sign-in. It is off by default.
- The artwork loader only fetches images from public addresses, and chapter links only serve CBZ files inside the library folders.
- Series titles can no longer run code in the Details tab.

## 2.7.2

- "Add existing local series" and "Import a reading list" open their forms on phones.
- Closing Settings after rotating the screen returns to the previous view instead of a blank page.
- Success and error messages appear in every phone view.
- Short phone views start at the top of the screen, and 320px screens no longer scroll sideways.
- A damaged identity file marks the chapter failed instead of leaving it on "Downloading".

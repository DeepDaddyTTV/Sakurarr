# Changelog

## 2.20.1

### Fixed

- Kavita and other readers no longer list the work folder as a series when it is inside the library. Pages of an unfinished chapter now have names that readers skip, and pages left from before are renamed at the next start. The finished files are the same as before.

## 2.20.0

### Added

- **Search by itself**, in Settings under Torrents and Usenet: Sakurarr can search for releases and download them without asking. Choose **For big backlogs, before the sites** or **Only for chapters the sites cannot deliver**. It is off until you choose one.
- Only a release that is certain is downloaded: the exact title, known chapters, mostly chapters you are missing, and not larger than **Largest download**. The series page tells you about the others, and History says what was downloaded by itself.
- If such a download fails or stands still for 24 hours, its chapters come from the sites again, and that release is not tried a second time.
- **Torrents and Usenet**, in a series' Edit window, keeps Sakurarr from searching for that series by itself.

## 2.19.0

### Added

- Sakurarr downloads from several sites at once, with one chapter at a time from each site and for each series. A slow, paused or spaced out site no longer holds up chapters from other sites. No site gets more requests at once than before.

### Fixed

- Two chapters that get the same file name are never saved over each other, also when one comes from a site and the other from a torrent or Usenet release.

## 2.18.2

### Fixed

- The buttons above a series no longer overlap on a phone.

## 2.18.1

### Changed

- Sakurarr adds its `sakurarr` category to SABnzbd by itself, when you press **Test all** or download the first release. Before, you had to add it.
- If Sakurarr cannot open the folder qBittorrent normally saves to, it uses a folder from `SAKURARR_DOWNLOAD_FOLDERS` for its own downloads. qBittorrent's own settings stay as they are.

## 2.18.0

### Added

- **Options**, the cog in the queue, chooses what the queue shows: source, source type, chapter title, status, progress and the date a chapter was found. Each browser keeps its own choice, so a phone and a computer can differ.
- Phones now show where each queued chapter comes from, and when a waiting one starts.
- The queue can be filtered by source, with the number of chapters from each site or download client.
- **Change source** moves the selected chapters to another site, for example when one refuses downloads. It first checks which chapters that site has. Only equal chapter numbers move, and you choose whether the others stay where they are or leave the queue. A series that matches poorly is left out unless you tick it.
- If the site is not a source of the series yet, Sakurarr looks for the series there and asks you to confirm it. It is then kept as a backup source.

A moved chapter is not spaced out by **Rate-limited downloads**, except on Atsumaru, the same as a bulk source. Chapters found later still come from the main source.

### Changed

- Selecting everything in the queue now includes the chapters past the first 250.

## 2.17.2

### Added

- `SAKURARR_DOWNLOAD_FOLDERS` tells Sakurarr where it finds the downloads of a qBittorrent or SABnzbd that runs on Windows, outside Docker. For example, `D:\Downloads=/downloads`.

## 2.17.1

### Fixed

- Every series with queued chapters gets equal turns again. Before, each press of a download button gave that series one more place in line, so a series queued in several steps held up the others.

## 2.17.0

### Added

- **Search releases** on a series page finds torrents and Usenet releases through Prowlarr. It reads which volumes and chapters each one holds, and lists the ones that fill the most missing chapters first. Downloads go to qBittorrent or SABnzbd, in a category of their own called `sakurarr`. Connect and test all three in **Settings**, under **Torrents and Usenet**.
- A volume becomes one CBZ per chapter when its page names say where each chapter starts. Any other volume stays one file, and its chapters come from MangaDex's volume list.
- When Sakurarr cannot tell which chapters are in a file, or is not certain about a release, the queue says **Needs you**. Nothing is imported until you choose the chapters.
- Chapters a release does not have can come from the series' own source. Chapters that already have a file are never replaced.
- Torrents stay in qBittorrent and go on seeding, unless you choose to remove them. Usenet downloads are cleared once every file is imported.
- CBR files in a download are read as well.

Sakurarr needs to see the folder that qBittorrent and SABnzbd save to, under the same path as they do. Passwords and API keys are left out of the backup you can download.

## 2.16.1

### Fixed

- After an update, Safari could reopen a tab with the old page, and new settings such as **Bulk downloads from** were missing until a reload. The page now knows its own version and reloads itself when the server runs another one.
- A page stopped refreshing for good when the server never answered one of its requests. It now gives up after 30 seconds and tries again.

## 2.16.0

### Added

- A series page shows why a queued chapter is not moving. When its site refuses downloads, a note says so and when Sakurarr tries again, and the chapter reads **Paused** with the same time. When a site's chapters are spaced out, each one shows when it starts.

### Fixed

- Restarting or updating Sakurarr no longer forgets that a site asked for a break. It waits for the rest of the pause, and still counts the chapters of the last 24 hours.

## 2.15.0

### Added

- **Add new** recommends which site to follow and which to keep as backups. It compares the sites' chapter lists: the main source has the newest chapters with few gaps, and up to two backups number the series the same way and have the most of its chapters. When the main source refuses big downloads, as Atsumaru does, a backup is recommended for those.
- The dialog shows every site in one table with the reason, and the recommended ones already chosen. You can change any of it. When you paste a link, that site stays the main source. It also looks for the series on the sites the search did not ask, so there are more backups to choose from.
- The first three search results on several sites show their recommended sources as well.

### Changed

- A site that numbers a series differently, or that cannot be read, is no longer chosen as a backup by itself when you add a series.

## 2.14.0

### Added

- **Bulk downloads from**: choose one of a series' backup sources for big downloads, in **Edit** or when you add it. It is used when more than 5 chapters are waiting. The main source still decides the chapter list and supplies new chapters.
- Only chapters with the same number come from the bulk source, so nothing is doubled. The others, and any it cannot deliver, come from the main source. **Edit** shows how many of the missing chapters match before you save.
- **Rate-limited downloads**, in Settings: spaces out large requests on every site to help prevent blocks. After 15 chapters from one site in 24 hours, the next ones start 5, 15, 30 or 60 minutes apart. It is off until you turn it on. A bulk source runs at full speed. Atsumaru stays spaced out whatever you choose.
- The queue says which site is spaced out or paused, and when each of its chapters starts.

## 2.13.3

### Changed

- Long Atsumaru queues now download about 100 chapters a day. After 15 chapters in 24 hours, the next ones start at least 15 minutes apart instead of 5. `SAKURARR_ATSUMARU_GAP_MINUTES` still changes this.

## 2.13.2

### Changed

- Long Atsumaru queues are spread out more, because others report that the site refuses requests after about 20 chapters. After 15 chapters in 24 hours, the next ones start at least 5 minutes apart. `SAKURARR_ATSUMARU_FULL_SPEED` (chapters) and `SAKURARR_ATSUMARU_GAP_MINUTES` change this.

## 2.13.1

### Fixed

- When a site answers "429 Too Many Requests", Sakurarr now pauses downloads from that site and keeps its chapters in the queue. Before, every queued chapter failed one after another. It waits as long as the site asks, or 15 minutes if the site does not say, and longer after each new refusal, up to 6 hours. Then it tries one chapter before going on. Downloads from other sites continue. System shows which site is paused and when it is tried again.

### Changed

- Long Atsumaru queues download more slowly, because the site refuses them. After 50 chapters in 24 hours, the next ones start at least 4 minutes apart.

Chapters that already failed stay as they are. Queue them again yourself once the site accepts requests.

## 2.13.0

### Added

- Five more sites: **MangaHere**, **FanFox**, **Omega Scans**, **HentaiHere** and **nhentai**. Search for a title or paste a link, as with any other site.
- Series from Omega Scans, HentaiHere and nhentai start marked as NSFW, so they are hidden until you show NSFW series. **Edit** can change this for one series. These three sites are only searched when no other site has the title.
- An nhentai gallery is added as a series with one chapter.
- Chapters that still cost coins on Omega Scans are left out until they are free.
- Works labelled as sexualizing minors are left out of search and cannot be added from these sites.

## 2.12.0

### Added

- NSFW series are hidden in the library until you ask for them. A new **NSFW** button shows or hides them, and works together with every filter. Wanted, Queue and History follow the same button, and so do the numbers in the menu. Your choice is remembered in each browser, and the button only appears once your library has an NSFW series.
- Sakurarr marks a series as NSFW when AniList lists it as adults only, when MangaUpdates lists it as Adult or Hentai, or when it comes from a site where everything is adult. **Edit** has a new choice to always or never mark a series.

Hidden series are still checked and downloaded as before.

## 2.11.1

### Fixed

- Library import no longer ticks a folder with a color edition, such as "Title (Color)". Its title and chapter numbers are the same as the normal edition, so you choose the series.

## 2.11.0

### Added

- **Library import** lists every folder of CBZ files that is not in your library. Each one comes with a suggested series, its source, and how many of its chapters you have. Pick the ones you want and import them together. Your files are never moved, renamed or changed.
- If Sakurarr is not certain which series a folder is, it waits for you. Choose from the possible matches, search by title or link, import the files without a source, or hide the folder.
- An import shows how many files have been read and how long is left. Nothing is downloaded until a series' files are read, and missing chapters are only downloaded if you ask for it.
- Sakurarr checks the library folders every 6 hours for files you added, renamed or removed yourself. Settings has a new part for this, **Library folders**: how often to check, and what to do with new folders, new files and missing files. New folders can be imported automatically when the match is certain.
- A series page shows when its folder has files that belong to no chapter. **Match files** lets you choose the chapter for each one, also for a file that holds several chapters.
- History can show folder changes only, and the menu shows how many folders are not in your library.

### Changed

- Files are linked to chapters by the chapter number in their name, so names from other apps work too. Before, only the exact name from the naming format was linked.
- Each file is opened once and then remembered, so scans of large folders are much faster.
- Reading lists and picking a folder by hand are still in Library import, as buttons at the top.

### Fixed

- Editing a series no longer changes its folder when the folder name has two spaces in a row.
- History no longer calls chapters that were taken off the list "Removed from queue".

## 2.10.7

### Fixed

- After adding a series whose files are already on disk, its history no longer says that all chapters were queued. It says how many were found on disk.

## 2.10.6

### Added

- A scan now notices when a downloaded chapter's file is gone. The chapter is listed as missing with the reason and is not downloaded again on its own. If a file is on disk under the usual name, the chapter is linked to it. Nothing changes while a drive looks offline.
- The Edit window can delete old files: chapters in the series' folder that are not on the source's list. It shows the files first and deletes nothing until you confirm.

### Changed

- The sources decide which chapters a series has. A wanted chapter without a file is removed from the list if no source lists it. Chapters with a file always stay.
- Changing the preferred translator reads the chapter list again right away.

### Fixed

- A series on Atsumaru is no longer listed twice when its translation teams number chapters differently. The preferred team's numbers are used, or the site's first team.
- Series on Atsumaru now use their real poster as the cover. The app used the site's wide share picture, which has the title and rating written on it. Covers are looked up again once after the update.

## 2.10.5

### Changed

- The side bar stays in place while the page scrolls. It scrolls on its own if the window is too short for it.
- The installed version is shown at the bottom of the side bar, and in the slide-out menu on phones.
- There is less empty space around the library, so the color key is easier to reach.

## 2.10.4

### Changed

- Settings that started with `TCB_` now start with `SAKURARR_`, such as `SAKURARR_REQUEST_DELAY`. The old names keep working, so you do not have to change anything. If both are set, the new name is used.

## 2.10.3

### Fixed

- Changing a series' source or backup sources now reads the chapter list again right away. Chapters kept the old site's address until the next scan, so a failed one kept failing there. If the series is monitored, its failed chapters download from the new source. If it is not, nothing downloads on its own.
- Downloading a chapter whose address is on a site the series no longer uses first looks for it on the current sources. If they do not have it, the error says so.
- The arrows on dropdowns are no longer pressed against the right edge.

## 2.10.2

### Changed

- Sakurarr now gives its own name to the sites it reads. It used the app's old name before.
- Covers are looked up again once after the update, because the saved ones were stored under the old name.

## 2.10.1

### Fixed

- The logo files and the browser tab icon no longer have a black line down the middle. A browser may show the old tab icon for a while.

## 2.10.0

### New

- iPhone Duo layout. Closed, or open and held sideways, the controls are icons on the right. Open, the library stays on the left of the fold and one series on the right. Held upright, there are bars at the top and bottom.
- Sakurarr can be added to the Home Screen or installed from a browser, with its own icon.
- When the server cannot be reached, a page says so and has a Try again button. This needs HTTPS.

### Fixed

- The source link in Settings and the clone address in the README use the new repository name.

### After you update

- Other phones, tablets and computers keep the layout they had.
- The example Compose file now calls the service and container `sakurarr`. If you update from the example, run `docker compose up -d --remove-orphans` once so the old container is replaced.

## 2.9.0

### New

- A sign-in page replaces the browser's popup. It has Remember me, which keeps you signed in for 7 days after your last visit, and a note on where the password is set.
- Log out from the account menu at the top right.
- After 10 wrong passwords, signing in pauses for 5 minutes.

### After you update

- Your username and password stay the same. Sign in once on the new page in each browser.
- Uptime monitors and scripts that use Basic Auth keep working without changes.

## 2.8.0

### A new layout

- Sakurarr now works like Sonarr v5: a menu on the left, a toolbar for each page, and one page per job. On phones the menu slides out.
- The library is a wall of posters, or a table, with sorting, filters and a Select mode for changing several series at once.
- Each series has its own page, with chapters in groups of 50 that fold.
- Add new searches by title or link. The same title on several sites is one result, and the other sites become backup sources.
- One Monitor menu (all chapters, new chapters only, none) replaces two separate checkboxes.
- Wanted lists every missing chapter in the library with the reason. Queue, History and System have their own pages, and System lists problems that need attention.

### New

- Monitor a single chapter, a group or a range.
- Remove chapters from the queue, including the one downloading.
- See page progress while a chapter downloads.
- Ongoing and Ended labels, looked up on AniList, MangaUpdates or Atsumaru once a week.
- Download a chapter again. The current file stays until the new one is complete.

### Changed

- Chapters you never chose to download no longer count as missing. "Download missing" now fetches only monitored chapters.
- Checking an unmonitored series by hand lists new chapters without downloading them.
- Monitored chapters without a file are downloaded at the next daily check, except failed ones and those you removed from the queue.
- An old error disappears when you change a series' source.

### After you update

- The database is upgraded automatically. A copy of the old one is saved first as `backups/app-before-2.8.0.db` in the data folder. Library exports made by this version cannot be imported into older versions.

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

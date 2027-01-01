---
description: Find torrents and Usenet releases through Prowlarr, and turn them into chapters.
---
Sakurarr can fill many missing chapters at once from torrents and Usenet. Prowlarr finds the releases, and qBittorrent or SABnzbd downloads them. You need Prowlarr and at least one of the other two.

## Give Sakurarr the downloads folder

Sakurarr reads finished downloads itself, so it needs the folder they are saved in. The path must be the same as in qBittorrent and SABnzbd. If they save to `/downloads`, add that folder to Sakurarr in `compose.yaml`:

```yaml
    volumes:
      - ./data:/data
      - ./manga:/manga
      - /srv/downloads:/downloads
```

Change `/srv/downloads` to the folder on your server, then run `docker compose up -d`.

### When they run on Windows

qBittorrent and SABnzbd that run on Windows, outside Docker, use paths such as `D:\Downloads`. Tell Sakurarr which of its own folders that is:

```yaml
    volumes:
      - "D:/Downloads:/downloads"
    environment:
      SAKURARR_DOWNLOAD_FOLDERS: 'D:\Downloads=/downloads'
```

Put a semicolon between several folders. If qBittorrent normally saves somewhere else, Sakurarr uses one of these folders for its own downloads. This also works when a client in another container uses a different path.

## Connect the services

1. In Sakurarr, open **Settings** and find **Torrents and Usenet**.
2. Enter the address and API key of Prowlarr, and the same for the download clients you use. qBittorrent has a username and password instead of a key.
3. Press **Test all**. Each service says whether it works, and what to change if it does not. This also adds a category called `sakurarr` to SABnzbd. qBittorrent gets it with the first download.
4. Press **Save changes**.

Passwords and API keys are not shown again after you save them, and they are left out of [backups](backups.html).

## Search for releases

1. Open a series and press **Search releases**.
2. Look at **Holds** and **Fills**: the volumes or chapters in each release, and how many of your missing chapters it brings.
3. Press **Download**.

If a release says **Not certain**, press **Check files** to see what is in the torrent first. Nothing from such a release is imported until you have checked the chapters. PDF and EPUB files and novels cannot be used.

Tick **Get the chapters a release does not have** to download the others from the series' own source.

Many series, above all manhwa, are never released as volumes. If nothing is found, try another title, such as the Japanese one.

## Let Sakurarr search by itself

Sakurarr can search and download without asking. This is off until you turn it on.

1. Open **Settings** and find **Search by itself**, at the end of **Torrents and Usenet**.
2. Choose when Sakurarr searches:
   - **For big backlogs, before the sites:** when a monitored series is missing more than 5 chapters. The sites bring what the release does not have.
   - **Only for chapters the sites cannot deliver:** when a chapter has failed on every source.
3. Choose the **Largest download**. Anything larger waits for you.
4. Press **Save changes**. Sakurarr starts with the series you already have.

It searches when you add a series or press **Download missing**, and the sites wait for that search for 2 minutes at most. After that it searches once a week for each series, and looks at the newest releases every 30 minutes.

Only a release that is certain is downloaded:

- The title is exactly the same, and it is known which chapters it holds.
- For a big backlog, it brings more than 5 missing chapters, and at least half of its chapters are missing from your library.
- It is not marked as a PDF, an EPUB or a novel.
- A torrent has at least 2 seeders.

Files you already have are never replaced. For other releases, the series page shows a note with a button to look at them. [History](wanted-and-queue.html) says what was downloaded by itself.

If a download fails or stands still for 24 hours, its chapters come from the sites again. That release is not tried a second time.

To leave out one series, open **Edit** and set **Torrents and Usenet** to **Never search by itself**.

## Follow the download

The download appears in [Queue](wanted-and-queue.html#queue). When it is finished, Sakurarr imports it:

- A volume becomes one CBZ per chapter when its page names say where each chapter starts.
- Any other volume stays one file. Its chapters come from MangaDex's volume list, and each one says **Inside volume 3**, for example.
- A chapter that already has a file is left alone.

## When the queue says Needs you

Sakurarr could not tell which chapters are in a file. Press **Choose chapters**, and enter the first and last chapter of each file. You can also keep a file as an extra or leave it out.

## After the import

- **Torrents** stay in qBittorrent and go on seeding. To remove them instead, change **After importing a torrent** in Settings.
- **Usenet downloads** are cleared once every file is imported. If a file was left out, the download stays.

Removing a download from the queue deletes its files from qBittorrent or SABnzbd. Its chapters go back to **Wanted**.

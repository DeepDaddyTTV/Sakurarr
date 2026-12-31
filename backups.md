---
description: Save the library, restore it, and move it to another computer.
---
A backup is one file with your series, chapter list, history and settings. It does not hold the CBZ files, so back up your library folders separately. Passwords and API keys for [torrents and Usenet](releases.html) are left out too. A restore keeps the ones you have.

## Save a backup

1. Open **System**.
2. Press **Download backup**.

Your browser saves a file whose name starts with `sakurarr-library`.

{% include shot.html name="system" alt="System, with Health, Tasks, Backup and About." %}

## Restore a backup

> Restoring replaces the whole library, its history and the settings with what is in the file.
{: .warning }

1. Open **System** and press **Restore from file**.
2. Choose the file and confirm.

Sakurarr first saves the current library in the `backups` folder of its data folder, and keeps the last 10 of these. Your CBZ files are not touched. If you change your mind, restore the newest file from that folder.

A file that is not a Sakurarr backup is refused, and nothing changes. So is one from a newer version.

## Move to another computer

1. Stop Sakurarr with `docker compose down`.
2. Copy the folder with `compose.yaml`, the data folder and your library folders.
3. Start it there with `docker compose up -d`.

Keep the folder names inside the container the same, such as `/manga`, so that Sakurarr finds its files again.

---
description: Move Sakurarr to a new version without losing the library.
---
An update replaces the app and leaves your library, settings and CBZ files where they are.

## Before you update

1. Read the [changelog](https://github.com/DeepDaddyTTV/Sakurarr/blob/dev/CHANGELOG.md). **After you update** lists anything you have to do or will notice.
2. Open **System** and press **Download backup**.

## Update

1. In the folder with your `compose.yaml`, run:

   ```
   docker compose pull
   docker compose up -d
   ```

2. Look for the new version at the bottom of the side bar. It is also under **About** on the **System** page.

Pages that are already open reload by themselves. Downloads that were interrupted, and chapters still waiting in the queue, continue when the app starts.

## What happens to the database

Sakurarr upgrades the database by itself when it starts. Moving from 2.7 or earlier to 2.8.0 or later first saves a copy as `backups/app-before-2.8.0.db` in the data folder.

> A backup made by a newer version cannot be restored in an older one. Keep a backup from before the update if you may want to go back.
{: .note }

## Stay on one version

Use an exact tag, such as `ghcr.io/deepdaddyttv/sakurarr:2.10.5`, in place of `:dev`. Sakurarr then changes only when you change the tag.

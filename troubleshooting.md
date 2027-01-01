---
description: What to check when a series, a download or the app itself stops.
---
Start with **System**. **Health** lists what needs attention, with the reason.

## A series cannot be checked

The series page shows **The last check failed** and the reason. The site may be down, may have moved, or may be blocking the request.

1. Open the series on the site in your browser. If it does not open there either, wait and try again.
2. If the address changed, press **Change source** and paste the new one.
3. If the site no longer works, choose a different source, or add a [backup source](sources.html#backup-sources).

## Downloads from a site are paused

Some sites refuse requests when there were too many, with the error "429 Too Many Requests". Sakurarr then stops downloading from that site and keeps its chapters in the queue. The series page, **Queue** and **System** show which site is paused and when it is tried again, and a restart does not shorten the wait. Sakurarr waits as long as the site asks, or 15 minutes if the site does not say, and up to 6 hours if it keeps refusing. Other sites continue.

Atsumaru refuses long queues. After 15 chapters in 24 hours, Sakurarr starts the next ones at least 15 minutes apart, which is about 100 a day. Two [Docker settings](docker-settings.html) change this.

To download the waiting chapters elsewhere, [move them to another site](wanted-and-queue.html#move-chapters-to-another-site). To make this less likely, choose another site for [big downloads](sources.html#bulk-downloads), or turn on [Rate-limited downloads](settings.html#downloads).

Chapters that failed with this error before version 2.13.1 have to be queued again by hand.

## A chapter failed

1. Open **Wanted** and read the reason.
2. Press the arrow beside the chapter to try again.

Failed chapters are not tried again by themselves, unless a check finds them at a new address. If the site is gone, press **Edit** on the series and change its **Source**. Sakurarr then reads the new source, and a monitored series downloads its failed chapters from there. If the reason says that the site sent something other than an image, wait a while first.

## New chapters do not download

- Is the series monitored? Its page should say **Monitored**.
- Is the chapter monitored? If it says **Not chosen**, press its bookmark.
- Did the check run? **System** shows the last run and the next one, under **Tasks**.
- Did you remove it from the queue? Then it waits in **Wanted**.

## A folder cannot be found, or Sakurarr cannot save to it

- Check that the drive is connected, and that the folder is under `volumes` in `compose.yaml`.
- Check that every folder in `LIBRARY_DIRS` is also under `volumes`.
- If you set `user`, check that this user can write to the folder.

## Files are missing from disk

If a drive was disconnected, connect it again. A scan changes nothing while a drive looks offline.

If only some files are gone, the next scan lists those chapters as **Missing** and gives the reason. They are not downloaded again on their own. Use **Download missing** on the series page, or the arrows beside one chapter. If a file comes back, the next check links it again, also under another name with the same chapter number.

## Kavita lists the work folder as a series

This happened before version 2.20.1 when `WORK_DIR` was inside the library: Kavita showed each page of an unfinished chapter as a chapter. Update Sakurarr, then scan the library in Kavita. The entry goes away by itself, and your files are not touched.

## The wrong chapters are listed

The source may be a different series with a similar name.

1. Press **Edit**, correct the **Source**, and save.
2. Press **Edit** again, then **Clear chapter list and rescan**.

Your files stay on disk unless you tick the box to delete them.

On Atsumaru, teams can number the same chapters differently. Sakurarr follows the preferred translator you chose, or the site's first team. To use other numbers, press **Edit** and pick another translator.

## You cannot sign in

- After 10 wrong passwords, wait 5 minutes.
- To set a new password, see [Sign-in](sign-in.html#change-or-reset-the-password).

## Sakurarr does not start

Read the last lines of its log:

```
docker compose logs --tail 50
```

- **Set both AUTH_USERNAME and AUTH_PASSWORD, or neither.** Add the one that is missing.
- **exec format error:** the computer is not a 64-bit Intel or AMD one.
- **port is already allocated:** another app uses the port. [Change the left number](docker-settings.html#port).

## Still stuck

[Open an issue on GitHub](https://github.com/DeepDaddyTTV/Sakurarr/issues). Say which version you use, what you did and what the message says. Leave out passwords and private addresses.

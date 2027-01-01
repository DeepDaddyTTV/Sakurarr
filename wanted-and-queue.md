---
description: See what is missing, what is downloading and what happened before.
---
Three pages follow a chapter from missing to done, across the whole library.

## Wanted

**Wanted** lists every monitored chapter that has no file, with the reason.

{% include shot.html name="wanted" alt="Wanted, a table of missing chapters with a reason for each one." %}

- Press the arrow beside a chapter to download it now.
- Press the cross to stop monitoring it.
- Tick several chapters to use **Download** or **Unmonitor** in the toolbar.
- **Retry all** queues everything the filter shows.

## Queue

**Queue** shows the chapters downloading now, with their pages, and the ones waiting. Each site and each series downloads one chapter at a time, and different sites download side by side. Series on the same site take turns, so a long series does not hold up the others.

{% include shot.html name="queue" alt="Queue, with one chapter downloading at 14 of 27 pages and two waiting." %}

The cross removes a chapter from the queue, even while it is downloading. It stays in **Wanted** until you download it or stop monitoring it. The queue continues after a restart.

**Options**, the cog in the toolbar, chooses what the queue shows: the source, its type, the chapter title, the status, the progress and the date the chapter was found. Each browser remembers its own choice.

When a site is spaced out or paused, a note at the top says why, and each of its chapters shows when it starts.

[Torrents and Usenet downloads](releases.html) are in the queue as well. **Needs you** means that you have to choose which chapters a file holds. **Failed** says why, with a button to try again.

### Move chapters to another site

For example, when Atsumaru refuses downloads and WeebCentral has the same chapters:

1. Choose the site in the filter, beside **Options**. The number is how many chapters come from it.
2. Tick the box at the top to select them all, or tick single ones.
3. Press **Change source**, which is **Source** on a phone, and choose the new site.
4. Sakurarr shows how many chapters of each series the site has. Press **Switch**.

- Only chapters with the same number move. You choose whether the others stay where they are or leave the queue.
- If only a few match, the sites may number the series differently. The series is then left out unless you tick it.
- If the site is not a source of the series yet, press **Find it on** and check that it is the same series. It is kept as a [backup source](sources.html#backup-sources).
- Only the chapters waiting now move. To change where new chapters come from, change **Source** in **Edit**.
- When a moved chapter fails, trying it again uses its usual source.

To cancel the chapters instead, press **Remove selected**.

## History

**History** lists downloads and problems, newest first. The filter shows **Main events**, **Downloads**, **Problems** or **Everything**. **History** on a series page shows only that series.

The latest 10,000 entries are kept.

## NSFW series

Wanted, Queue and History leave out [NSFW series](library.html#nsfw-series) while they are hidden. The **NSFW** button shows them again.

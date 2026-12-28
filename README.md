# Sakurarr

Manga in bloom. Sakurarr monitors manga and manhwa sources, tracks chapter state, and packages downloads as CBZ archives.

A Docker container that monitors supported public manga and manhwa series pages, downloads chapter images in page order, packages each chapter as a `.cbz` file, and adds the result to a local manga library.

Use it only for content you are allowed to archive. The app does not bypass logins, paywalls, DRM, or access controls; it only reads public pages you provide and spaces requests out with a configurable delay.

The [wiki](https://deepdaddyttv.github.io/Sakurarr/) has guides for installing, using and fixing Sakurarr.

## Docker Compose

Use this compose file as a starting point:

```yaml
services:
  sakurarr:
    image: ghcr.io/deepdaddyttv/sakurarr:dev
    container_name: sakurarr
    restart: unless-stopped
    user: "0:0"
    ports:
      - 18080:8080
    volumes:
      - ./data:/data
      - ./manga:/manga
      - ./manhwa:/manhwa
    environment:
      TZ: "America/New_York"
      LIBRARY_DIRS: "/manga,/manhwa"
```

Clone and start the container:

```powershell
git clone https://github.com/DeepDaddyTTV/Sakurarr.git
cd Sakurarr
docker compose pull
docker compose up -d
```

Update an existing install:

```powershell
git pull
docker compose pull
docker compose up -d --remove-orphans
```

Open [http://localhost:18080](http://localhost:18080).

Compose settings:

- `image`: `ghcr.io/deepdaddyttv/sakurarr:dev` is built from the `dev` branch and holds the version being tested. `:latest` is published from the `latest` branch once a version is approved as stable.
- `container_name`: Friendly Docker container name.
- `restart`: Keeps the scanner running after Docker or host restarts.
- `user`: Runs the container as `root` by default so mounted manga folders can be written even when the host folder owner does not match a container user.
- `ports`: Maps the host web port to the container web port. `18080:8080` makes the app available at `http://localhost:18080`.
- `./data:/data`: Stores the SQLite database and temporary download work files.
- `./manga:/manga`: Stores finished manga CBZ files. Change the left side to attach an existing manga library, for example `D:/Manga:/manga` or `/srv/manga:/manga`.
- `./manhwa:/manhwa`: Stores finished manhwa CBZ files in a separate library root.
- `TZ`: Time zone used by the container for logs and scheduled checks.

Supported environment variables:

- `TZ`: Time zone used by the container for logs and scheduled checks. Default: Docker image default if unset.
- `DATA_DIR`: Container path for the database and state files. Default: `/data`.
- `LIBRARY_DIR`: Container path where finished CBZ files are written. Default: `/manga`.
- `LIBRARY_DIRS`: Comma-separated list of selectable library roots. Use `/manga,/manhwa` to keep manga and manhwa separate. When set, it takes precedence over `LIBRARY_DIR`.
- `WORK_DIR`: Container path for temporary image downloads before packaging. Default: `/data/work`.
- `TCB_SCHEDULER_INTERVAL_HOURS`: How often the background scheduler wakes up to look for due series, in hours. Default: `1`.
- `AUTH_USERNAME` and `AUTH_PASSWORD`: Set both to require a sign-in. Leave both unset if a proxy already protects the app. Browsers get a sign-in page, and Remember me keeps you signed in for 7 days after your last visit. Monitors and scripts can send the same username and password with Basic Auth. Changing either value signs everyone out. Use HTTPS so the password is not sent in the clear. Default: no sign-in.
- `TCB_REQUEST_DELAY`: Delay between source requests, in seconds. Default: `0.8`.
- `APP_VERSION`: Version shown on the System page. The GitHub image pipeline reads the release version from the root `VERSION` file.

Downloads interrupted by a container or host restart, and chapters still waiting in the queue, continue when the app starts again.

Reading lists can be imported from the Library import page using CSV, JSON, or XML exports from Atsumaru, MyAnimeList, AniList, Kenmei, MangaUpdates, Kitsu, or Comick. Public AniList lists can also be imported by username. Imported titles stay unmonitored until a supported chapter source is added with Edit; the import preserves list status and reading progress and never asks for provider credentials.

## Supported Sites

The current release supports 31 domains. This rollout keeps the easy public HTML-compatible sources from the EverythingMoe manga and manhwa lists, and now adds coverage for a few more live structures that do not use the original TCB layout.

| Site | Domain | Provider family |
| --- | --- | --- |
| [TCB One Piece Chapters](https://tcbonepiecechapters.com/) | `tcbonepiecechapters.com` | Custom TCB HTML |
| [OP Chapters](https://opchapters.com/manga/one-piece/) | `opchapters.com` | WordPress-style manga HTML |
| [Mangalink](https://linkmanga.com/) | `linkmanga.com` | WordPress-style manga HTML |
| [PAWMANGA](https://pawmanga.com/) | `pawmanga.com` | WordPress-style manga HTML |
| [Mangaclash](https://toonclash.com/) | `toonclash.com` | WordPress-style manga HTML |
| [Aqua Manga](https://aquareader.org/) | `aquareader.org` | WordPress-style manga HTML |
| [Mangahot](https://manhuahot.com/) | `manhuahot.com` | WordPress-style manga HTML |
| [CoffeeManga](https://coffeemanga.ink/) | `coffeemanga.ink` | WordPress-style manga HTML |
| [MangaSushi](https://mangasushi.org/) | `mangasushi.org` | WordPress-style manga HTML |
| [Mangazin](https://mangazin.org/) | `mangazin.org` | WordPress-style manga HTML |
| [Manhwatoon](https://manhwatoon.me/) | `manhwatoon.me` | WordPress-style manga HTML |
| [Kingofshojo](https://kingofshojo.com/) | `kingofshojo.com` | WordPress-style manga HTML |
| [Rokari Comics](https://rokaricomics.com/) | `rokaricomics.com` | WordPress-style manga HTML |
| [Reset Scans](https://reset-scans.org/) | `reset-scans.org` | WordPress-style manga HTML |
| [Flame Scans](https://flamescans.lol/) | `flamescans.lol` | WordPress-style manga HTML |
| [Flame Comics](https://flamecomics.xyz/) | `flamecomics.xyz` | Next.js series HTML |
| [Mangack](https://mangack.com/) | `mangack.com` | WordPress-style manga HTML |
| [MangaRead](https://mangaread.org/) | `mangaread.org` | WordPress-style manga HTML |
| [Lilymanga](https://lilymanga.net/) | `lilymanga.net` | WordPress-style manga HTML |
| [Rawkuma](https://rawkuma.net/) | `rawkuma.net` | WordPress-style manga HTML |
| [KDT Scans](https://silentquill.net/) | `silentquill.net` | WordPress-style manga HTML |
| [Galaxy Manga](https://galaxymanga.io/) | `galaxymanga.io` | WordPress-style manga HTML |
| [Manhuarm MTL](https://manhuarmtl.com/) | `manhuarmtl.com` | WordPress-style manga HTML |
| [Today Manga](https://todaymanga.com/) | `todaymanga.com` | Book chapter-list HTML |
| [Temple Scan](https://templescan.net/) | `templescan.net` | Serialized comic HTML |
| [Diva Scans](https://divascans.com/) | `divascans.org` | Serialized comic HTML |
| [ManhwaZ](https://manhwaz.com/) | `manhwaz.com` | Webtoon portal HTML |
| [ManhwaHub](https://manhwahub.net/) | `manhwahub.net` | Webtoon portal HTML |
| [KuraManga](https://kuramanga.com/) | `kuramanga.com` | Flat series slug HTML |
| [WeebCentral](https://weebcentral.com/) | `weebcentral.com` | WeebCentral HTML fragments |
| [Atsumaru](https://atsu.moe/) | `atsu.moe` | Atsumaru catalog and reader API |

If a supported site changes its markup or introduces stricter bot protection, that site may need a provider refresh before scans succeed again.

Title search checks WeebCentral and Mangack first for fast broad coverage. It only queries the remaining searchable providers when those two return no matches.

## Pages

The app is laid out like Sonarr, with one page per job:

- **Series**: the library as posters or a table, with sorting, filters and a Select mode for changing several series at once. The bar under each cover shows its state: up to date, complete, missing, or downloading.
- **Add new** and **Library import**: bring in a new series, folders you already have, or a reading list.
- **Wanted**: every monitored chapter that has no file, across the library, with the reason.
- **Queue** and **History**: what is downloading now, and what happened before.
- **Settings**: naming, metadata, the daily check, reader links and the theme.
- **System**: problems that need attention, the daily check, backup and restore.

On an iPhone Duo the controls move to the right side as icons, and an open phone shows the library beside one series.

## Home Screen App

Open Sakurarr in Safari, then choose Share and `Add to Home Screen`. Chrome and Edge offer `Install` in the address bar or menu. Use HTTPS: without it the app cannot show its own page when the server is out of reach. Sakurarr always needs a connection to the server, and chapters are not stored on the phone.

## Add a Series

Paste a supported series URL such as:

```text
https://tcbonepiecechapters.com/mangas/5/one-piece
```

Or a supported WordPress-style series URL such as:

```text
https://kingofshojo.com/manga/under-the-oak-tree/
```

Or one of the newer provider shapes such as:

```text
https://todaymanga.com/book/take-a-peek/chapter-list
https://templescan.net/comic/a-lifelong-yearning-for-you
https://manhwaz.com/webtoon/raising-villains-the-right-way
https://kuramanga.com/eleceed
https://weebcentral.com/series/01J76XY7EBJ4EG5QDZJYFTF8K8/Ao-No-Exorcist
```

You can also paste a chapter URL; the app will try to resolve it back to the parent series page when that site exposes enough structure to do so.

Open `Add new` and search by title, or paste one of these links. A title found on several sites is shown once, and the sites you do not pick are kept as backup sources.

Options when adding or editing a series:

- `Root folder`: A configured root such as `/manga` or `/manhwa`. The series gets its own folder inside it.
- `Monitor`: `All chapters` downloads everything, `New chapters only` lists older chapters without downloading them, and `None` only lists chapters.
- `Source`: The series page checked first.
- `Backup sources`: Other supported pages, one per line. The main source wins when both list the same chapter; backups fill missing chapters and take over when the main one cannot be read.
- `Preferred translator`: For Atsumaru sources. Chapters this group did not translate use Atsumaru's own choice.
- `Metadata match`: The AniList, MangaUpdates or Atsumaru entry for the series. It does not change where chapters come from.
- `Naming format`: Leave it blank to use the default.
- `Download missing chapters now`: When it is off, missing chapters wait for the next daily check.

## Monitoring

The bookmark beside a series, a group of chapters or one chapter turns monitoring on or off. Hold Shift to change a range of chapters.

- A daily check runs for every monitored series, at 8:00 PM Eastern time unless you change it in Settings. It downloads monitored chapters that have no file yet.
- Unmonitored chapters are never downloaded on their own and do not count as missing.
- Checking an unmonitored series by hand lists its new chapters without downloading them.
- Failed chapters, and chapters you removed from the queue, stay in Wanted until you download them again or stop monitoring them.

`Clear chapter list and rescan`, in Edit, repairs a bad match or source. It keeps your CBZ files unless you tick the box to delete them; deleted chapters are then downloaded again.

## Naming Formats

Set the default CBZ naming format in Settings. A series can have its own format in Edit.

Settings also selects AniList, MangaUpdates, or Atsumaru as the default metadata provider. Individual series may inherit that default or override it without changing their primary or backup source URLs.

The System page can download the whole library as one JSON file and restore it. Restoring replaces the existing library, chapter index, activity history, and saved settings, so it works best for backups or sharing a full curated library state. The library being replaced is saved to `/data/backups` first, and the last 10 copies are kept.

Default:

```text
{ChapterFullTitle}
```

Example:

```text
{SeriesName} - Chapter {ChapterNumberPadded} - {ChapterTitle}
```

Available variables:

- `{SeriesName}`: Library title assigned to the series.
- `{ChapterNumber}`: Chapter number detected from the source, such as `1180`.
- `{ChapterNumberPadded}`: Chapter number padded to four digits, such as `0007` or `1180`.
- `{ChapterTitle}`: Chapter title with the series name and chapter number removed, such as `Omen`.
- `{ChapterName}`: Alias of `{ChapterTitle}`.
- `{ChapterFullTitle}`: Full chapter title from the source page, such as `One Piece Chapter 1180 Omen`.
- `{PageCount}`: Number of downloaded pages in the packaged CBZ.

Unknown variables are ignored. File names are sanitized before writing to the manga library. If a format gives two chapters the same name, the chapter number is added to the second one.

## API

- `GET /api/series`
- `POST /api/series`
- `GET /api/meta`
- `GET /api/settings`
- `POST /api/settings`
- `GET /api/metadata/catalog?provider=anilist|mangaupdates|atsumaru&query=...`
- `GET /api/source-options?url=...`
- `GET /api/library/export`
- `POST /api/library/import`
- `DELETE /api/series/{series_id}`
- `GET /api/series/{series_id}/chapters`
- `POST /api/series/{series_id}/check`
- `POST /api/series/{series_id}/reset`
- `POST /api/series/{series_id}/download-missing`
- `POST /api/series/{series_id}/naming-format`
- `POST /api/series/{series_id}/queue-chapters`
- `POST /api/chapters/{chapter_id}/retry`
- `POST /api/chapters/queue`
- `POST /api/chapters/monitor`
- `GET /api/wanted`
- `GET /api/queue`
- `POST /api/queue/remove`
- `GET /api/events`
- `GET /api/discover?query=...`
- `GET /api/status`
- `GET /api/system`
- `POST /api/system/scan`

## Notes

- CBZ files contain images stored as `001.ext`, `002.ext`, and so on, plus standard `ComicInfo.xml` series, creator, chapter-number and page metadata. Writer and artist credits are separate; chapter numbers retain decimal and special labels. Images are packaged without recompression.

### Canonical names for future downloads

An optional private JSON file at `/data/canonical-identities.json` supplies curated names and creator credits before exports are named and packaged. Set `CANONICAL_IDENTITIES_FILE` to use a different path. The file stays in your data volume and is never included in an image or library export.

The file uses `version: 1`, an `author_aliases` map keyed by trimmed, Unicode-normalized, case-folded names, and a `comic_series` object keyed by canonical series name. Each series may specify `aliases`, `writers`, `artists`, `source_urls`, `metadata_ids` (such as `anilist:123`), `folder`, `library_root`, `language`, and the standard ComicInfo `manga` reading-direction value. A configured root must be one of Sakurarr's library roots. A known default folder uses that category; custom folder locations are preserved.

Only curated aliases or exact source/catalog identities match. Unknown names remain distinct. Conflicting identities stop that export instead of merging editions. Keep color editions, adaptations and alternate creators as separate profiles. Configured invalid files stop exports with an error; an absent file leaves configured names unchanged. Existing catalog IDs, queue entries and files are not rewritten when this option is enabled.
- The app downloads one chapter at a time to keep requests gentle.

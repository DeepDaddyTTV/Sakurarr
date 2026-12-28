---
description: The sites Sakurarr can read, and how backup sources work.
---
A source is the site chapters come from. Sakurarr reads 31 sites. You can also see them in the app, under **Settings**, **View supported sites**.

## Supported sites

| Site | Address |
| --- | --- |
| Aqua Manga | [aquareader.org](https://aquareader.org/) |
| Atsumaru | [atsu.moe](https://atsu.moe/) |
| CoffeeManga | [coffeemanga.ink](https://coffeemanga.ink/) |
| Diva Scans | [divascans.org](https://divascans.com/) |
| Flame Comics | [flamecomics.xyz](https://flamecomics.xyz/) |
| Flame Scans | [flamescans.lol](https://flamescans.lol/) |
| Galaxy Manga | [galaxymanga.io](https://galaxymanga.io/) |
| KDT Scans | [silentquill.net](https://silentquill.net/) |
| Kingofshojo | [kingofshojo.com](https://kingofshojo.com/) |
| KuraManga | [kuramanga.com](https://kuramanga.com/) |
| Lilymanga | [lilymanga.net](https://lilymanga.net/) |
| Mangack | [mangack.com](https://mangack.com/) |
| Mangaclash | [toonclash.com](https://toonclash.com/) |
| Mangahot | [manhuahot.com](https://manhuahot.com/) |
| Mangalink | [linkmanga.com](https://linkmanga.com/) |
| MangaRead | [mangaread.org](https://mangaread.org/) |
| MangaSushi | [mangasushi.org](https://mangasushi.org/) |
| Mangazin | [mangazin.org](https://mangazin.org/) |
| Manhuarm MTL | [manhuarmtl.com](https://manhuarmtl.com/) |
| ManhwaHub | [manhwahub.net](https://manhwahub.net/) |
| Manhwatoon | [manhwatoon.me](https://manhwatoon.me/) |
| ManhwaZ | [manhwaz.com](https://manhwaz.com/) |
| OP Chapters | [opchapters.com](https://opchapters.com/manga/one-piece/) |
| PAWMANGA | [pawmanga.com](https://pawmanga.com/) |
| Rawkuma | [rawkuma.net](https://rawkuma.net/) |
| Reset Scans | [reset-scans.org](https://reset-scans.org/) |
| Rokari Comics | [rokaricomics.com](https://rokaricomics.com/) |
| TCB One Piece Chapters | [tcbonepiecechapters.com](https://tcbonepiecechapters.com/) |
| Temple Scan | [templescan.net](https://templescan.net/) |
| Today Manga | [todaymanga.com](https://todaymanga.com/) |
| WeebCentral | [weebcentral.com](https://weebcentral.com/) |

If a site changes how it works, checks of its series fail until Sakurarr is updated for it. A backup source keeps a series going in the meantime.

## How a search picks sites

**Add new** asks WeebCentral and Mangack first. It asks the other searchable sites only when those two find nothing. A few sites cannot be searched, so paste a link for those.

A title found on several sites is shown once. The sites you do not pick are kept as backup sources.

## Backup sources

A series can have up to 8 backup sources. They do two jobs:

- They fill in chapters the main source does not have.
- They take over when the main source cannot be read.

When both have the same chapter, the main source is used. To add one, open the series, press **Edit**, and paste its link under **Backup sources**, one on each line.

## Links that work

Paste the page of the series, such as:

```
https://weebcentral.com/series/…
https://mangack.com/manga/…
https://manhwaz.com/webtoon/…
```

A link to one chapter also works when the site shows which series it belongs to.

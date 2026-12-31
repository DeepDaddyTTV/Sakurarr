---
description: The sites Sakurarr can read, and how backup sources work.
---
A source is the site chapters come from. Sakurarr reads 36 sites. You can also see them in the app, under **Settings**, **View supported sites**.

## Supported sites

| Site | Address |
| --- | --- |
| Aqua Manga | [aquareader.org](https://aquareader.org/) |
| Atsumaru | [atsu.moe](https://atsu.moe/) |
| CoffeeManga | [coffeemanga.ink](https://coffeemanga.ink/) |
| Diva Scans | [divascans.org](https://divascans.com/) |
| FanFox | [fanfox.net](https://fanfox.net/) |
| Flame Comics | [flamecomics.xyz](https://flamecomics.xyz/) |
| Flame Scans | [flamescans.lol](https://flamescans.lol/) |
| Galaxy Manga | [galaxymanga.io](https://galaxymanga.io/) |
| HentaiHere (NSFW) | [hentaihere.com](https://hentaihere.com/) |
| KDT Scans | [silentquill.net](https://silentquill.net/) |
| Kingofshojo | [kingofshojo.com](https://kingofshojo.com/) |
| KuraManga | [kuramanga.com](https://kuramanga.com/) |
| Lilymanga | [lilymanga.net](https://lilymanga.net/) |
| Mangack | [mangack.com](https://mangack.com/) |
| Mangaclash | [toonclash.com](https://toonclash.com/) |
| MangaHere | [mangahere.cc](https://www.mangahere.cc/) |
| Mangahot | [manhuahot.com](https://manhuahot.com/) |
| Mangalink | [linkmanga.com](https://linkmanga.com/) |
| MangaRead | [mangaread.org](https://mangaread.org/) |
| MangaSushi | [mangasushi.org](https://mangasushi.org/) |
| Mangazin | [mangazin.org](https://mangazin.org/) |
| Manhuarm MTL | [manhuarmtl.com](https://manhuarmtl.com/) |
| ManhwaHub | [manhwahub.net](https://manhwahub.net/) |
| Manhwatoon | [manhwatoon.me](https://manhwatoon.me/) |
| ManhwaZ | [manhwaz.com](https://manhwaz.com/) |
| nhentai (NSFW) | [nhentai.net](https://nhentai.net/) |
| Omega Scans (NSFW) | [omegascans.org](https://omegascans.org/) |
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

### NSFW sites

- Series from HentaiHere, nhentai and Omega Scans start marked as [NSFW](library.html), so they are hidden until you show NSFW series. Open **Edit** to change this for one series.
- An nhentai gallery is added as a series with one chapter.
- Omega Scans sells its newest chapters first. Sakurarr lists them once they are free.
- Works labelled as sexualizing minors are left out of search and cannot be added from these sites.

## How a search picks sites

**Add new** asks WeebCentral and Mangack first. It asks the other searchable sites only when those two find nothing. The NSFW sites are asked last, when no other site has the title. A few sites cannot be searched, so paste a link for those.

A title found on several sites is shown once. When you press **Add**, Sakurarr also looks for it on the other sites, except the NSFW ones.

## Recommended sources

Sakurarr compares the chapter lists of the sites that have a series, and recommends which to use:

- **Main:** the site with the newest chapters, as long as its list has few gaps.
- **Backup:** up to two sites that number the series the same way and have the most of its chapters.
- **Bulk downloads:** the best backup, when the main source refuses big downloads, as Atsumaru does.

A site that numbers the series differently, or that could not be read, is not recommended. You can still choose it. When you paste a link, that site stays the main source and the recommendation is only shown. The first three search results on several sites show their recommendation right away. The others are compared when you press **Add**.

## Backup sources

A series can have up to 8 backup sources. They do two jobs:

- They fill in chapters the main source does not have.
- They take over when the main source cannot be read.

When both have the same chapter, the main source is used, unless you chose a bulk source. To add one, open the series, press **Edit**, and paste its link under **Backup sources**, one on each line.

## Bulk downloads

Some sites refuse big downloads. In **Edit**, choose one of the backup sources under **Bulk downloads from** to use it when more than 5 chapters of the series are waiting.

- The main source still decides the chapter list, and supplies new chapters.
- Only chapters with the same number come from the bulk source. The others, and any it cannot deliver, come from the main source.
- **Edit** compares the two lists and shows how many of the missing chapters match. If only a few do, the sites number the series differently, so choose another one.

## Links that work

Paste the page of the series, such as:

```
https://weebcentral.com/series/…
https://mangack.com/manga/…
https://manhwaz.com/webtoon/…
```

A link to one chapter also works when the site shows which series it belongs to.

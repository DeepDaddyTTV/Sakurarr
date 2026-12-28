---
description: Give new files the right series name, writers and artists.
---
Sites spell the same series and author in different ways. An optional file gives Sakurarr the right names to use in new downloads. If you do not need this, skip it: without the file, nothing changes.

## Make the file

Save it as `canonical-identities.json` in the data folder:

```json
{
  "version": 1,
  "author_aliases": {
    "hana mori": "Mori Hana"
  },
  "comic_series": {
    "Moonlit Harbor": {
      "aliases": ["The Moonlit Harbor"],
      "writers": ["Mori Hana"],
      "artists": ["Mori Hana"],
      "metadata_ids": ["anilist:123"],
      "library_root": "/manga",
      "language": "en"
    }
  }
}
```

It is read for each download, so there is no need to restart.

## What each part does

| Name | What it is |
| --- | --- |
| `author_aliases` | Another spelling, in lowercase, and the name to use for it |
| `aliases` | Other titles of the same series |
| `source_urls` | Links to the series, to match it exactly |
| `metadata_ids` | Catalog entries, such as `anilist:123` |
| `writers`, `artists` | Credits for the file |
| `folder` | Folder name, if it differs from the series name |
| `library_root` | One of your library folders |
| `language` | Language code, such as `en` |
| `manga` | Reading direction, as ComicInfo writes it, such as `YesAndRightToLeft` |

## Good to know

- Only new downloads use it. Files you already have are not renamed.
- A title that matches nothing keeps its own name.
- If a series matches two entries, or the file has a mistake, the download fails with the reason. Nothing is mixed up.
- Keep color editions and adaptations as separate entries.
- The file is not part of a library backup, so keep a copy of it.

## What is in each CBZ

Pages are stored as `001`, `002` and so on, just as the site sent them. A `ComicInfo.xml` file holds the series, chapter, writer, artist and page details that readers such as Kavita and Komga use.

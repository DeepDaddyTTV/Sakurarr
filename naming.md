---
description: Decide what the CBZ files are called.
---
A naming format is a line of text with names in braces. Sakurarr fills in the braces for each chapter.

## Set it

- For every series: **Settings**, **Naming format**.
- For one series: open it, press **Edit**, and fill in **Naming format**. Leave it blank to use the default.

A new format applies to files saved from then on. Files you already have keep their names.

## What you can use

| Name | Becomes | Example |
| --- | --- | --- |
| `{SeriesName}` | The title in your library | Moonlit Harbor |
| `{ChapterNumber}` | The chapter number | 7 |
| `{ChapterNumberPadded}` | The number with four digits | 0007 |
| `{ChapterTitle}` | The chapter title, without the series and number | Night Ferry |
| `{ChapterName}` | The same as `{ChapterTitle}` | Night Ferry |
| `{ChapterFullTitle}` | The whole title from the source | Moonlit Harbor Chapter 7 Night Ferry |
| `{PageCount}` | The number of pages | 24 |

## Examples

| Format | File |
| --- | --- |
| `{ChapterFullTitle}` (the default) | Moonlit Harbor Chapter 7 Night Ferry.cbz |
| `{SeriesName} - Chapter {ChapterNumberPadded}` | Moonlit Harbor - Chapter 0007.cbz |
| `{SeriesName} {ChapterNumberPadded} - {ChapterTitle}` | Moonlit Harbor 0007 - Night Ferry.cbz |

## Good to know

- Names in braces that Sakurarr does not know are left out.
- Characters that are not allowed in file names are removed.
- If two chapters would get the same name, the second one has its chapter number added.
- Readers sort files by name. Use `{ChapterNumberPadded}` to keep chapter 10 after chapter 9.

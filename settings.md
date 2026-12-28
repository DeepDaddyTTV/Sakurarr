---
description: What each option on the Settings page does.
---
**Settings** holds the options that apply to the whole library. Press **Save changes** at the top when you are done.

{% include shot.html name="settings" alt="Settings, with Media management and Sources and metadata." %}

## Media management

- **Naming format:** what new CBZ files are called. See [Naming formats](naming.html).
- **Root folders:** where files go. These are set in Docker. See [Docker settings](docker-settings.html).

## Sources and metadata

- **Default metadata:** AniList, MangaUpdates or Atsumaru. It provides names, covers, and Ongoing or Ended. A series can use a different one in **Edit**.
- **Daily check:** when every monitored series is checked. The time is always Eastern time, whatever `TZ` is set to.
- **View supported sites:** the full list, with links.

## Connect

Enter the address of Kavita or Komga to get a **Read in** button on every series page. `{series}` in the address becomes the title, so a search link works well:

```
https://reader.example.com/search?query={series}
```

The exact address depends on your reader. Search for something there, copy the address, and replace the title with `{series}`.

## Interface

These are saved in your browser and apply right away.

- **Theme:** dark, light, or match your system.
- **Open the library as:** posters or a table.

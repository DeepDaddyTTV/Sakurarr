// Library import: folders already on disk, or a reading list from another site.

import { titleKey } from "./art.js";
import { busy, esc, field, get, icon, notify, on, options, pill, plural, post, state } from "./core.js";
import { namingField } from "./editor.js";
import { seriesLink } from "./shared.js";
import { refresh, render } from "./main.js";

const PROVIDERS = [
  ["anilist", "AniList"],
  ["mal", "MyAnimeList"],
  ["mangaupdates", "MangaUpdates"],
  ["atsumaru", "Atsumaru"],
  ["kenmei", "Kenmei"],
  ["kitsu", "Kitsu"],
  ["comick", "Comick"],
];

let folders = null;
let chosenFolder = "";
let list = null;
let unticked = new Set();
let matched = null;

const lastPart = (path) => String(path).split(/[\\/]/).filter(Boolean).pop() || path;

export const importPage = {
  title: "Library import",
  body() {
    if (matched) return sourcesStep();
    if (list) return titlesStep();
    if (folders) return folderStep();
    return `
      <h1 class="h">Library import</h1><p class="sub">Bring in what you already have.</p>
      <div class="two cards">
        <section class="cd pad">${icon("folder", { size: 24 })}<h2 class="h">Folders on disk</h2>
          <p class="sub">Pick a series folder of CBZ files. Sakurarr reads the chapters without moving or changing them.</p>
          <button class="btn p" type="button" data-click="browse" data-path="">Browse folders</button></section>
        <section class="cd pad">${icon("list", { size: 24 })}<h2 class="h">Reading list</h2>
          <p class="sub">Keeps your status and progress. No passwords are needed.</p>
          <form data-submit="anilist-import">${field("Public AniList username", '<input name="username" maxlength="40" required autocomplete="off" />')}
            <button class="btn p" type="submit">Import list</button></form>
          <hr />
          <form data-submit="file-import">${field("Or an export file from", `<select name="provider">${options(PROVIDERS, "mal")}</select>`)}
            ${field("CSV, JSON or XML file", '<input name="file" type="file" accept=".csv,.json,.xml,text/csv,application/json,text/xml,application/xml" required />')}
            <button class="btn" type="submit">Upload file</button></form></section>
      </div>`;
  },
  leave: reset,
};

function reset() {
  folders = null;
  chosenFolder = "";
  list = null;
  matched = null;
  unticked = new Set();
}

// ---------- folders ----------

function folderStep() {
  if (chosenFolder) {
    return `
      <div class="narrow"><section class="cd pad"><h1 class="h">Import ${esc(lastPart(chosenFolder))}</h1><p class="sub">${esc(chosenFolder)}</p>
        <form data-submit="folder-import">
          ${field("Library title", `<input name="title" required maxlength="120" value="${esc(lastPart(chosenFolder))}" />`)}
          ${field("Source link (optional)", '<input name="source_url" type="url" placeholder="https://" />', "Add one to keep checking for new chapters. Leave it blank to only list these files.")}
          <label class="ckb"><input type="checkbox" name="rename_files" />Rename the files with this naming format</label>
          ${namingField("naming_format", state.settings.default_naming_format || "", "")}
          <div class="row"><button class="btn" type="button" data-click="browse" data-path="${esc(chosenFolder)}">Back</button><button class="btn p" type="submit">Import series</button></div>
        </form></section></div>`;
  }
  const items = folders.current_path ? folders.folders : folders.roots;
  const rows = items
    .map((folder) => `<button type="button" data-click="browse" data-path="${esc(folder.path)}">${icon("folder")}<span>${esc(folder.current_path ? folder.name : folder.is_root ? folder.path : folder.name)}</span><span class="n">${folder.cbz_count ? plural(folder.cbz_count, "file") : ""}</span></button>`)
    .join("");
  const usable = folders.current_path && !folders.is_root && folders.cbz_count;
  return `
    <div class="narrow"><h1 class="h">Folders on disk</h1><p class="sub">${esc(folders.current_path || "Your library folders")}</p>
      <div class="cd folders">${rows || '<p class="sub">No folders inside this one.</p>'}</div>
      <div class="row">
        ${folders.current_path ? `<button class="btn" type="button" data-click="browse" data-path="${esc(folders.parent_path || "")}">Back</button>` : '<button class="btn" type="button" data-click="import-reset">Cancel</button>'}
        ${usable ? `<button class="btn p" type="button" data-click="choose-folder">Import this folder (${plural(folders.cbz_count, "file")})</button>` : ""}
      </div></div>`;
}

on("click", {
  browse: async (button) => {
    const path = button.dataset.path;
    folders = await busy(button, () => get(`/api/library/folders${path ? `?path=${encodeURIComponent(path)}` : ""}`));
    chosenFolder = "";
    render();
  },
  "choose-folder": () => {
    chosenFolder = folders.current_path;
    render();
  },
  "import-reset": () => {
    reset();
    render();
  },
});

// ---------- reading list ----------

const chosenEntries = () => list.entries.filter((entry, index) => !entry.already_tracked && !unticked.has(index));

function titlesStep() {
  const rows = list.entries
    .map((entry, index) => {
      const details = [entry.status, entry.progress != null ? `chapter ${entry.progress}` : ""].filter(Boolean).join(", ");
      return `<label class="ckb"><input type="checkbox" data-change="toggle-entry" data-index="${index}" ${entry.already_tracked ? "disabled" : unticked.has(index) ? "" : "checked"} /><span>${esc(entry.title)}</span><span class="n">${entry.already_tracked ? "In library" : esc(details)}</span></label>`;
    })
    .join("");
  const count = chosenEntries().length;
  return `
    <div class="narrow"><h1 class="h">${esc(list.provider_name)}: ${plural(list.total, "title")}</h1>
      <p class="sub">${list.importable} can be added. Next, Sakurarr looks for a source for each one.</p>
      <div class="cd entries">${rows}</div>
      <div class="row"><button class="btn" type="button" data-click="import-reset">Cancel</button><button class="btn p" type="button" data-click="find-sources" ${count ? "" : "disabled"}>Find sources for ${plural(count, "title")}</button></div></div>`;
}

function sourcesStep() {
  const withSource = matched.filter((entry) => entry.source_url).length;
  const rows = matched
    .map((entry, index) => {
      const known = entry.matches.map((item) => [item.url, `${item.title} (${item.site_name})`]);
      const isOther = entry.other;
      return `
        <section class="cd pad"><div class="head"><h2 class="h">${esc(entry.title)}</h2>${entry.source_url ? pill("Will be monitored", "blue") : pill("No source yet", "mute")}</div>
          ${field("Source", `<select data-change="entry-source" data-index="${index}">${options([["", "None, add it without monitoring"], ...known, ["other", "Another link"]], isOther ? "other" : entry.source_url)}</select>`)}
          ${isOther ? field("Link to the series page", `<input type="url" placeholder="https://" value="${esc(entry.source_url)}" data-change="entry-link" data-index="${index}" />`) : ""}</section>`;
    })
    .join("");
  return `
    <div class="narrow"><h1 class="h">Check the sources</h1><p class="sub">Suggestions come from WeebCentral and Mangack. Only new chapters are downloaded; choose older ones on each series page.</p>
      <div class="stack">${rows}</div>
      <div class="row"><button class="btn" type="button" data-click="back-to-titles">Back</button><button class="btn p" type="button" data-click="import-list">Add ${plural(matched.length, "series", "series")}, ${withSource} with a source</button></div></div>`;
}

function showList(preview) {
  list = preview;
  unticked = new Set();
  render();
}

on("change", {
  "toggle-entry": (element) => {
    const index = Number(element.dataset.index);
    if (element.checked) unticked.delete(index);
    else unticked.add(index);
    render();
  },
  "entry-source": (element) => {
    const entry = matched[Number(element.dataset.index)];
    entry.other = element.value === "other";
    entry.source_url = entry.other ? "" : element.value;
    render();
  },
  "entry-link": (element) => {
    matched[Number(element.dataset.index)].source_url = element.value.trim();
    render();
  },
});

on("click", {
  "find-sources": async (button) => {
    const entries = chosenEntries();
    button.textContent = "Searching…";
    try {
      const { matches } = await busy(button, () => post("/api/library/reading-list/matches", { titles: entries.map((entry) => entry.title) }));
      const byTitle = new Map(matches.map((item) => [titleKey(item.title), item.matches]));
      matched = entries.map((entry) => {
        const found = byTitle.get(titleKey(entry.title)) || [];
        return { ...entry, matches: found, source_url: found[0]?.url || "" };
      });
    } finally {
      document.getElementById("body").lastMarkup = null;
      render();
    }
  },
  "back-to-titles": () => {
    matched = null;
    render();
  },
  "import-list": async (button) => {
    const entries = matched.map(({ title, status, progress, score, external_id, source_url }) => ({ title, status, progress, score, external_id, source_url }));
    const result = await busy(button, () => post("/api/library/reading-list/import", { provider: list.provider, entries }));
    notify(`Added ${plural(result.imported_count, "series", "series")}, ${result.monitored_count} with a source.`, "success");
    reset();
    location.hash = "#/";
    await refresh();
  },
});

on("submit", {
  "folder-import": async (form, event) => {
    const values = form.elements;
    const result = await busy(event.submitter, () =>
      post("/api/library/import-series", {
        folder_path: chosenFolder,
        title: values.title.value.trim(),
        source_url: values.source_url.value.trim(),
        naming_format: values.naming_format.value.trim() || null,
        rename_files: values.rename_files.checked,
      }),
    );
    notify(`Imported ${plural(result.imported_chapters, "chapter")} of ${result.series.title}.`, "success");
    reset();
    location.hash = seriesLink(result.series.id);
    await refresh();
  },
  "anilist-import": async (form, event) => {
    const name = form.elements.username.value.trim();
    if (!name) throw new Error("Enter an AniList username.");
    showList(await busy(event.submitter, () => post(`/api/library/reading-list/anilist/${encodeURIComponent(name)}`)));
  },
  "file-import": async (form, event) => {
    const file = form.elements.file.files[0];
    if (!file) throw new Error("Choose a file first.");
    const contents = await file.text();
    showList(await busy(event.submitter, () => post("/api/library/reading-list/preview", { provider: form.elements.provider.value, filename: file.name, contents })));
  },
});

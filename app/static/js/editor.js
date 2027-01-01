// The Edit dialog, and the form parts it shares with Add new.

import { imageUrl, posterChoices } from "./art.js";
import { busy, confirmAction, esc, field, get, icon, notify, on, openDialog, options, plural, post, send, state, webLink } from "./core.js";
import { siteName } from "./shared.js";
import { refresh } from "./main.js";

export const MONITOR_CHOICES = [
  ["all", "All chapters"],
  ["new", "New chapters only"],
  ["none", "None"],
];

// ---------- folders ----------

const cleanRoot = (root) => String(root || "").replace(/[\\/]+$/, "");

// Same rule the server uses for file names, so "Fate/Zero" stays one folder.
export const folderName = (title) =>
  String(title || "")
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, " ")
    .replace(/\s+/g, " ")
    .replace(/^[ .]+|[ .]+$/g, "")
    .slice(0, 140) || "Untitled";

export function splitFolder(folder) {
  const roots = state.settings.library_roots || [];
  const value = String(folder || "").trim();
  const root = roots.find((item) => value.startsWith(`${cleanRoot(item)}/`));
  if (root) return { root, name: value.slice(cleanRoot(root).length + 1) };
  // Folders saved without a root belong to the first one.
  if (value && !/^[\\/]/.test(value)) return { root: roots[0] || "", name: value };
  return { root: "", name: value };
}

export const joinFolder = (root, name) => (root ? `${cleanRoot(root)}/${name}` : name);

export function rootField(selected, hint) {
  const roots = state.settings.library_roots || [];
  return field(
    "Root folder",
    `<select name="root" data-change="editor-folder">${options(roots.map((root) => [root, root]), selected)}</select>`,
    `<span data-folder-hint>${hint}</span>`,
  );
}

// ---------- metadata match ----------

const providerName = (id) => (state.meta.metadata_providers || []).find((item) => item.id === id)?.name || "Catalog";

let match = null;
let searchNumber = 0;

export function matchField(metadata, providerOverride = "") {
  match = metadata?.metadata_id ? { ...metadata } : null;
  const providers = [["", `Default (${providerName(state.settings.default_metadata_provider)})`], ...(state.meta.metadata_providers || []).map((item) => [item.id, item.name])];
  return `
    <div class="f">
      <span id="matchLabel">Metadata match</span>
      <div class="match" data-match role="group" aria-labelledby="matchLabel">${currentMatch()}</div>
      <div class="row tight">
        <select name="metadata_provider_override" aria-label="Metadata provider">${options(providers, providerOverride)}</select>
        <button class="btn" type="button" data-click="match-search">Search again</button>
      </div>
    </div>`;
}

function currentMatch() {
  if (!match) return '<p class="sub">No match yet. Search to pick the right entry.</p>';
  const name = `${providerName(match.metadata_provider)}: ${match.metadata_title || match.metadata_id}`;
  return webLink(match.metadata_url) ? `<a href="${esc(match.metadata_url)}" target="_blank" rel="noreferrer">${esc(name)}</a>` : `<span>${esc(name)}</span>`;
}

on("click", {
  "match-search": async (button) => {
    const form = button.closest("form");
    const area = form.querySelector("[data-match]");
    const provider = form.elements.metadata_provider_override.value || state.settings.default_metadata_provider;
    const number = ++searchNumber;
    area.innerHTML = '<p class="sub">Searching…</p>';
    let matches = [];
    let message = "Nothing found under this title.";
    await busy(button, async () => {
      try {
        const query = new URLSearchParams({ provider, query: form.elements.title.value });
        matches = (await get(`/api/metadata/catalog?${query}`)).matches;
      } catch (error) {
        message = error.message;
      }
    });
    if (number !== searchNumber || !area.isConnected) return;
    if (!matches.length) {
      area.innerHTML = `${currentMatch()}<p class="sub">${esc(message)}</p>`;
      return;
    }
    area.innerHTML = `<div class="choices">${matches
      .map((item, index) => `<button type="button" data-index="${index}"><strong>${esc(item.title)}</strong><span>${esc([item.format, item.status, item.country_of_origin].filter(Boolean).join(" · "))}</span></button>`)
      .join("")}</div>`;
    area.querySelectorAll("button").forEach((choice) =>
      choice.addEventListener("click", () => {
        const item = matches[Number(choice.dataset.index)];
        match = {
          metadata_provider: item.provider,
          metadata_id: item.id,
          metadata_title: item.title,
          metadata_url: item.url,
          metadata_chapter_count: item.chapter_count,
        };
        area.innerHTML = currentMatch();
      }),
    );
  },
});

export const chosenMatch = () => ({
  metadata_provider: match?.metadata_provider || null,
  metadata_id: match?.metadata_id || null,
  metadata_title: match?.metadata_title || null,
  metadata_url: match?.metadata_url || null,
  metadata_chapter_count: match?.metadata_chapter_count || null,
});

// ---------- translators ----------

const isAtsumaru = (url) => /^https?:\/\/(?:[^/]+\.)?atsu\.moe\//i.test(String(url || ""));

// Fills the translator menu for Atsumaru sources and hides it for every other site.
export async function showTranslators(form, selected = "auto") {
  const area = form.querySelector("[data-translator]");
  const url = form.elements.source_url.value.trim();
  if (!isAtsumaru(url)) {
    area.innerHTML = "";
    return;
  }
  const draw = (names, hint) => {
    const chosen = form.elements.preferred_translator?.value || selected;
    const all = [...new Set([...names, ...(chosen === "auto" ? [] : [chosen])])];
    area.innerHTML = field(
      "Preferred translator",
      `<select name="preferred_translator">${options([["auto", "Automatic"], ...all.map((name) => [name, name])], chosen)}</select>`,
      hint,
    );
  };
  draw([], "Loading translator groups…");
  try {
    const { translators } = await get(`/api/source-options?url=${encodeURIComponent(url)}`);
    if (form.elements.source_url.value.trim() === url) draw(translators.map((item) => item.name), "Chapters this group did not translate use Atsumaru’s own choice.");
  } catch (error) {
    if (form.elements.source_url.value.trim() === url) draw([], esc(error.message));
  }
}

// ---------- bulk source ----------

const bulkOptions = (source, backups, selected) =>
  options([["", `Same as source${siteName(source) ? ` (${siteName(source)})` : ""}`], ...backups.map((url) => [url, siteName(url) || url])], selected);

const linesOf = (text) => text.split(/[\n,;]+/).map((url) => url.trim()).filter(Boolean);

let bulkCheck = 0;

// Says how many of the missing chapters the bulk source has under the same number.
async function compareBulkSource(form) {
  const area = form.querySelector("[data-bulk]");
  const url = form.elements.bulk_source_url.value;
  const number = ++bulkCheck;
  const say = (iconName, className, text) => {
    if (number === bulkCheck) area.innerHTML = `<small class="bulk-note ${className}" role="status">${iconName ? icon(iconName, { size: 16 }) : ""}<span>${esc(text)}</span></small>`;
  };
  if (!url) return void (area.innerHTML = "");
  const name = siteName(url);
  say("", "", `Reading the chapter list of ${name}…`);
  try {
    const { missing, compared, found } = await get(`/api/series/${editing.id}/bulk-check?url=${encodeURIComponent(url)}`);
    const kind = missing ? "missing" : "listed";
    const rest = compared - found;
    const others = rest && missing ? ` The other ${rest === 1 ? "one comes" : `${rest} come`} from ${siteName(form.elements.source_url.value) || "the source above"}.` : "";
    if (!compared) say("", "", "There are no chapters to compare yet.");
    else if (found < compared / 2) say("warn", "warn", `${found ? `Only ${found}` : "None"} of the ${plural(compared, `${kind} chapter`)} match. ${name} may number this series differently.${found ? others : ""}`);
    else say("check", "good", `${name} has ${found} of the ${plural(compared, `${kind} chapter`)}.${others}`);
  } catch (error) {
    say("warn", "warn", `${name}: ${error.message}`);
  }
}

function updateBulkOptions(form) {
  const menu = form.elements.bulk_source_url;
  const before = menu.value;
  menu.innerHTML = bulkOptions(form.elements.source_url.value.trim(), linesOf(form.elements.backup_source_urls.value), before);
  if (menu.value !== before) void compareBulkSource(form);
}

on("change", {
  "editor-bulk": (element) => compareBulkSource(element.form),
  "editor-backups": (element) => updateBulkOptions(element.form),
});

// ---------- naming ----------

export function namingField(name, value, placeholder, hint = "") {
  const tokens = (state.settings.variables || [])
    .map((item) => `<button type="button" data-click="insert-variable" data-target="${name}" title="${esc(item.description)}">{${esc(item.name)}}</button>`)
    .join("");
  return `<div class="f"><label for="naming-${name}">Naming format</label><input id="naming-${name}" name="${name}" maxlength="180" value="${esc(value)}" placeholder="${esc(placeholder)}" data-input="naming-preview" />${hint}<div class="tokens">${tokens}</div></div>`;
}

export function namingPreview(format) {
  const sample = {
    SeriesName: "Overgeared",
    ChapterNumber: "353",
    ChapterNumberPadded: "0353",
    ChapterTitle: "The Duke",
    ChapterName: "The Duke",
    ChapterFullTitle: "Overgeared Chapter 353 The Duke",
    PageCount: "24",
  };
  const name = String(format || "{ChapterFullTitle}").replace(/\{([A-Za-z0-9_.]+)\}/g, (_, key) => sample[key] ?? "");
  return `${name.replace(/\s+/g, " ").replace(/^[\s\-_.]+|[\s\-_.]+$/g, "")}.cbz`;
}

on("click", {
  "insert-variable": (button) => {
    const input = button.closest("form").elements[button.dataset.target];
    input.setRangeText(button.textContent, input.selectionStart, input.selectionEnd, "end");
    input.focus();
    input.dispatchEvent(new Event("input", { bubbles: true }));
  },
});

on("input", {
  "naming-preview": (input) => {
    const preview = input.closest(".f").querySelector("[data-preview]");
    if (preview) preview.textContent = namingPreview(input.value);
  },
});

on("change", {
  "editor-folder": (element) => updateFolderHint(element.form),
  "editor-source": (element) => {
    if (element.form.elements.backup_source_urls) updateBulkOptions(element.form);
    return showTranslators(element.form);
  },
});

on("input", { "editor-title": (element) => updateFolderHint(element.form) });

function updateFolderHint(form) {
  const hint = form.querySelector("[data-folder-hint]");
  if (hint) hint.textContent = `Saves to ${formFolder(form)}`;
}

// A folder named after the series follows a new title; a custom one stays.
export function formFolder(form) {
  const name = form.dataset.folderName || folderName(form.elements.title.value);
  return joinFolder(form.elements.root.value, name);
}

// ---------- edit ----------

const SEARCH_NAMES = { never: "never", backlogs: "big backlogs", failed: "failed chapters" };
let editing = null;
let poster = null;

export function openEditor(series) {
  editing = series;
  poster = series.poster_image_url || null;
  const { root, name } = splitFolder(series.folder);
  const monitor = !series.enabled ? "none" : series.backfill_existing ? "all" : "new";
  const dialog = openDialog({
    title: `Edit ${series.title}`,
    name: "edit-series",
    body: `
      <div class="two">
        ${field("Monitor", `<select name="monitor" data-was="${monitor}" ${series.local_only ? "disabled" : ""}>${options(MONITOR_CHOICES, monitor)}</select>`, series.local_only ? "Add a source first." : "Changing this updates the chapters already listed.")}
        ${root || !name ? rootField(root, `Saves to ${esc(series.folder)}`) : field("Folder", `<input value="${esc(name)}" readonly />`)}
        ${field("Source", `<input name="source_url" type="url" value="${esc(series.source_url)}" placeholder="https://" data-change="editor-source" />`, "Decides the chapter list, and is used for new chapters.")}
        ${field("Backup sources", `<textarea name="backup_source_urls" rows="2" data-change="editor-backups" placeholder="One link per line">${esc(series.backup_source_urls.join("\n"))}</textarea>`, "Fill in missing chapters, or take over if the main source fails.")}
        <div>${field("Bulk downloads from", `<select name="bulk_source_url" data-change="editor-bulk">${bulkOptions(series.source_url, series.backup_source_urls, series.bulk_source_url || "")}</select>`, "One of the backup sources, used when more than 5 chapters are waiting. New chapters still come from the source above.")}<div data-bulk></div></div>
        ${field("Torrents and Usenet", `<select name="release_search" ${series.local_only ? "disabled" : ""}>${options([["auto", `As in Settings (${SEARCH_NAMES[state.settings.release_search]})`], ["never", "Never search by itself"]], series.release_search)}</select>`, "Search releases on the series page always works.")}
        ${field("Library title", `<input name="title" required maxlength="120" value="${esc(series.title)}" data-input="editor-title" />`)}
        <div data-translator></div>
        ${matchField(series, series.metadata_provider_override || "")}
        ${field("NSFW", `<select name="nsfw_choice">${options([["auto", `Automatic (${series.nsfw_detected ? "NSFW" : "not NSFW"})`], ["yes", "Always NSFW"], ["no", "Never NSFW"]], series.nsfw_choice)}</select>`, "Automatic follows the metadata match and the sites it comes from.")}
        ${namingField("naming_format", series.naming_format || "", `Default: ${state.settings.default_naming_format || ""}`)}
      </div>
      <div class="f"><span>Poster</span><button class="btn" type="button" data-click="poster-open">Choose a different poster</button><div data-posters></div></div>
      ${series.local_only ? "" : `<div class="f"><span>Old files</span><label class="ckb"><input type="checkbox" name="delete_old" />Delete files that are not on the source’s chapter list</label><small>You see which files before anything is deleted.</small></div>`}`,
    footer: `<button class="btn" type="button" data-click="reset-series" ${series.local_only ? "disabled" : ""}>Clear chapter list and rescan</button><span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Cancel</button><button class="btn p" type="submit">Save</button>`,
  });
  const form = dialog.querySelector("form");
  if (name !== folderName(series.title)) form.dataset.folderName = name;
  void showTranslators(form, series.preferred_translator || "auto");
  void compareBulkSource(form);
}

on("submit", {
  "edit-series": async (form, event) => {
    const series = editing;
    const values = form.elements;
    const source = values.source_url.value.trim();
    const payload = {
      ...chosenMatch(),
      title: values.title.value.trim(),
      source_url: source,
      backup_source_urls: linesOf(values.backup_source_urls.value),
      bulk_source_url: values.bulk_source_url.value,
      folder: values.root && formFolder(form) !== joinFolder(splitFolder(series.folder).root, splitFolder(series.folder).name) ? formFolder(form) : series.folder,
      metadata_provider_override: values.metadata_provider_override.value || null,
      naming_format: values.naming_format.value.trim() || null,
      preferred_translator: values.preferred_translator?.value || "auto",
      poster_image_url: poster,
      nsfw_choice: values.nsfw_choice.value,
      release_search: values.release_search.value,
      enabled: series.enabled,
      backfill_existing: series.backfill_existing,
      local_only: series.local_only && !source,
    };
    if (values.monitor.value !== values.monitor.dataset.was) payload.monitor = values.monitor.value;
    await busy(event.submitter, () => send("PUT", `/api/series/${series.id}`, payload));
    form.closest("dialog").close();
    const sourcesChanged = source && (source !== series.source_url || payload.backup_source_urls.join() !== series.backup_source_urls.join() || payload.preferred_translator !== (series.preferred_translator || "auto"));
    notify(sourcesChanged ? "Saved. Reading the chapter list again." : "Saved.", "success");
    const deleteOld = Boolean(values.delete_old?.checked) && source;
    await refresh();
    if (deleteOld) await offerOldFiles(series);
  },
});

async function offerOldFiles(series) {
  notify(`Looking for old files of ${series.title}.`);
  const { files, size_label: size } = await get(`/api/series/${series.id}/old-files`);
  if (!files.length) return notify("There are no old files to delete.", "success");
  const answer = await confirmAction({
    title: `Delete ${plural(files.length, "old file")}?`,
    body: `The source of ${series.title} does not list these chapters. Deleting them frees ${size} and cannot be undone.`,
    list: files,
    action: `Delete ${plural(files.length, "file")}`,
    danger: true,
  });
  if (!answer) return notify("No files were deleted.");
  const { deleted } = await post(`/api/series/${series.id}/old-files/delete`, { files });
  notify(`Deleted ${plural(deleted, "old file")}.`, "success");
  await refresh();
}

on("click", {
  "poster-open": async (button) => {
    const area = button.closest(".f").querySelector("[data-posters]");
    const series = editing;
    area.innerHTML = '<p class="sub">Looking for posters…</p>';
    const choices = await busy(button, () => posterChoices(series)).catch(() => []);
    if (!area.isConnected) return;
    if (!choices.length) {
      area.innerHTML = '<p class="sub">No other posters were found.</p>';
      return;
    }
    const draw = () => {
      area.innerHTML = `<div class="posters"><button type="button" class="${poster ? "" : "on"}" data-url=""><span>Automatic</span></button>${choices
        .map((url, index) => `<button type="button" class="${url === poster ? "on" : ""}" data-url="${esc(url)}" aria-label="Poster ${index + 1}"><img src="${esc(imageUrl(url))}" alt="" /></button>`)
        .join("")}</div>`;
      area.querySelectorAll("button").forEach((choice) =>
        choice.addEventListener("click", () => {
          poster = choice.dataset.url || null;
          draw();
        }),
      );
    };
    draw();
  },
  "reset-series": async (button) => {
    const series = editing;
    const answer = await confirmAction({
      title: "Clear chapter list and rescan?",
      body: `Sakurarr forgets the chapters and history of ${series.title}, then reads ${siteName(series.source_url)} again. Your files stay on disk unless you tick the box.`,
      action: "Clear and rescan",
      danger: true,
      checkbox: "Also delete this series’ CBZ files and download them again",
    });
    if (!answer) return;
    await busy(button, () => post(`/api/series/${series.id}/reset`, { delete_files: answer.checked, rescan: true }));
    button.closest("dialog").close();
    notify(`Reading the chapters of ${series.title} again.`);
    await refresh();
  },
});

// Library import: series folders found on disk, one folder picked by hand, or a reading list.

import { imageUrl, titleKey } from "./art.js";
import { busy, dateTime, empty, esc, field, get, icon, notify, on, openDialog, options, pill, plural, post, state, toolButton, update } from "./core.js";
import { MONITOR_CHOICES, namingField } from "./editor.js";
import { progressBar, publicationLabel, seriesLink } from "./shared.js";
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
let readingList = false;
let list = null;
let unticked = new Set();
let matched = null;

// Folders found on disk. Choices are kept by path, because the list changes while it is open.
let found = null;
let showHidden = false;
let download = false;
const left = new Set();
const monitoring = new Map();

const lastPart = (path) => String(path).split(/[\\/]/).filter(Boolean).pop() || path;
const isFoundView = () => !(matched || list || folders || readingList);
const isImporting = () => Boolean(found?.import);

export const importPage = {
  title: "Library import",
  get refreshSeconds() {
    return found?.import?.running || found?.checking ? 2 : 5;
  },
  async load() {
    if (isFoundView()) found = await get("/api/library/found");
  },
  toolbar() {
    if (!isFoundView()) return "";
    const checking = found?.checking;
    return `
      <button type="button" data-click="found-check" ${checking ? "disabled" : ""}>${icon("refresh")}<span>${checking ? "Checking…" : 'Check <span class="wide">folders </span>now'}</span></button>
      <i></i>
      <button type="button" data-click="browse" data-path="">${icon("folder")}<span>Browse<span class="wide"> folders</span></span></button>
      ${toolButton("open-reading-list", "list", "Reading list")}
      <span class="sp"></span>
      <label>${icon("filter")}<select aria-label="Show" data-change="found-filter">${options([["", "Not in library"], ["hidden", "Hidden folders"]], showHidden ? "hidden" : "")}</select></label>`;
  },
  footer() {
    if (!isFoundView() || isImporting() || showHidden) return "";
    const chosen = chosenFolders();
    if (!chosen.length) return "";
    const files = chosen.reduce((sum, item) => sum + item.file_count, 0);
    const missing = chosen.reduce((sum, item) => sum + (monitorOf(item) === "all" ? item.match.total - item.match.have : 0), 0);
    return `<strong>${chosen.length} selected<span class="wide">, ${plural(files, "file")}</span></strong><span class="sp"></span>
      ${missing ? `<label class="ckb"><input type="checkbox" data-change="found-download" ${download ? "checked" : ""} />Also download the ${plural(missing, "missing chapter")}</label>` : ""}
      <button class="btn p" type="button" data-click="found-import">Import ${plural(chosen.length, "series", "series")}</button>`;
  },
  body() {
    if (matched) return sourcesStep();
    if (list) return titlesStep();
    if (folders) return folderStep();
    if (readingList) return readingListStep();
    if (!found) return '<p class="sub">Loading…</p>';
    return isImporting() ? progressStep() : foundStep();
  },
  leave: reset,
};

function reset() {
  folders = null;
  chosenFolder = "";
  readingList = false;
  list = null;
  matched = null;
  unticked = new Set();
}

// ---------- folders found on disk ----------

const listed = () => (found?.folders || []).filter((item) => item.hidden === showHidden);
const isReady = (item) => Boolean(item.match) && item.state !== "searching";
const chosenFolders = () => listed().filter((item) => isReady(item) && !left.has(item.path));
const monitorOf = (item) => monitoring.get(item.path) || "all";
const matchDetails = (match) => [match.type, publicationLabel({ publication_status: match.status }), match.site_name].filter(Boolean).join(" · ");
const inWords = (items) => (items.length > 1 ? `${items.slice(0, -1).join(", ")} and ${items.at(-1)}` : items[0] || "");

function thumb(address) {
  const cover = imageUrl(address);
  return cover ? `<img class="thumb" src="${esc(cover)}" alt="" loading="lazy" />` : `<span class="thumb">${icon("book", { size: 16 })}</span>`;
}

function foundStep() {
  const items = listed();
  const checked = found.last_check_at ? dateTime(found.last_check_at).replace(/^\w+day|^Tomorrow/, (day) => day.toLowerCase()).replace(", ", " at ") : "";
  const where = `Found in ${esc(inWords(found.roots))}${checked ? `, last checked ${esc(checked)}` : ""}. Importing never moves, renames or changes your files.`;
  if (!items.length) {
    if (showHidden) return empty("No hidden folders", "Folders you hide from Library import are listed here.");
    if (found.checking || !found.last_check_at) return empty("Looking through your folders", `Sakurarr reads the names in ${inWords(found.roots)}. New series folders show up here.`);
    return empty("Every folder is in your library", `Sakurarr looked in ${inWords(found.roots)}${checked ? `, last ${checked}` : ""}. Folders you add show up here.`);
  }
  const count = `${items.length.toLocaleString("en-US")} ${items.length === 1 ? "folder is" : "folders are"}`;
  const all = items.filter(isReady);
  const everyOne = all.length > 0 && all.every((item) => !left.has(item.path));
  return `
    <h1 class="h">${count} ${showHidden ? "hidden" : "not in your library"}</h1><p class="sub">${where}</p>
    <div class="tw"><table class="t found"><thead><tr><th class="tick">${showHidden ? "" : `<input type="checkbox" data-change="found-all" aria-label="Select every folder with a match" ${everyOne ? "checked" : ""} ${all.length ? "" : "disabled"} />`}</th><th scope="col">Folder</th><th scope="col" class="count">Files</th><th scope="col" class="match">Series</th><th scope="col" class="have">Chapters you have</th><th scope="col" class="monitor">${showHidden ? "" : "Monitor"}</th></tr></thead>
    <tbody>${items.map(foundRow).join("")}</tbody></table></div>`;
}

function foundRow(item) {
  const name = lastPart(item.path);
  const ready = isReady(item);
  const path = `data-path="${esc(item.path)}"`;
  const action = item.hidden
    ? `<button class="btn" type="button" data-click="found-show" ${path}>Show again</button>`
    : `<select aria-label="Monitor ${esc(name)}" data-change="found-monitor" ${path} ${ready ? "" : "disabled"}>${options(MONITOR_CHOICES, monitorOf(item))}</select>`;
  return `<tr data-key="${esc(item.path)}">
    <td class="tick">${item.hidden ? "" : `<input type="checkbox" data-change="found-tick" ${path} aria-label="Import ${esc(name)}" ${ready ? (left.has(item.path) ? "" : "checked") : "disabled"} />`}</td>
    <th scope="row"><strong>${esc(name)}</strong><span class="path">${esc(item.path)}</span></th>
    <td class="n count">${plural(item.file_count, "file")}</td>
    <td class="match">${item.hidden ? "" : matchCell(item, name, path)}</td>
    <td class="have">${ready ? haveBar(item.match) : '<span class="n none">–</span>'}</td>
    <td class="monitor">${action}</td></tr>`;
}

function matchCell(item, name, path) {
  if (item.state === "searching") return '<span class="sub">Looking for a match…</span>';
  if (isReady(item)) {
    return `<div class="matchcell">${thumb(item.match.cover_image_url)}<div><strong>${esc(item.match.title)}</strong><span class="path">${esc(matchDetails(item.match))}</span></div><button class="ib" type="button" data-click="match-open" ${path} title="Change match" aria-label="Change match for ${esc(name)}">${icon("edit", { size: 17 })}</button></div>`;
  }
  const count = item.candidates.length;
  const exact = item.candidates.filter((candidate) => candidate.exact);
  const label =
    exact.length === 1 && exact[0].library_id
      ? pill(`${exact[0].title} is already in your library`)
      : count
        ? pill(`${count} possible ${count === 1 ? "match" : "matches"}`, "amber")
        : pill("No match found");
  return `<div class="matchcell"><div>${label}</div><button class="btn" type="button" data-click="match-open" ${path}>${count ? "Choose" : "Search"}</button></div>`;
}

function haveBar({ have, total, status }) {
  const color = have < total ? "red" : status === "ended" ? "green" : "blue";
  return `<div class="meter">${progressBar(have, total, color)}<span class="n">${have} / ${total}</span></div>`;
}

// ---------- import progress ----------

function progressStep() {
  const { items, running, stopping } = found.import;
  const done = items.filter((item) => item.state === "imported").length;
  const heading = running ? `Importing ${plural(items.length, "series", "series")}` : `${done} of ${items.length} series imported`;
  return `
    <div class="narrow"><h1 class="h">${heading}</h1>
      <p class="sub">${running ? "You can leave this page. Nothing is downloaded for a series until its files are read." : "Your files were not moved, renamed or changed."}</p>
      <div class="cd"><table class="t found importing"><tbody>${items.map(progressRow).join("")}</tbody></table></div>
      <div class="row">${
        running
          ? `<button class="btn" type="button" data-click="import-stop" ${stopping ? "disabled" : ""}>${stopping ? "Stopping after this series" : "Stop after this series"}</button>`
          : '<button class="btn p" type="button" data-click="import-close">Show the other folders</button>'
      }<a class="btn" href="#/">Open library</a></div></div>`;
}

function progressRow(item) {
  const words = {
    waiting: [pill("Waiting"), plural(item.files, "file")],
    reading: [pill("Reading files", "purple"), readingDetail(item)],
    imported: [pill("Imported", "green"), importedDetail(item)],
    failed: [pill("Not imported", "red"), item.detail],
    stopped: [pill("Stopped"), "Not imported. The folder is still in the list."],
  };
  const [state, detail] = words[item.state];
  const finished = item.state === "imported";
  const title = finished ? `<a href="${seriesLink(item.series_id)}">${esc(item.title)}</a>` : esc(item.title);
  const color = item.state === "reading" ? "purple" : item.missing ? "red" : "green";
  return `<tr data-key="${esc(item.path)}"><th scope="row"><strong>${title}</strong></th><td class="state">${state}</td><td class="detail">${["failed", "stopped"].includes(item.state) ? "" : progressBar(finished ? item.linked : item.read, finished ? item.linked + item.missing : item.files, color)}<span class="path">${esc(detail)}</span></td></tr>`;
}

function readingDetail(item) {
  if (!item.read) return "Asking the source for its chapters";
  const time = item.seconds_left === null ? "" : item.seconds_left < 60 ? ", less than a minute left" : `, about ${plural(Math.round(item.seconds_left / 60), "minute")} left`;
  return `${item.read.toLocaleString("en-US")} of ${plural(item.files, "file")} read${time}`;
}

function importedDetail(item) {
  const missing = item.missing ? `${plural(item.missing, "chapter")} not in the folder.` : "Nothing is missing.";
  const unclear = item.left ? ` ${plural(item.left, "file")} without a clear chapter: open the series to match ${item.left === 1 ? "it" : "them"}.` : "";
  return `${plural(item.linked, "file")} linked. ${missing}${unclear}`;
}

// ---------- choosing a match ----------

let matching = null;

function openMatch(item) {
  matching = { path: item.path, name: lastPart(item.path), files: item.file_count, candidates: item.candidates, searching: false, failure: "" };
  const chapters = item.chapters ? `, ${item.chapters}` : "";
  const dialog = openDialog({
    title: `Which series is “${matching.name}”?`,
    name: "match-search",
    body: `<p class="sub">${esc(item.path)} holds ${plural(item.file_count, "file")}${esc(chapters)}.</p>
      <div class="big-search">${icon("search")}<input type="search" name="query" value="${esc(item.title)}" minlength="2" maxlength="500" autocomplete="off" aria-label="Search by title or paste a link" /><button class="btn" type="submit">Search</button></div>
      <p class="sub">Search by title, or paste a link to the series page.</p><div data-candidates></div>`,
    footer: `<button class="btn" type="button" data-click="match-hide">Hide this folder</button><span class="sp"></span><button class="btn" type="button" data-click="match-local">Import files only, without a source</button><button class="btn" type="button" data-click="close-dialog">Cancel</button>`,
    onClose: () => {
      matching = null;
    },
  });
  matching.dialog = dialog;
  drawCandidates();
  void countCandidates(matching);
}

function drawCandidates() {
  if (!matching) return;
  const { candidates, searching, failure } = matching;
  const counted = candidates.filter((item) => item.total);
  const best = counted.length === candidates.length ? counted.filter((item) => !item.library_id).sort((one, two) => two.have - one.have)[0] : null;
  const rows = candidates.map((item, index) => candidateRow(item, index, item === best && item.have > 0)).join("");
  const nothing = failure || (searching ? "Asking the sites. This can take up to half a minute." : "Nothing found. Try another spelling, or paste a link to the series page.");
  update(matching.dialog.querySelector("[data-candidates]"), searching || !rows ? `<p class="sub" role="status">${esc(nothing)}</p>` : rows);
}

function candidateRow(item, index, isBest) {
  const backups = item.sources.length - 1;
  const details = `${matchDetails(item)}${backups ? `, ${plural(backups, "backup source")}` : ""}`;
  const action = item.library_id
    ? `<a class="btn" href="${seriesLink(item.library_id)}">${icon("check", { size: 16 })}In library</a>`
    : `<button class="btn${isBest ? " p" : ""}" type="button" data-click="match-use" data-index="${index}">Use this</button>`;
  return `<div class="cand${isBest ? " on" : ""}">${thumb(item.cover_image_url)}<div><strong>${esc(item.title)}</strong><span class="sub">${esc(details)}</span><span class="sub">${esc(fitWords(item))}</span></div>${isBest ? pill("Best match", "green") : ""}${action}</div>`;
}

function fitWords(item) {
  if (item.library_id) return "To use this folder for it, change the folder in Edit on its page.";
  if (item.error) return item.error;
  if (item.total === null) return "Counting its chapters…";
  const files = matching.files;
  const fit = item.have >= files ? `All ${files} of your files fit.` : item.have ? `${item.have} of your ${plural(files, "file")} fit.` : "None of your files fit.";
  return `${plural(item.total, "chapter")} listed. ${files === 1 && item.have ? "Your file fits." : fit}`;
}

// One after another, so the sites are not asked for everything at once.
async function countCandidates(session) {
  const { candidates } = session;
  for (let index = 0; index < candidates.length; index += 1) {
    if (candidates[index].total !== null || candidates[index].library_id) continue;
    let counted;
    try {
      ({ candidate: counted } = await post("/api/library/found/count", { path: session.path, index }));
    } catch (error) {
      counted = { ...candidates[index], error: error.message };
    }
    if (matching !== session || session.candidates !== candidates) return;
    candidates[index] = counted;
    drawCandidates();
  }
}

const findFound = (path) => found.folders.find((item) => item.path === path);

async function startImport(chosen, withDownloads) {
  await post("/api/library/found/import", { folders: chosen, download: withDownloads });
  await refresh();
}

async function hideFolder(path, hidden) {
  await post("/api/library/found/hide", { path, hidden });
  await refresh();
}

on("click", {
  "found-check": async (button) => {
    await busy(button, () => post("/api/library/found/check"));
    await refresh();
  },
  "found-import": async (button) => {
    const chosen = chosenFolders().map((item) => ({ path: item.path, monitor: monitorOf(item) }));
    await busy(button, () => startImport(chosen, download));
    download = false;
  },
  "found-show": (button) => hideFolder(button.dataset.path, false),
  "import-stop": async () => {
    await post("/api/library/found/import/stop");
    await refresh();
  },
  "import-close": async () => {
    await post("/api/library/found/import/close");
    await refresh();
  },
  "match-open": (button) => openMatch(findFound(button.dataset.path)),
  "match-use": async (button) => {
    const { path, dialog } = matching;
    await busy(button, () => post("/api/library/found/choose", { path, index: Number(button.dataset.index) }));
    left.delete(path);
    dialog.close();
    await refresh();
  },
  "match-hide": async () => {
    const { path, dialog, name } = matching;
    dialog.close();
    await hideFolder(path, true);
    notify(`${name} is hidden. Choose Hidden folders to see it again.`);
  },
  "match-local": async (button) => {
    const { path, dialog } = matching;
    await busy(button, () => startImport([{ path, monitor: "local" }], false));
    dialog.close();
  },
  "open-reading-list": () => {
    readingList = true;
    render();
  },
});

on("change", {
  "found-filter": (element) => {
    showHidden = element.value === "hidden";
    render();
  },
  "found-tick": (element) => {
    if (element.checked) left.delete(element.dataset.path);
    else left.add(element.dataset.path);
    render();
  },
  "found-all": (element) => {
    for (const item of listed().filter(isReady)) {
      if (element.checked) left.delete(item.path);
      else left.add(item.path);
    }
    render();
  },
  "found-monitor": (element) => {
    monitoring.set(element.dataset.path, element.value);
    render();
  },
  "found-download": (element) => {
    download = element.checked;
  },
});

on("submit", {
  "match-search": async (form, event) => {
    const query = form.elements.query.value.trim();
    if (query.length < 2) throw new Error("Enter at least two letters, or a link.");
    const session = matching;
    session.candidates = [];
    session.searching = true;
    session.failure = "";
    drawCandidates();
    try {
      const { candidates } = await busy(event.submitter, () => post("/api/library/found/search", { path: session.path, query }));
      session.candidates = candidates;
    } catch (error) {
      session.failure = error.message;
    } finally {
      session.searching = false;
    }
    if (matching !== session) return;
    drawCandidates();
    await countCandidates(session);
  },
});

// ---------- one folder, picked by hand ----------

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
  "import-reset": async () => {
    reset();
    render();
    await refresh();
  },
});

// ---------- reading list ----------

function readingListStep() {
  return `
    <div class="narrow"><h1 class="h">Reading list</h1><p class="sub">Keeps your status and progress. No passwords are needed.</p>
      <section class="cd pad">
        <form data-submit="anilist-import">${field("Public AniList username", '<input name="username" maxlength="40" required autocomplete="off" />')}
          <button class="btn p" type="submit">Import list</button></form>
        <hr />
        <form data-submit="file-import">${field("Or an export file from", `<select name="provider">${options(PROVIDERS, "mal")}</select>`)}
          ${field("CSV, JSON or XML file", '<input name="file" type="file" accept=".csv,.json,.xml,text/csv,application/json,text/xml,application/xml" required />')}
          <button class="btn" type="submit">Upload file</button></form></section>
      <div class="row"><button class="btn" type="button" data-click="import-reset">Cancel</button></div></div>`;
}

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

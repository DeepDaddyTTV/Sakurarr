// One series: its cover, its settings and its chapters in groups of 50.

import { coverFor } from "./art.js";
import { busy, empty, esc, fileSize, get, icon, linkButton, notify, on, openDialog, options, pill, plural, post, shortDate, state, toolButton, webLink } from "./core.js";
import { chapterName, chapterStatus, chapterSubtitle, countLabel, deleteSeries, downloadMissing, findSeries, isInRelease, monitorButton, progressColor, publicationLabel, setMonitored, siteName, typeLabel } from "./shared.js";
import { openEditor } from "./editor.js";
import { openReleases } from "./releases.js";
import { currentParameter, isSplit, refresh, render } from "./main.js";

const GROUP_SIZE = 50;

let chapters = [];
const NO_WAITS = { sites: [], chapters: {} };
let waits = NO_WAITS;
let loadedFor = 0;
let revision = "";
let openGroups = null;
let lastToggled = null;
const scanning = new Set();

const current = () => findSeries(currentParameter());

export const seriesPage = {
  title: () => current()?.title || "Series",
  async load() {
    const series = current();
    if (!series) return;
    if (loadedFor === series.id && revision === series.chapters_revision) return loadWaits(series);
    const { chapters: latest } = await get(`/api/series/${series.id}/chapters`);
    // The person may have opened another series while this one was loading.
    if (current()?.id !== series.id) return;
    if (loadedFor !== series.id) openGroups = null;
    chapters = latest;
    loadedFor = series.id;
    revision = series.chapters_revision;
    await loadWaits(series);
  },
  // On the side of an iPhone Duo, with the way back first.
  rail(short) {
    const series = current();
    const back = isSplit() ? "" : linkButton("#/", "back", "Back to Series");
    if (!series) return { main: back, more: "" };
    const actions = scanButton(series) + missingButton(series) + toolButton("series-edit", "edit", "Edit");
    const more = `${toolButton("series-releases", "search", "Search releases")}${toolButton("series-files", "file", "Files")}${linkButton(`#/history/${series.id}`, "history", "History")}${toolButton("series-delete", "trash", "Delete")}`;
    return short ? { main: back, more: actions + more } : { main: back + actions, more };
  },
  toolbar() {
    const series = current();
    if (!series) return "";
    return `
      ${brief(scanButton(series), "", "Refresh", " & scan")}
      ${brief(missingButton(series), "Download ", "missing")}
      ${brief(toolButton("series-releases", "search", "Search releases"), "Search ", "releases")}
      <i></i>
      ${toolButton("series-files", "file", "Files", "", "wide")}
      <a class="b wide" href="#/history/${series.id}">${icon("history")}<span>History</span></a>
      <i></i>
      ${toolButton("series-edit", "edit", "Edit")}
      ${toolButton("series-delete", "trash", "Delete")}`;
  },
  bare: true,
  body() {
    const series = current();
    if (!series) return `<div class="bd">${empty("Series not found", "It may have been deleted.", '<a class="btn p" href="#/">Back to the library</a>')}</div>`;
    return `${hero(series)}<div class="bd">${problem(series)}${loadedFor === series.id ? waits.sites.map(waitNote).join("") : ""}${releasesToCheck(series)}${looseFiles(series)}${chapterGroups(series)}</div>`;
  },
};

// Five full labels do not fit beside each other on a phone, so it shows one word of each.
const brief = (button, before, word, after = "") =>
  button.replace(`<span>${esc(before + word + after)}</span>`, `<span class="cap">${before && `<span class="wide">${before}</span>`}${word}${after && `<span class="wide">${esc(after)}</span>`}</span>`);

const needsSource = (series) => (series.local_only ? 'disabled title="Add a source in Edit first"' : "");
const scanButton = (series) => toolButton("series-scan", "refresh", "Refresh & scan", scanning.has(series.id) ? "disabled" : needsSource(series));
const missingButton = (series) => toolButton("series-missing", "download", "Download missing", series.missing_count ? needsSource(series) : "disabled");

function hero(series) {
  const cover = coverFor(series);
  const catalogs = Object.fromEntries((state.meta.metadata_providers || []).map((item) => [item.id, item.name]));
  const details = [typeLabel(series), publicationLabel(series), series.source_url ? `from ${siteName(series.source_url)}` : "Local files only"];
  const backups = series.backup_source_urls.filter((url) => url !== series.bulk_source_url).map(siteName).filter(Boolean);
  const sources = [siteName(series.source_url), series.bulk_source_url ? `bulk from ${siteName(series.bulk_source_url)}` : "", backups.length ? `backup ${backups.join(", ")}` : series.bulk_source_url ? "" : "no backup"];
  const size = fileSize(series.size_bytes);
  return `
    <div class="hero" data-key="hero-${series.id}">
      ${cover ? `<div class="bk" style="background-image:url('${esc(cover)}')"></div>` : ""}<div class="sh"></div>
      <div class="in">
        ${cover ? `<img src="${esc(cover)}" alt="" />` : ""}
        <div>
          <h1>${esc(series.title)}</h1>
          <div class="about">${esc(details.filter(Boolean).join(" · "))}</div>
          <div class="ch">
            <button class="chip" type="button" data-click="series-monitor" aria-pressed="${series.enabled}" ${series.local_only ? "disabled" : ""}>${icon("bookmark", { size: 16, filled: series.enabled })}${series.enabled ? "Monitored" : "Not monitored"}</button>
            ${webLink(series.metadata_url) ? `<a class="chip" href="${esc(series.metadata_url)}" target="_blank" rel="noreferrer">${icon("link", { size: 16 })}${esc(catalogs[series.metadata_provider] || "Catalog")}</a>` : ""}
            ${series.nsfw ? '<span class="chip">NSFW</span>' : ""}
            ${readerLinks(series)}
          </div>
          <div class="ch">
            <span class="chip"><b style="background:var(--${progressColor(series)})"></b>${countLabel(series)}</span>
            ${size ? `<span class="chip">${icon("disk", { size: 16 })}${size}</span>` : ""}
            ${webLink(series.source_url) ? `<a class="chip" href="${esc(series.source_url)}" target="_blank" rel="noreferrer">${icon("globe", { size: 16 })}${esc(sources.filter(Boolean).join(", "))}</a>` : ""}
          </div>
          <div class="path">${esc(series.folder)}</div>
        </div>
      </div>
    </div>`;
}

function readerLinks(series) {
  const latest = chapters.find((chapter) => chapter.status === "downloaded");
  const file = String(latest?.cbz_path || "").split(/[\\/]/).pop();
  return [["Kavita", state.settings.kavita_url], ["Komga", state.settings.komga_url]]
    .map(([name, address]) => [
      name,
      webLink(
        String(address || "")
          .replaceAll("{series}", encodeURIComponent(series.title))
          .replaceAll("{title}", encodeURIComponent(series.title))
          .replaceAll("{chapter}", encodeURIComponent(latest?.display_title || ""))
          .replaceAll("{file}", encodeURIComponent(file)),
      ),
    ])
    .filter(([, url]) => url)
    .map(([name, url]) => `<a class="chip" href="${esc(url)}" target="_blank" rel="noreferrer">${icon("book", { size: 16 })}Read in ${name}</a>`)
    .join("");
}

function problem(series) {
  if (!series.last_error) return "";
  return `<div class="alert">${icon("warn")}<div><strong>The last check failed</strong><p>${esc(series.last_error)}</p></div><button class="btn" type="button" data-click="series-edit">Change source</button></div>`;
}

async function loadWaits(series) {
  const latest = chapters.some((chapter) => chapter.status === "pending") ? await get(`/api/series/${series.id}/waits`) : NO_WAITS;
  if (loadedFor === series.id) waits = latest;
}

function waitNote({ site, bulk, paused, refusals, count, next, last }) {
  const name = esc(siteName(`https://${site}`) || site);
  const waiting = `${plural(count, "chapter")} ${count === 1 ? "is" : "are"} waiting.`;
  const reason = refusals > 1 ? `The site refused ${refusals} times in a row, so the waits get longer.` : "The site refused too many requests.";
  const text = paused
    ? `${reason} ${waiting} Next try in ${next}.`
    : `${waiting} ${count === 1 ? "It starts" : "The next one starts"} in ${next}${next === last ? "" : `, and the last in about ${last}`}.`;
  return `<div class="alert note" data-key="wait-${esc(site)}-${bulk}">${icon("history", { size: 20 })}<div><strong>${name} downloads are ${paused ? "paused" : "spaced out"}</strong><p>${text}</p></div><a class="btn" href="#/queue">Open queue</a></div>`;
}

function releasesToCheck(series) {
  const found = series.releases_to_check;
  if (!found || state.settings.release_search === "never") return "";
  const source = siteName(series.source_url);
  const one = found.count === 1;
  return `<div class="alert note" data-key="releases">${icon("search", { size: 20 })}<div><strong>${plural(found.count, "release")} may fill ${plural(found.chapters, "missing chapter")}</strong><p>Sakurarr was not certain about ${one ? "it" : "them"}, so it downloaded nothing.${state.settings.release_search === "backlogs" && source ? ` The chapters come from ${esc(source)} for now.` : ""}</p></div><button class="btn" type="button" data-click="series-releases">${one ? "Look at it" : "Look at releases"}</button></div>`;
}

function looseFiles(series) {
  const count = series.loose_file_count;
  if (!count) return "";
  return `<div class="alert note">${icon("file", { size: 20 })}<div><strong>${count === 1 ? "1 file in this folder is" : `${count.toLocaleString("en-US")} files in this folder are`} not linked to a chapter</strong><p>Sakurarr could not tell which ${count === 1 ? "chapter it holds. It stays as it is" : "chapters they hold. They stay as they are"} until you choose.</p></div><button class="btn" type="button" data-click="files-match">Match files</button></div>`;
}

// ---------- chapters ----------

// Fifty numbers per group, like 1–50 and 51–100. A season that restarts at
// chapter 1 gets groups of its own.
function groupChapters() {
  const groups = new Map();
  for (const chapter of chapters) {
    const season = /^S(\d+)-(.+)$/.exec(chapter.chapter_key);
    const number = Number(season ? season[2] : chapter.sort_key) || 0;
    const block = Math.max(0, Math.ceil(number / GROUP_SIZE) - 1);
    const key = `${season ? season[1] : ""}:${block}`;
    if (!groups.has(key)) groups.set(key, { key, season: season?.[1] || "", numbers: [], chapters: [] });
    groups.get(key).numbers.push(Math.floor(number));
    groups.get(key).chapters.push(chapter);
  }
  return [...groups.values()];
}

function groupTitle(group) {
  const first = Math.min(...group.numbers);
  const last = Math.max(...group.numbers);
  const range = first === last ? `Chapter ${first}` : `Chapters ${first}–${last}`;
  return group.season ? `Season ${group.season}: ${range.toLowerCase()}` : range;
}

function chapterGroups(series) {
  if (loadedFor !== series.id) return '<p class="sub">Loading chapters…</p>';
  if (!chapters.length) {
    return series.initialized || series.local_only
      ? empty("No chapters found", "Check the source in Edit, then refresh.")
      : empty("Looking for chapters", "The first check of a new series can take a minute.");
  }
  const groups = groupChapters();
  if (!openGroups) {
    // The newest group can be nearly empty, so open the one before it as well.
    openGroups = new Set(groups.slice(0, groups[0].chapters.length < 10 ? 2 : 1).map((group) => group.key));
  }
  return groups.map((group) => groupSection(series, group)).join("");
}

const isMissing = (chapter) => chapter.monitored && ["failed", "skipped"].includes(chapter.status) && !isInRelease(chapter);

function groupSection(series, group) {
  const isOpen = openGroups.has(group.key);
  const have = group.chapters.filter((chapter) => chapter.status === "downloaded").length;
  const wanted = group.chapters.filter((chapter) => chapter.status === "downloaded" || chapter.monitored).length;
  const queued = group.chapters.some((chapter) => ["pending", "downloading"].includes(chapter.status) || isInRelease(chapter));
  const missing = group.chapters.filter(isMissing).length;
  const monitored = group.chapters.every((chapter) => chapter.monitored);
  const color = !wanted ? "mute" : queued ? "purple" : have >= wanted ? (series.publication_status === "ended" ? "green" : "blue") : series.enabled ? "red" : "amber";
  const size = fileSize(group.chapters.reduce((sum, chapter) => sum + Number(chapter.file_size_bytes || 0), 0));
  const title = groupTitle(group);
  const count = wanted ? `${have} / ${wanted}` : `${plural(group.chapters.length, "chapter")}, none chosen`;
  return `
    <section class="cd group" data-key="${series.id}-${group.key}">
      <div class="gh">
        ${monitorButton("group-monitor", monitored, title.toLowerCase(), `data-group="${group.key}"`)}
        <button class="x" type="button" data-click="group-toggle" data-group="${group.key}" aria-expanded="${isOpen}">
          <span>${esc(title)}</span>${pill(count, color)}<span class="wide size">${size}</span><span class="arrow">${icon("down")}</span>
        </button>
        ${missing && !series.local_only ? `<button class="ib" type="button" data-click="group-download" data-group="${group.key}" title="Download ${plural(missing, "missing chapter")}" aria-label="Download ${plural(missing, "missing chapter")} in ${esc(title.toLowerCase())}">${icon("download")}</button>` : ""}
      </div>
      ${isOpen ? chapterTable(series, group) : ""}
    </section>`;
}

function chapterTable(series, group) {
  return `<table class="t chapters"><thead><tr><th><span class="sr">Monitored</span></th><th scope="col">Chapter</th><th scope="col" class="wide">Downloaded</th><th scope="col" class="wide">Pages</th><th scope="col" class="wide">Size</th><th scope="col">Status</th><th><span class="sr">Actions</span></th></tr></thead>
    <tbody>${group.chapters.map((chapter) => chapterRow(series, chapter)).join("")}</tbody></table>`;
}

function chapterRow(series, chapter) {
  const name = chapterName(chapter);
  const hasFile = chapter.status === "downloaded";
  const volume = hasFile && chapter.volume ? `${chapter.whole_volume ? "Inside" : "From"} volume ${chapter.volume}` : "";
  const ownTitle = chapterSubtitle(series.title, chapter);
  const subtitle = ownTitle && volume ? `${ownTitle}, ${volume[0].toLowerCase()}${volume.slice(1)}` : ownTitle || volume;
  const id = `data-id="${chapter.id}"`;
  const label = hasFile ? `<a href="/api/chapters/${chapter.id}/file" title="Save the CBZ file">${esc(name)}</a>` : esc(name);
  const isLocal = chapter.source_url.startsWith("local://");
  const wait = chapter.status === "pending" ? waits.chapters[chapter.id] : null;
  const button = (action, iconName, text) =>
    `<button class="ib" type="button" data-click="${action}" ${id} title="${text}" aria-label="${text}: ${esc(name)}">${icon(iconName, { size: 17 })}</button>`;
  let action = "";
  if (["pending", "downloading"].includes(chapter.status)) action = button("queue-remove", "close", "Remove from queue");
  else if (hasFile && !isLocal) action = button("chapter-replace", "refresh", "Download again");
  else if (!hasFile && !isLocal) action = button("chapter-download", "download", "Download");
  return `
    <tr data-key="${chapter.id}" class="${chapter.monitored || hasFile ? "" : "off"}">
      <td>${monitorButton("chapter-monitor", chapter.monitored, name.toLowerCase(), id)}</td>
      <th scope="row">${label}${subtitle ? `<span class="more">${esc(subtitle)}</span>` : ""}${chapter.error ? `<span class="why${chapter.error.startsWith("Not in the folder") || isInRelease(chapter) ? " calm" : ""}">${esc(chapter.error)}</span>` : ""}${wait ? `<span class="why calm">${esc(wait.text)}</span>` : ""}</th>
      <td class="wide n">${hasFile ? esc(shortDate(chapter.downloaded_at)) : ""}</td>
      <td class="wide n">${hasFile && chapter.page_count ? chapter.page_count : ""}</td>
      <td class="wide n">${hasFile && !chapter.whole_volume ? fileSize(chapter.file_size_bytes) : ""}</td>
      <td>${wait?.paused ? pill("Paused", "amber") : chapterStatus(chapter)}</td>
      <td class="act">${action}</td>
    </tr>`;
}

const groupOf = (element) => groupChapters().find((group) => group.key === element.dataset.group);

async function monitorChapters(ids, monitored) {
  await post("/api/chapters/monitor", { chapter_ids: ids, monitored });
  await refresh();
}

function openFiles(series) {
  const byPath = new Map();
  for (const chapter of chapters) {
    if (chapter.status !== "downloaded" || !chapter.cbz_path) continue;
    // A whole volume is one file, whose size is shared out between its chapters.
    const earlier = chapter.whole_volume ? byPath.get(chapter.cbz_path) : null;
    if (earlier) earlier.file_size_bytes += chapter.file_size_bytes;
    else byPath.set(chapter.whole_volume ? chapter.cbz_path : chapter.id, { ...chapter });
  }
  const files = [...byPath.values()];
  const rows = files
    .map(
      (chapter) => `<tr><th scope="row"><a href="/api/chapters/${chapter.id}/file">${esc(chapter.cbz_path.split(/[\\/]/).pop())}</a></th><td class="n wide">${chapter.page_count || ""}</td><td class="n">${fileSize(chapter.file_size_bytes) || '<span class="bad">Not found</span>'}</td></tr>`,
    )
    .join("");
  openDialog({
    title: `${series.title}: ${plural(files.length, "file")}`,
    body: `<p class="sub">${esc(series.folder)}</p>${files.length ? `<table class="t"><thead><tr><th scope="col">File</th><th scope="col" class="wide">Pages</th><th scope="col">Size</th></tr></thead><tbody>${rows}</tbody></table>` : "<p>No files yet.</p>"}`,
    footer: `<button class="btn" type="button" data-click="files-match">Files without a chapter</button><span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Close</button>`,
  });
}

// ---------- files without a chapter ----------

// Every chapter in every row would be slow in a folder with hundreds of loose files.
const MOST_OPTIONS = 20_000;

async function openMatchFiles(series) {
  const { files } = await get(`/api/series/${series.id}/loose-files`);
  document.querySelectorAll("dialog[open]").forEach((dialog) => dialog.close());
  if (!files.length) {
    openDialog({ title: `Match files: ${series.title}`, wide: false, body: "<p>Every CBZ file in this folder is linked to a chapter.</p>" });
    return;
  }
  const sorted = [...files].sort((one, two) => one.left_alone - two.left_alone);
  const withoutFile = chapters.filter((chapter) => ["pending", "failed", "skipped"].includes(chapter.status));
  const withFile = files.length * chapters.length <= MOST_OPTIONS ? chapters.filter((chapter) => chapter.status === "downloaded") : [];
  const dialog = openDialog({
    title: `Match files: ${series.title}`,
    name: "files-link",
    body: `<p class="sub">Choose the chapter each file holds. Nothing is renamed or deleted.</p>
      <table class="t found loose"><thead><tr><th class="tick"></th><th scope="col">File</th><th scope="col" class="chapter">Chapter</th></tr></thead><tbody>${sorted.map((file) => looseRow(series, file, withoutFile, withFile)).join("")}</tbody></table>`,
    footer: `<span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Cancel</button><button class="btn p" type="submit"></button>`,
  });
  countChosen(dialog.querySelector("form"));
}

function looseRow(series, file, withoutFile, withFile) {
  const known = file.chapter_ids.map((id) => chapters.find((chapter) => chapter.id === id)).filter(Boolean);
  const several = known.length > 1;
  const numbers = known.map((chapter) => chapter.chapter_key);
  const suggested = several ? `Chapters ${numbers.slice(0, -1).join(", ")} and ${numbers.at(-1)}` : known[0] && chapterName(known[0]);
  const isDamaged = !file.page_count;
  const hold = file.left_alone || file.has_file || isDamaged;
  const picked = hold ? "leave" : known.length ? `link:${file.chapter_ids.join(",")}` : "new";
  const listed = (items) => options(items.map((chapter) => [`link:${chapter.id}`, chapterName(chapter)]), picked);
  const note = isDamaged
    ? "This file is damaged or has no pages, so it cannot be linked."
    : file.left_alone
      ? "You left this one alone."
      : file.has_file
        ? `${suggested} already has a file`
        : several
          ? `One file, ${known.length} chapters`
          : known.length
            ? "Found by the number in its name"
            : `Not on ${series.source_url ? `${siteName(series.source_url)}’s` : "the chapter"} list. It is kept as an extra.`;
  const choices = `${options([["leave", "Leave it alone"], ...(several ? [[`link:${file.chapter_ids.join(",")}`, suggested]] : []), ["new", `New chapter: ${file.new_name}`]], picked)}
    ${withoutFile.length ? `<optgroup label="Chapters without a file">${listed(withoutFile)}</optgroup>` : ""}
    ${withFile.length ? `<optgroup label="Replace the current file of">${listed(withFile)}</optgroup>` : ""}`;
  return `<tr data-path="${esc(file.path)}" data-new-name="${esc(file.new_name)}"><td class="tick"><input type="checkbox" data-change="files-tick" aria-label="Link ${esc(file.name)}" ${hold ? "" : "checked"} ${isDamaged ? "disabled" : ""} /></td>
    <th scope="row"><strong>${esc(file.name)}</strong><span class="path">${isDamaged ? "" : `${plural(file.page_count, "page")}, `}${esc(file.size_label)}</span></th>
    <td class="chapter"><select data-change="files-pick" aria-label="Chapter for ${esc(file.name)}" ${isDamaged ? "disabled" : ""}>${choices}</select><span class="path">${esc(note)}</span></td></tr>`;
}

function chosenFiles(form) {
  return [...form.querySelectorAll("tbody tr")]
    .filter((row) => row.querySelector("[type=checkbox]").checked)
    .map((row) => {
      const [action, ids = ""] = row.querySelector("select").value.split(":");
      return { path: row.dataset.path, action, chapter_ids: ids ? ids.split(",").map(Number) : [], name: action === "new" ? row.dataset.newName : "" };
    });
}

function countChosen(form) {
  const chosen = chosenFiles(form);
  const linked = chosen.filter((item) => item.action !== "leave").length;
  const button = form.querySelector("[type=submit]");
  button.textContent = linked || !chosen.length ? `Link ${plural(linked, "file")}` : `Leave ${plural(chosen.length, "file")} alone`;
  button.disabled = !chosen.length;
}

on("change", {
  "files-tick": (element) => countChosen(element.form),
  "files-pick": (element) => {
    element.closest("tr").querySelector("[type=checkbox]").checked = true;
    countChosen(element.form);
  },
});

on("submit", {
  "files-link": async (form, event) => {
    const { linked } = await busy(event.submitter, () => post(`/api/series/${current().id}/loose-files`, { files: chosenFiles(form) }));
    form.closest("dialog").close();
    notify(linked ? `Linked files to ${plural(linked, "chapter")}.` : "Saved.", "success");
    await refresh();
  },
});

on("click", {
  "series-scan": async () => {
    const series = current();
    scanning.add(series.id);
    render();
    try {
      await post(`/api/series/${series.id}/check`);
      notify(`Checking ${series.title} for new chapters.`);
    } finally {
      // The check itself runs on the server; this only stops a double press.
      setTimeout(() => {
        scanning.delete(series.id);
        void refresh();
      }, 3000);
    }
  },
  "series-missing": async () => {
    await downloadMissing([current()]);
    await refresh();
  },
  "files-match": (button) => busy(button, () => openMatchFiles(current())),
  "series-files": () => openFiles(current()),
  "series-releases": () => openReleases(current()),
  "series-edit": () => openEditor(current()),
  "series-delete": async () => {
    if (!(await deleteSeries([current()]))) return;
    location.hash = "#/";
    await refresh();
  },
  "series-monitor": async () => {
    const series = current();
    await setMonitored([series], !series.enabled);
    await refresh();
  },
  "group-toggle": (element) => {
    const key = element.dataset.group;
    if (!openGroups.delete(key)) openGroups.add(key);
    render();
  },
  "group-monitor": (element) => {
    const group = groupOf(element);
    return monitorChapters(group.chapters.map((chapter) => chapter.id), !group.chapters.every((chapter) => chapter.monitored));
  },
  "group-download": async (element) => {
    const ids = groupOf(element)
      .chapters.filter(isMissing)
      .map((chapter) => chapter.id);
    const { queued } = await post("/api/chapters/queue", { chapter_ids: ids });
    notify(`Queued ${plural(queued, "chapter")}.`, "success");
    await refresh();
  },
  "chapter-monitor": async (element, event) => {
    const id = Number(element.dataset.id);
    const monitored = !chapters.find((chapter) => chapter.id === id).monitored;
    const ids = chapters.map((chapter) => chapter.id);
    let picked = [id];
    if (event.shiftKey && ids.includes(lastToggled)) {
      const [start, end] = [ids.indexOf(lastToggled), ids.indexOf(id)].sort((left, right) => left - right);
      picked = ids.slice(start, end + 1);
    }
    lastToggled = id;
    await monitorChapters(picked, monitored);
  },
  "chapter-download": async (element) => {
    await post(`/api/chapters/${element.dataset.id}/retry`);
    await refresh();
  },
  "chapter-replace": async (element) => {
    await post(`/api/chapters/${element.dataset.id}/retry?replace_file=true`);
    notify("Queued. The current file stays until the new one is complete.");
    await refresh();
  },
});

// Add new: one search over every site, and one short form.

import { imageUrl } from "./art.js";
import { busy, empty, esc, field, get, icon, notify, on, openDialog, options, pill, post, remember, remembered, state } from "./core.js";
import { MONITOR_CHOICES, chosenMatch, folderName, formFolder, joinFolder, matchField, namingField, rootField, showTranslators } from "./editor.js";
import { publicationLabel, seriesLink } from "./shared.js";
import { currentParameter, refresh, render } from "./main.js";

let query = "";
let results = null;
let searching = false;
let failure = "";
let searchNumber = 0;
let adding = null;

export const addPage = {
  title: "Add new",
  enter() {
    const wanted = currentParameter();
    if (wanted && wanted !== query) void search(wanted);
  },
  ready() {
    document.querySelector("#addSearch [name=query]")?.focus();
  },
  body() {
    const count = state.meta.supported_source_count || 0;
    return `
      <div class="narrow">
        <form class="big-search" id="addSearch" data-submit="add-search" role="search">
          ${icon("search")}<input name="query" type="search" value="${esc(query)}" placeholder="Title or link" aria-label="Search for a series or paste a link" autocomplete="off" />
          <button class="btn p" type="submit" ${searching ? "disabled" : ""}>${searching ? "Searching…" : "Search"}</button>
        </form>
        <p class="sub">Search by title, or paste a link from any of the ${count} supported sites.</p>
        ${resultList()}
      </div>`;
  },
};

function resultList() {
  if (searching) return '<p class="sub" role="status">Asking the sites. This can take up to half a minute.</p>';
  if (failure) return empty("The search did not work", failure);
  if (!results) return "";
  if (!results.length) return empty("Nothing found", "Try another spelling, or paste a link to the series page.");
  return results.map(result).join("");
}

function result(item, index) {
  const cover = imageUrl(item.cover_image_url);
  const chips = [item.type, publicationLabel({ publication_status: item.status })];
  return `
    <article class="cd result">
      ${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" />` : `<span class="noart">${icon("book", { size: 26 })}</span>`}
      <div>
        <div class="head"><h2 class="h">${esc(item.title)}</h2>
          ${item.library_id ? `<a class="btn" href="${seriesLink(item.library_id)}">${icon("check", { size: 16 })}In library</a>` : `<button class="btn p" type="button" data-click="add-open" data-index="${index}">Add</button>`}</div>
        ${chips.some(Boolean) ? `<div class="chips">${chips.filter(Boolean).map((chip) => pill(chip)).join("")}</div>` : ""}
        <div class="roles" data-sources-of="${index}">${resultSources(item)}</div>
        <p class="sub clamp">${esc(item.description)}</p>
      </div>
    </article>`;
}

async function search(text) {
  query = text.trim();
  if (query.length < 2) return;
  const number = ++searchNumber;
  searching = true;
  failure = "";
  render();
  try {
    const found = await get(`/api/discover?query=${encodeURIComponent(query)}`);
    if (number === searchNumber) results = found.results;
  } catch (error) {
    if (number === searchNumber) failure = error.message;
  } finally {
    if (number === searchNumber) {
      searching = false;
      render();
      if (results && !failure) void compareResults(number);
    }
  }
}

function defaultRoot(type) {
  const roots = state.settings.library_roots || [];
  const matching = roots.find((root) => type && root.toLowerCase().split(/[\\/]/).pop() === type.toLowerCase());
  const last = remembered("add-root", "");
  return matching || (roots.includes(last) ? last : roots[0] || "");
}

// ---------- recommended sources ----------

// Only the first results are compared by themselves, to ask the sites for little.
const COMPARED_RESULTS = 3;
const MOST_SITES = 8;
const BULK_HINT = "Used when more than 5 chapters are waiting, such as the first download.";

const compare = (sources) => post("/api/discover/compare", { urls: sources.slice(0, MOST_SITES).map((source) => source.url) });

async function compareResults(number) {
  const several = results.filter((item) => item.sources.length > 1 && !item.library_id).slice(0, COMPARED_RESULTS);
  for (const item of several) {
    const compared = await compare(item.sources).catch(() => null);
    if (number !== searchNumber) return;
    if (!compared?.main) continue;
    item.compared = compared;
    const area = document.querySelector(`[data-sources-of="${results.indexOf(item)}"]`);
    if (area) area.innerHTML = resultSources(item);
  }
}

const sitesOf = (item) => [...new Set(item.sources.map((source) => source.site_name))];

function resultSources(item) {
  const names = sitesOf(item);
  if (!item.compared) return pill(names.length > 1 ? `${names.length} sources: ${names.join(", ")}` : names[0]);
  const roles = new Map(item.compared.sources.map((source) => [source.url, source.role]));
  const named = (role) => item.sources.filter((source) => roles.get(source.url) === role);
  const label = (text) => (source) => `<span class="role"><em>${text}</em>${esc(source.site_name)}</span>`;
  const main = named("main");
  const backups = named("backup");
  const left = item.sources.length - main.length - backups.length;
  return `<span class="sub">Recommended:</span>${main.map(label("Main")).join("")}${backups.map(label("Backup")).join("")}${left ? `<span class="sub">${left} more</span>` : ""}`;
}

// What is chosen in the open dialog. Recommendations fill it in until the person changes something.
let choice = null;

const chosenBackups = () => adding.sources.map((source) => source.url).filter((url) => url !== choice.main && choice.backups.has(url)).slice(0, MOST_SITES);

function applyRecommendation(compared) {
  choice.compared = compared;
  if (!compared.main || choice.changed) return;
  const recommended = new Set(compared.sources.filter((source) => source.role).map((source) => source.url));
  // Someone who pasted a link picked that site, so it stays the main source.
  const main = choice.pasted ? choice.main : compared.main;
  choice.backups = recommended.has(main) ? recommended : new Set();
  choice.backups.delete(main);
  choice.main = main;
  choice.bulk = main === compared.main ? compared.bulk : "";
}

function sourceRow(item, source) {
  const about = choice.compared?.sources.find((other) => other.url === source.url);
  const role = choice.done ? about?.role : "";
  const isMain = source.url === choice.main;
  const name = esc(source.site_name);
  const title = source.title === item.title ? "" : `${esc(source.title)}. `;
  const note = about ? esc(about.note) + (choice.done && choice.compared.most_complete === source.url ? " The most complete list." : "") : choice.done ? "" : "Reading its chapter list…";
  return `<div class="srow ${choice.done && !role ? "off" : ""}">
    <input type="radio" name="source_url" value="${esc(source.url)}" data-change="add-main" aria-label="${name} as the main source" ${isMain ? "checked" : ""} />
    <input type="checkbox" value="${esc(source.url)}" data-change="add-backup" aria-label="${name} as a backup" ${isMain ? "disabled" : ""} ${!isMain && choice.backups.has(source.url) ? "checked" : ""} />
    <div><strong>${name}</strong>${role ? pill(`Recommended ${role}`) : ""}<small>${title}${note}</small></div></div>`;
}

function drawSources(form) {
  const area = form.querySelector("[data-sources]");
  const focused = area.contains(document.activeElement) ? document.activeElement : null;
  const others = Math.max(0, (state.meta.searched_site_count || 0) - choice.asked);
  const status = choice.done
    ? choice.compared ? (adding.sources.length > 1 ? "" : "No other site was found with this title.") : "The chapter lists could not be compared."
    : `${choice.searching && others ? `Looking on ${others} more sites. ` : ""}Recommendations appear when this is done. You can also choose now.`;
  area.innerHTML = `<div class="srcs" role="group" aria-labelledby="sourcesLabel"><div class="srow head" aria-hidden="true"><i>Main</i><i>Backup</i><i></i></div>${adding.sources.map((source) => sourceRow(adding, source)).join("")}</div><small role="status">${status}</small>`;
  if (focused) [...area.querySelectorAll("input")].find((input) => input.type === focused.type && input.value === focused.value)?.focus();
  drawBulk(form);
}

function drawBulk(form) {
  const area = form.querySelector("[data-bulk-choice]");
  const backups = chosenBackups();
  if (!backups.includes(choice.bulk)) choice.bulk = "";
  if (!backups.length) return void (area.innerHTML = "");
  const nameOf = (url) => adding.sources.find((source) => source.url === url).site_name;
  const recommended = choice.done && choice.main === choice.compared?.main ? choice.compared.bulk : "";
  const items = [["", `Same as main (${nameOf(choice.main)})`], ...backups.map((url) => [url, `${nameOf(url)}${url === recommended ? " (recommended)" : ""}`])];
  const hint = choice.bulk && choice.bulk === recommended ? `${esc(nameOf(choice.main))} refuses big downloads, so ${esc(nameOf(choice.bulk))} is the better choice for the first one.` : BULK_HINT;
  area.innerHTML = field("Bulk downloads from", `<select name="bulk_source_url" data-change="add-bulk">${options(items, choice.bulk)}</select>`, hint);
}

async function recommendSources(form, item) {
  const mine = choice;
  const isOpen = () => choice === mine && form.isConnected;
  const show = () => {
    const before = form.elements.source_url.value;
    drawSources(form);
    if (mine.main !== before) void showTranslators(form);
  };
  const more = post("/api/discover/more", { titles: titlesOf(item), urls: item.sources.map((source) => source.url).slice(0, MOST_SITES) }).catch(() => ({ sources: [] }));
  const first = await compare(item.sources).catch(() => null);
  if (!isOpen()) return;
  if (first) mine.compared = first;
  show();
  const known = new Set(item.sources.map((source) => source.url));
  const found = (await more).sources.filter((source) => !known.has(source.url));
  if (!isOpen()) return;
  mine.searching = false;
  item.sources.push(...found);
  if (found.length) {
    show();
    const all = await compare(item.sources).catch(() => null);
    if (!isOpen()) return;
    if (all) mine.compared = all;
  }
  mine.done = true;
  if (mine.compared) applyRecommendation(mine.compared);
  show();
}

// The title a site uses finds more on other sites than the catalog's own one.
const titlesOf = (item) => [...new Set([(item.sources.find((source) => source.site_name !== "Atsumaru") || item).title, item.title, ...(item.titles || [])])].slice(0, 60);

on("change", {
  "add-main": (element) => {
    const { form } = element;
    // The site that was the main one is kept as a backup.
    choice.backups.add(choice.main);
    choice.main = element.value;
    choice.changed = true;
    drawSources(form);
    return showTranslators(form);
  },
  "add-backup": (element) => {
    if (element.checked) choice.backups.add(element.value);
    else choice.backups.delete(element.value);
    choice.changed = true;
    drawBulk(element.form);
  },
  "add-bulk": (element) => {
    choice.bulk = element.value;
    choice.changed = true;
    drawBulk(element.form);
    element.form.elements.bulk_source_url.focus();
  },
});

function openAdd(item) {
  adding = item;
  const cover = imageUrl(item.cover_image_url);
  const root = defaultRoot(item.type);
  choice = {
    main: item.sources[0].url,
    backups: new Set(item.sources.slice(1).map((source) => source.url)),
    bulk: "",
    compared: null,
    asked: item.sources.length,
    searching: true,
    done: false,
    changed: false,
    pasted: /^https?:\/\//i.test(query),
  };
  const dialog = openDialog({
    title: item.title,
    name: "add-series",
    body: `
      <div class="add">
        ${cover ? `<img class="wide" src="${esc(cover)}" alt="" />` : ""}
        <div>
          ${rootField(root, `Saves to ${esc(joinFolder(root, folderName(item.title)))}`)}
          ${field("Monitor", `<select name="monitor">${options(MONITOR_CHOICES, remembered("add-monitor", "all"))}</select>`, "Which chapters to download, now and later.")}
          <div class="f"><span id="sourcesLabel">Sources</span><div data-sources></div></div>
          <div data-bulk-choice></div>
          <div data-translator></div>
          <details><summary>More options</summary>
            ${field("Library title", `<input name="title" required maxlength="120" value="${esc(item.title.slice(0, 120))}" data-input="editor-title" />`)}
            ${matchField(item.metadata)}
            ${namingField("naming_format", "", "Use the default")}
          </details>
        </div>
      </div>`,
    footer: `<label class="ckb"><input type="checkbox" name="download_now" checked />Download missing chapters now</label><span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Cancel</button><button class="btn p" type="submit">Add series</button>`,
  });
  const form = dialog.querySelector("form");
  drawSources(form);
  void showTranslators(form);
  void recommendSources(form, item);
}

on("submit", {
  "add-search": (form) => search(form.elements.query.value),
  "add-series": async (form, event) => {
    const values = form.elements;
    const source = choice.main;
    const { series } = await busy(event.submitter, () =>
      post("/api/series", {
        ...chosenMatch(),
        title: values.title.value.trim(),
        source_url: source,
        backup_source_urls: chosenBackups(),
        bulk_source_url: choice.bulk,
        folder: formFolder(form),
        monitor: values.monitor.value,
        metadata_provider_override: values.metadata_provider_override.value || null,
        naming_format: values.naming_format.value.trim() || null,
        preferred_translator: values.preferred_translator?.value || "auto",
        download_now: values.download_now.checked,
      }),
    );
    remember("add-monitor", values.monitor.value);
    remember("add-root", values.root.value);
    adding.library_id = series.id;
    form.closest("dialog").close();
    notify(`Added ${series.title}.`, "success");
    location.hash = seriesLink(series.id);
    await refresh();
  },
});

on("click", { "add-open": (button) => openAdd(results[Number(button.dataset.index)]) });

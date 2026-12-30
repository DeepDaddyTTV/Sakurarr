// The library: a wall of posters or a table.

import { coverFor, titleKey } from "./art.js";
import { empty, esc, field, icon, linkButton, on, options, plural, popover, post, notify, remember, remembered, shortDate, state, toolButton } from "./core.js";
import { countLabel, deleteSeries, downloadMissing, isHidden, nsfwButton, progressBar, progressColor, publicationLabel, seriesLink, setMonitored, typeLabel } from "./shared.js";
import { refresh, render, splitSeries } from "./main.js";
import { currentPose } from "./pose.js";
import { openEditor } from "./editor.js";

const SORTS = [["title", "Title"], ["latest", "Latest"], ["missing", "Missing"], ["added", "Added"]];
const FILTERS = [
  ["all", "All", () => true],
  ["monitored", "Monitored", (series) => series.enabled],
  ["unmonitored", "Unmonitored", (series) => !series.enabled],
  ["missing", "Missing", (series) => series.missing_count > 0],
  ["Manga", "Manga", (series) => typeLabel(series) === "Manga"],
  ["Manhwa", "Manhwa", (series) => typeLabel(series) === "Manhwa"],
  ["Manhua", "Manhua", (series) => typeLabel(series) === "Manhua"],
];
const LEGEND = [
  ["blue", "Up to date"],
  ["green", "Complete, ended"],
  ["red", "Missing, monitored"],
  ["amber", "Missing, unmonitored"],
  ["purple", "Queued or downloading"],
];

let table = remembered("library-view", "posters") === "table";
let sort = remembered("library-sort", "title");
let filter = remembered("library-filter", "all");
let search = "";
let selecting = false;
const selected = new Set();

export function setLibraryView(view) {
  table = view === "table";
  remember("library-view", view);
}

export function setLibrarySearch(value) {
  search = value;
}

const byTitle = (left, right) => left.title.localeCompare(right.title, "en", { sensitivity: "base", numeric: true });

function matchingSeries() {
  const matches = FILTERS.find(([id]) => id === filter)?.[2] || FILTERS[0][2];
  return state.series.filter(matches).filter((series) => titleKey(series.title).includes(titleKey(search)));
}

export function visibleSeries() {
  const order = {
    latest: (left, right) => String(right.last_downloaded_at || "").localeCompare(String(left.last_downloaded_at || "")),
    missing: (left, right) => right.missing_count - left.missing_count,
    added: (left, right) => String(right.created_at).localeCompare(String(left.created_at)),
  }[sort];
  return matchingSeries()
    .filter((series) => !isHidden(series))
    .sort((left, right) => order?.(left, right) || byTitle(left, right));
}

// A series that was picked and then hidden must not be changed unseen.
const chosen = () => state.series.filter((series) => selected.has(series.id) && !isHidden(series));

const addButton = () => linkButton("#/add", "plus", "Add new");
const updateButton = () => toolButton("scan-all", "refresh", "Update all", state.status.scan ? "disabled" : "");
const selectButton = () =>
  toolButton("toggle-selecting", "check", selecting ? "Stop selecting" : "Select", `aria-pressed="${selecting}"`, selecting ? "on" : "");
const viewButton = (label) => toolButton("toggle-view", table ? "list" : "grid", label, 'title="Switch between posters and table"');
const sortSelect = () => `<select aria-label="Sort" data-change="library-sort">${options(SORTS, sort)}</select>`;

function filterSelect() {
  // Other types appear only once the library has one.
  const types = new Set(state.series.map(typeLabel));
  const filters = FILTERS.filter(([id]) => !/^Man/.test(id) || types.has(id) || id === filter);
  return `<select aria-label="Filter" data-change="library-filter">${options(filters, filter)}</select>`;
}

const sortFields = () => field("Sort", sortSelect()) + field("Filter", filterSelect());
const otherView = () => viewButton(table ? "Show as posters" : "Show as table");

export const libraryPage = {
  title: "Series",
  toolbar() {
    return `
      ${currentPose() === "upright" ? addButton() : ""}
      ${updateButton()}
      ${selectButton()}
      <span class="sp"></span>
      ${nsfwButton()}
      ${viewButton(table ? "Table" : "Posters")}
      <label>${icon("sort")}${sortSelect()}</label>
      <label>${icon("filter")}${filterSelect()}</label>`;
  },
  // Beside an open series there is less room, so sorting moves into a menu.
  paneToolbar: () => `${addButton()}${selecting ? "" : updateButton()}${selectButton()}${popover("filter", "Sort and filter", sortFields() + nsfwButton() + otherView())}`,
  rail(short) {
    const first = selecting ? selectButton() : addButton();
    const more = `${selecting ? "" : selectButton()}${nsfwButton()}${otherView()}${linkButton("#/import", "folder", "Library import")}`;
    return short
      ? { main: first, more: updateButton() + more + sortFields() }
      : { main: first + updateButton() + popover("filter", "Sort and filter", sortFields()), more };
  },
  body() {
    if (!state.series.length) {
      return empty(
        "Your library is empty",
        "Search the supported sites for a series, or bring in folders you already have.",
        `<div class="row"><a class="btn p" href="#/add">Add new</a><a class="btn" href="#/import">Library import</a></div>`,
      );
    }
    const list = visibleSeries();
    const hidden = matchingSeries().filter(isHidden).length;
    const nothing = hidden
      ? empty(
          `${hidden.toLocaleString("en-US")} NSFW series hidden`,
          search.trim() ? `${hidden === 1 ? "The only match" : "Every match"} for “${search.trim()}” is marked NSFW.` : "Everything this filter finds is marked NSFW.",
          '<button class="btn p" type="button" data-click="toggle-nsfw">Show NSFW</button>',
        )
      : search.trim()
      ? empty("Nothing in your library matches", `No series called “${search.trim()}”.`, `<a class="btn p" href="#/add/${encodeURIComponent(search.trim())}">Search the sites instead</a>`)
      : empty("Nothing matches this filter", "Choose another filter to see the rest of the library.");
    const allHidden = state.series.filter(isHidden).length;
    const files = state.series.reduce((sum, series) => sum + series.downloaded_count, 0);
    return `
      ${!list.length ? nothing : table ? tableView(list) : `<div class="pg">${list.map(poster).join("")}</div>`}
      <div class="lg">${LEGEND.map(([color, label]) => `<span><b style="background:var(--${color})"></b>${label}</span>`).join("")}
        <span class="wide end">${plural(state.series.length, "series", "series")}, ${state.series.filter((series) => series.enabled).length} monitored. ${plural(files, "file")}.${allHidden ? ` ${allHidden.toLocaleString("en-US")} NSFW hidden.` : ""}</span></div>`;
  },
  footer() {
    if (!selecting) return "";
    const count = chosen().length;
    const none = count ? "" : "disabled";
    return `<strong>${count} selected</strong><span class="sp"></span>
      ${count === 1 ? toolButton("selected-edit", "edit", "Edit") : ""}
      ${toolButton("selected-monitor", "bookmark", "Monitor", none)}
      ${toolButton("selected-unmonitor", "close", "Unmonitor", none)}
      ${toolButton("selected-missing", "download", "Get missing", `${none} title="Download missing chapters"`)}
      ${toolButton("selected-delete", "trash", "Delete", none)}`;
  },
  leave() {
    selecting = false;
    selected.clear();
  },
};

function subtitle(series) {
  if (series.downloading_count + series.pending_count) return `${plural(series.downloading_count + series.pending_count, "chapter")} in the queue`;
  if (!series.enabled) return "Not monitored";
  return series.last_downloaded_at ? `Latest ${shortDate(series.last_downloaded_at)}` : "Monitored";
}

function poster(series) {
  const cover = coverFor(series);
  const status = publicationLabel(series);
  const isChosen = selected.has(series.id);
  const isOpen = !selecting && splitSeries() === series.id;
  return `
    <a class="po${isChosen || isOpen ? " chosen" : ""}" data-key="${series.id}" href="${seriesLink(series.id)}" ${isOpen ? 'aria-current="true"' : ""} ${selecting ? `data-click="pick-series" data-id="${series.id}" role="checkbox" aria-checked="${isChosen}"` : ""}>
      <div class="im">${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" />` : `<span class="noart">${esc(series.title)}</span>`}
        ${status ? `<span class="st"><b class="${series.publication_status}"></b>${status}</span>` : ""}
        ${series.nsfw && !selecting ? '<span class="st nsfw">NSFW</span>' : ""}
        ${selecting ? `<span class="ck${isChosen ? " y" : ""}">${isChosen ? icon("check", { size: 14 }) : ""}</span>` : ""}
      </div>
      ${progressBar(series.downloaded_count, series.wanted_count, progressColor(series))}
      <div class="ti" title="${esc(series.title)}">${esc(series.title)}</div>
      <div class="me">${countLabel(series)} chapters</div>
      <div class="me">${esc(subtitle(series))}</div>
    </a>`;
}

function tableView(list) {
  const rows = list
    .map(
      (series) => `
      <tr data-key="${series.id}">
        ${selecting ? `<td><input type="checkbox" aria-label="Select ${esc(series.title)}" data-change="pick-series" data-id="${series.id}" ${selected.has(series.id) ? "checked" : ""} /></td>` : ""}
        <th scope="row"><a href="${seriesLink(series.id)}">${esc(series.title)}</a>${series.nsfw ? '<span class="more">NSFW</span>' : ""}</th>
        <td class="wide">${esc(typeLabel(series))}</td>
        <td class="wide">${esc(publicationLabel(series))}</td>
        <td class="wide">${series.enabled ? "Yes" : "No"}</td>
        <td class="wide n">${esc(shortDate(series.last_downloaded_at)) || "–"}</td>
        <td><div class="meter">${progressBar(series.downloaded_count, series.wanted_count, progressColor(series))}<span>${countLabel(series)}</span></div></td>
      </tr>`,
    )
    .join("");
  return `<div class="tw"><table class="t"><thead><tr>${selecting ? "<th></th>" : ""}<th scope="col">Series</th><th scope="col" class="wide">Type</th><th scope="col" class="wide">Status</th><th scope="col" class="wide">Monitored</th><th scope="col" class="wide">Latest download</th><th scope="col" class="chapters">Chapters</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function pick(element, event) {
  if (event.type === "click") event.preventDefault();
  const id = Number(element.dataset.id);
  if (!selected.delete(id)) selected.add(id);
  render();
}

on("change", {
  "library-sort": (element) => {
    sort = element.value;
    remember("library-sort", sort);
    render();
  },
  "library-filter": (element) => {
    filter = element.value;
    remember("library-filter", filter);
    render();
  },
  "pick-series": pick,
});

on("click", {
  "pick-series": pick,
  "scan-all": async () => {
    const { started } = await post("/api/system/scan");
    notify(started ? "Checking every monitored series for new chapters." : "A check is already running.");
    await refresh();
  },
  "toggle-view": () => {
    setLibraryView(table ? "posters" : "table");
    render();
  },
  "toggle-selecting": () => {
    selecting = !selecting;
    selected.clear();
    render();
  },
  "selected-edit": () => openEditor(chosen()[0]),
  "selected-monitor": async () => {
    await setMonitored(chosen(), true);
    await refresh();
  },
  "selected-unmonitor": async () => {
    await setMonitored(chosen(), false);
    await refresh();
  },
  "selected-missing": async () => {
    await downloadMissing(chosen());
    await refresh();
  },
  "selected-delete": async () => {
    if (!(await deleteSeries(chosen()))) return;
    selected.clear();
    await refresh();
  },
});

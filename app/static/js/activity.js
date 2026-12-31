// Wanted, Queue and History: chapters across the whole library.

import { confirmAction, dateTime, empty, esc, get, icon, notify, on, options, pill, plural, post, remember, remembered, shortDate, toolButton } from "./core.js";
import { chapterName, findSeries, hiddenNote, hideNsfw, nsfwButton, progressBar, seriesLink, siteName } from "./shared.js";
import { discardReleases } from "./releases.js";
import { currentParameter, refresh, render } from "./main.js";

const checkbox = (action, id, ticked, label) =>
  `<input type="checkbox" data-change="${action}" data-id="${id}" aria-label="${esc(label)}" ${ticked ? "checked" : ""} />`;

const rowButton = (action, id, iconName, label) =>
  `<button class="ib" type="button" data-click="${action}" data-id="${id}" title="${esc(label)}" aria-label="${esc(label)}">${icon(iconName, { size: 17 })}</button>`;

function toggle(set, all) {
  return (element) => {
    const ids = element.dataset.id === "all" ? all() : [Number(element.dataset.id)];
    for (const id of ids) {
      if (element.checked) set.add(id);
      else set.delete(id);
    }
    render();
  };
}

// ---------- wanted ----------

const WANTED_FILTERS = [
  ["all", "All", () => true],
  ["monitored", "Monitored series", (chapter) => chapter.series_enabled],
  ["failed", "Failed", (chapter) => chapter.status === "failed"],
];
const PAGE = 200;

let wanted = null;
let wantedFilter = remembered("wanted-filter", "all");
let wantedShown = PAGE;
const wantedPicked = new Set();

const wantedList = () => (wanted || []).filter(WANTED_FILTERS.find(([id]) => id === wantedFilter)?.[2] || (() => true));
const pickedWanted = () => wantedList().filter((chapter) => wantedPicked.has(chapter.id)).map((chapter) => chapter.id);

export const wantedPage = {
  title: "Wanted",
  async load() {
    wanted = (await get(`/api/wanted?${hideNsfw()}`)).chapters;
  },
  toolbar() {
    const none = pickedWanted().length ? "" : "disabled";
    const total = wantedList().length;
    return `
      ${toolButton("wanted-download", "download", "Download", `${none} title="Download the selected chapters"`)}
      ${toolButton("wanted-ignore", "close", "Unmonitor", `${none} title="Stop monitoring the selected chapters"`)}
      <i></i>${toolButton("wanted-all", "refresh", `Retry all ${total ? total.toLocaleString("en-US") : ""}`, total ? "" : "disabled")}
      <span class="sp"></span>
      ${nsfwButton()}
      <label>${icon("filter")}<select aria-label="Filter" data-change="wanted-filter">${options(WANTED_FILTERS, wantedFilter)}</select></label>`;
  },
  body() {
    if (!wanted) return '<p class="sub">Loading…</p>';
    const list = wantedList();
    if (!list.length) return empty("Nothing is missing", wanted.length ? "Choose another filter to see the rest." : `Every monitored chapter has a file.${hiddenNote()}`);
    const rows = list
      .slice(0, wantedShown)
      .map((chapter) => {
        const name = chapterName(chapter);
        const reason = chapter.error || (chapter.series_enabled ? "Waiting for the next check" : "Not downloaded yet");
        return `<tr data-key="${chapter.id}"><td>${checkbox("wanted-pick", chapter.id, wantedPicked.has(chapter.id), `Select ${chapter.series_title} ${name}`)}</td>
          <th scope="row"><a href="${seriesLink(chapter.series_id)}">${esc(chapter.series_title)}</a>${chapter.series_enabled ? "" : '<span class="more">Not monitored</span>'}<span class="why phone">${esc(reason)}</span></th>
          <td class="key">${esc(name)}</td><td class="wide n">${esc(reason)}</td><td class="wide n key">${esc(shortDate(chapter.discovered_at))}</td>
          <td class="act">${chapter.local_only ? "" : rowButton("wanted-one", chapter.id, "download", "Download")}${rowButton("wanted-ignore-one", chapter.id, "close", "Stop monitoring")}</td></tr>`;
      })
      .join("");
    const all = list.every((chapter) => wantedPicked.has(chapter.id));
    return `<div class="tw"><table class="t"><thead><tr><th>${checkbox("wanted-pick", "all", all, "Select all")}</th><th scope="col" class="name">Series</th><th scope="col">Chapter</th><th scope="col" class="wide">Reason</th><th scope="col" class="wide">Found</th><th><span class="sr">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>
      ${list.length > wantedShown ? `<div class="row"><button class="btn" type="button" data-click="wanted-more">Show more</button><span class="sub">Showing ${wantedShown} of ${list.length.toLocaleString("en-US")}</span></div>` : ""}`;
  },
  leave: () => wantedPicked.clear(),
};

async function download(ids) {
  const { queued } = await post("/api/chapters/queue", { chapter_ids: ids });
  wantedPicked.clear();
  notify(`Queued ${plural(queued, "chapter")}.`, "success");
  await refresh();
}

async function ignore(ids) {
  await post("/api/chapters/monitor", { chapter_ids: ids, monitored: false });
  wantedPicked.clear();
  notify(`${plural(ids.length, "chapter")} no longer monitored. Turn them back on from the series page.`);
  await refresh();
}

on("click", {
  "wanted-download": () => download(pickedWanted()),
  "wanted-ignore": () => ignore(pickedWanted()),
  "wanted-one": (button) => download([Number(button.dataset.id)]),
  "wanted-ignore-one": (button) => ignore([Number(button.dataset.id)]),
  "wanted-more": () => {
    wantedShown += PAGE;
    render();
  },
  "wanted-all": async () => {
    const ids = wantedList().map((chapter) => chapter.id);
    const answer = await confirmAction({
      title: `Download ${plural(ids.length, "chapter")}?`,
      body: "Every chapter in this list goes into the queue. They download one at a time.",
      action: "Download",
    });
    if (answer) await download(ids);
  },
});

on("change", {
  "wanted-filter": (element) => {
    wantedFilter = element.value;
    remember("wanted-filter", wantedFilter);
    wantedShown = PAGE;
    render();
  },
  "wanted-pick": toggle(wantedPicked, () => wantedList().map((chapter) => chapter.id)),
});

// ---------- queue ----------

let queue = null;
const queuePicked = new Set();

// Torrents and Usenet downloads have negative numbers here, so that they never mix with chapters.
const queueList = () => (queue ? [...queue.releases.map((release) => ({ ...release, release: release.id, id: -release.id })), ...queue.downloading, ...queue.pending] : []);
const pickedQueue = () => queueList().filter((chapter) => queuePicked.has(chapter.id)).map((chapter) => chapter.id);

export const queuePage = {
  title: "Queue",
  refreshSeconds: 2,
  async load() {
    queue = await get(`/api/queue?limit=250&${hideNsfw()}`);
  },
  toolbar: () => `
    ${toolButton("page-refresh", "refresh", "Refresh")}<i></i>
    ${toolButton("queue-remove-picked", "close", "Remove selected", pickedQueue().length ? "" : "disabled")}
    <span class="sp"></span>${nsfwButton()}`,
  body() {
    if (!queue) return '<p class="sub">Loading…</p>';
    const list = queueList();
    if (!list.length) return empty("The queue is empty", `New chapters appear here while they download.${hiddenNote()}`);
    const all = list.every((chapter) => queuePicked.has(chapter.id));
    const total = queue.releases.length + queue.downloading_count + queue.pending_count;
    return `${queue.spaced_sites.map(spacedNote).join("")}<div class="tw"><table class="t"><thead><tr><th>${checkbox("queue-pick", "all", all, "Select all")}</th><th scope="col" class="name">Series</th><th scope="col">Chapter</th><th scope="col" class="wide">Source</th><th scope="col">Status</th><th scope="col" class="wide pages">Progress</th><th><span class="sr">Actions</span></th></tr></thead><tbody>${list.map((item) => (item.release ? releaseRow(item) : queueRow(item))).join("")}</tbody></table></div>
      ${total > list.length ? `<p class="sub">Showing the first ${list.length} of ${total.toLocaleString("en-US")}.</p>` : ""}`;
  },
  leave: () => queuePicked.clear(),
};

function spacedNote({ site, bulk, paused, count, next, last }) {
  const name = esc(siteName(`https://${site}`) || site);
  const waiting = count === 1 ? `1 chapter is waiting. It starts in ${next}.` : `${count.toLocaleString("en-US")} chapters are waiting. The next one starts in ${next}${next === last ? "" : `, and the last in about ${last}`}.`;
  return `<div class="alert note" data-key="site-${esc(site)}-${bulk}">${icon("history", { size: 20 })}<div><strong>${name} downloads are ${paused ? "paused" : "spaced out"}</strong><p>${paused ? "The site refused too many requests. " : ""}${waiting}</p></div><a class="btn" href="#/settings">Change</a></div>`;
}

const RELEASE_STATES = { downloading: ["Downloading", "purple"], importing: ["Importing", "purple"], needs_you: ["Needs you", "amber"], failed: ["Failed", "red"] };

function releaseRow(item) {
  const [status, color] = RELEASE_STATES[item.state];
  const action = { needs_you: ["release-choose", "Choose chapters"], failed: ["release-retry", "Try again"] }[item.state];
  const button = (className) => (action ? `<button class="${className}" type="button" data-click="${action[0]}" data-id="${item.release}">${action[1]}</button>` : "");
  const note = item.note || "Starting";
  return `<tr data-key="${item.id}"><td>${checkbox("queue-pick", item.id, queuePicked.has(item.id), `Select ${item.series_title} ${item.label}`)}</td>
    <th scope="row"><a href="${seriesLink(item.series_id)}">${esc(item.series_title)}</a><span class="why phone${item.state === "failed" ? "" : " calm"}">${esc(note)}</span>${button("linkish phone")}</th><td class="key" title="${esc(item.title)}">${esc(item.label)}<span class="under">${esc(item.count)}</span></td><td class="wide n">${esc(item.client)}<span class="under">${esc(item.indexer)}</span></td>
    <td>${pill(status, color)}</td>
    <td class="wide">${action ? `<div class="needs"><span class="n">${esc(note)}</span>${button("btn")}</div>` : `<div class="meter long">${progressBar(item.progress, 1, "purple")}<span class="n">${esc(note)}</span></div>`}</td>
    <td class="act">${item.state === "importing" ? "" : rowButton("queue-remove", item.id, "close", "Remove from queue")}</td></tr>`;
}

function queueRow(chapter) {
  const name = chapterName(chapter);
  const active = chapter.status === "downloading";
  const label = chapter.removing ? "Removing" : active ? "Downloading" : "Queued";
  const progress = active && chapter.pages_total ? `${chapter.pages_done} of ${chapter.pages_total} pages` : active ? "Starting" : chapter.wait || "Waiting";
  return `<tr data-key="${chapter.id}"><td>${checkbox("queue-pick", chapter.id, queuePicked.has(chapter.id), `Select ${chapter.series_title} ${name}`)}</td>
    <th scope="row"><a href="${seriesLink(chapter.series_id)}">${esc(chapter.series_title)}</a>${active ? `<span class="why phone calm">${progress}</span>` : ""}</th><td class="key">${esc(name)}</td><td class="wide n">${esc(siteName(`https://${chapter.download_site}`))}</td>
    <td>${pill(label, active ? "purple" : "mute")}</td>
    <td class="wide"><div class="meter">${progressBar(chapter.pages_done || 0, chapter.pages_total || 1, "purple")}<span class="n">${progress}</span></div></td>
    <td class="act">${chapter.removing ? "" : rowButton("queue-remove", chapter.id, "close", "Remove from queue")}</td></tr>`;
}

async function removeFromQueue(picked) {
  const releases = queueList().filter((item) => item.release && picked.includes(item.id));
  if (releases.length && !(await discardReleases(releases.map((item) => ({ id: item.release, title: item.title }))))) return;
  const ids = picked.filter((id) => id > 0);
  if (ids.length) await post("/api/queue/remove", { chapter_ids: ids });
  queuePicked.clear();
  if (ids.length) notify(`Removed ${plural(ids.length, "chapter")} from the queue. ${ids.length === 1 ? "It stays" : "They stay"} in Wanted.`);
  await refresh();
}

on("click", {
  "queue-remove": (button) => removeFromQueue([Number(button.dataset.id)]),
  "queue-remove-picked": () => removeFromQueue(pickedQueue()),
  "page-refresh": () => refresh(),
});

on("change", { "queue-pick": toggle(queuePicked, () => queueList().map((chapter) => chapter.id)) });

// ---------- history ----------

const HISTORY_FILTERS = [
  ["main", "Main events"],
  ["downloads", "Downloads"],
  ["errors", "Problems"],
  ["folders", "Folder changes"],
  ["all", "Everything"],
];
const HISTORY_PAGE = 100;

let events = null;
let eventsFor = "";
let hasOlder = false;
let historyFilter = remembered("history-filter", "main");

const historyKey = () => `${currentParameter()}:${historyFilter}:${hideNsfw()}`;

function historyQuery(more = {}) {
  const query = new URLSearchParams({ limit: HISTORY_PAGE, kind: historyFilter, ...more });
  if (currentParameter()) query.set("series_id", currentParameter());
  // The history of one series was asked for by name, so nothing is left out there.
  return `/api/events?${query}${currentParameter() ? "" : `&${hideNsfw()}`}`;
}

export const historyPage = {
  title: () => {
    const series = currentParameter() && findSeries(currentParameter());
    return series ? `History: ${series.title}` : "History";
  },
  async load() {
    const key = historyKey();
    const latest = (await get(historyQuery())).events;
    if (key !== historyKey()) return;
    if (eventsFor !== key || !events) {
      events = latest;
      hasOlder = latest.length === HISTORY_PAGE;
      eventsFor = key;
    } else {
      // Keep the older pages the person already opened.
      const known = new Set(latest.map((event) => event.id));
      events = [...latest, ...events.filter((event) => !known.has(event.id))];
    }
  },
  toolbar: () => `
    ${toolButton("page-refresh", "refresh", "Refresh")}
    ${currentParameter() ? `<a class="b" href="#/history">${icon("close")}<span>All series</span></a>` : ""}
    <span class="sp"></span>
    ${currentParameter() ? "" : nsfwButton()}
    <label>${icon("filter")}<select aria-label="Filter" data-change="history-filter">${options(HISTORY_FILTERS, historyFilter)}</select></label>`,
  body() {
    if (!events || eventsFor !== historyKey()) return '<p class="sub">Loading…</p>';
    const heading = currentParameter() ? `<h1 class="h">${esc(this.title())}</h1>` : "";
    if (!events.length) return heading + empty("Nothing here yet", `Downloads and problems are listed as they happen.${currentParameter() ? "" : hiddenNote()}`);
    const rows = events
      .map((event) => {
        const { label, detail, iconName, color } = describe(event);
        return `<tr data-key="${event.id}"><td style="color:var(--${color})">${icon(iconName, { size: 17 })}</td>
          <th scope="row">${event.series_id ? `<a href="${seriesLink(event.series_id)}">${esc(event.series_title)}</a>` : ABOUT_FOLDERS.test(event.message) ? "Library folders" : "Sakurarr"}<span class="why phone calm">${esc(detail ? `${label}: ${detail}` : label)}</span></th>
          <td class="key">${event.chapter_key ? esc(chapterName({ chapter_key: event.chapter_key, display_title: event.chapter_title })) : ""}</td>
          <td class="wide">${esc(label)}${detail ? `<span class="more">${esc(detail)}</span>` : ""}</td><td class="n when">${esc(dateTime(event.created_at))}</td></tr>`;
      })
      .join("");
    return `${heading}<div class="tw"><table class="t"><thead><tr><th></th><th scope="col" class="name">Series</th><th scope="col">Chapter</th><th scope="col" class="wide">Event</th><th scope="col">Date</th></tr></thead><tbody>${rows}</tbody></table></div>
      ${hasOlder ? '<div class="row"><button class="btn" type="button" data-click="history-older">Show older</button></div>' : ""}`;
  },
};

// What a check of the library folders can find, with an icon and color for each.
const FOLDER_CHANGES = [
  [/^New folder found|new folders found/, "folder", "amber"],
  [/^Linked .+ files?/, "link", "green"],
  [/^Imported \//, "folder", "green"],
  [/renamed\. /, "file", "blue"],
  [/ gone: /, "warn", "red"],
  [/not linked to a chapter\.$/, "file", "amber"],
];
const ABOUT_FOLDERS = /^New folder|new folders found|could not be read\. The drive/;

function describe(event) {
  const text = String(event.message || "");
  const rest = (prefix) => text.replace(prefix, "").trim();
  const color = event.level === "error" ? "red" : event.level === "warning" ? "amber" : "mute";
  const iconName = color === "mute" ? "system" : "warn";
  if (text.startsWith("Packaged")) return { label: "Downloaded", detail: "", iconName: "download", color: "green" };
  if (text.startsWith("Downloading")) return { label: "Download started", detail: "", iconName: "download", color: "purple" };
  if (text.startsWith("Download failed")) return { label: "Download failed", detail: rest(`Download failed for ${event.chapter_title}:`), iconName, color };
  if (text.startsWith("Check failed")) return { label: "Check failed", detail: rest("Check failed:"), iconName, color };
  if (text.startsWith("Discovered")) return { label: "Found chapters", detail: rest("Discovered"), iconName: "search", color: "blue" };
  const folderChange = FOLDER_CHANGES.find(([pattern]) => pattern.test(text));
  if (folderChange) return { label: text, detail: "", iconName: folderChange[1], color: folderChange[2] };
  if (text.startsWith("Removed") && !text.includes("from the list")) return { label: "Removed from queue", detail: "", iconName: "close", color };
  return { label: text, detail: "", iconName, color };
}

on("change", {
  "history-filter": async (element) => {
    historyFilter = element.value;
    remember("history-filter", historyFilter);
    render();
    await refresh();
  },
});

on("click", {
  "history-older": async (button) => {
    const key = historyKey();
    button.disabled = true;
    const older = (await get(historyQuery({ before_id: events.at(-1).id }))).events;
    if (key !== historyKey()) return;
    events = [...events, ...older];
    hasOlder = older.length === HISTORY_PAGE;
    render();
    button.disabled = false;
  },
});

// Starts the app: menu, addresses, library search and the regular refresh.

import { findCovers, titleKey, whenCoverFound } from "./art.js";
import { esc, get, icon, notify, on, popover, run, state, update } from "./core.js";
import { addPage } from "./add.js";
import { historyPage, queuePage, wantedPage } from "./activity.js";
import { importPage } from "./import.js";
import { libraryPage, setLibrarySearch, visibleSeries } from "./library.js";
import { currentPose, hasRail, onPoseChange } from "./pose.js";
import { seriesPage } from "./series.js";
import { applyTheme, settingsPage, systemPage } from "./settings.js";
import { hideNsfw, isHidden, seriesLink } from "./shared.js";

const PAGES = {
  "": libraryPage,
  series: seriesPage,
  add: addPage,
  import: importPage,
  wanted: wantedPage,
  queue: queuePage,
  history: historyPage,
  settings: settingsPage,
  system: systemPage,
};
const REFRESH_SECONDS = 5;
const REFRESH_LIMIT_SECONDS = 30;
// The version these files belong to, from their own address: /static/v/<version>/js/main.js.
const OWN_VERSION = decodeURIComponent(import.meta.url.match(/\/static\/v\/([^/]+)\//)?.[1] || "");

const areas = Object.fromEntries(["nav", "pane", "content", "toolbar", "body", "footer", "suggestions", "rail", "tabs"].map((id) => [id, document.getElementById(id)]));
const searchBox = document.getElementById("search");
const accountMenu = document.getElementById("account");

let started = false;
let drawnPage = null;
let refreshing = null;
let timer;

function route() {
  const [name = "", ...rest] = location.hash.replace(/^#\/?/, "").split("/");
  const known = name in PAGES;
  let parameter = rest.join("/");
  try {
    parameter = decodeURIComponent(parameter);
  } catch {
    // A stray % in the address is not worth an error.
  }
  return { name: known ? name : "", parameter: known ? parameter : "" };
}

// An open iPhone Duo shows the library on the left of the fold and one series on the right.
export const isSplit = () => currentPose() === "open" && ["", "series"].includes(route().name) && state.series.some((series) => route().name === "series" || !isHidden(series));

let lastSeries = 0;

// The series beside the library: the one in the address, the last one opened, or the first in the list.
export function splitSeries() {
  if (!isSplit()) return 0;
  const { name, parameter } = route();
  if (name === "series") return Number(parameter);
  const shown = state.series.filter((series) => !isHidden(series));
  return shown.some((series) => series.id === lastSeries) ? lastSeries : (visibleSeries()[0] || shown[0]).id;
}

export const currentParameter = () => (isSplit() ? String(splitSeries()) : route().parameter);

const currentPage = () => (isSplit() ? seriesPage : PAGES[route().name]);

// ---------- drawing ----------

export function render() {
  if (!started) return;
  const page = currentPage();
  const title = typeof page.title === "function" ? page.title() : page.title;
  document.title = `${title} - Sakurarr`;
  update(areas.nav, menu());
  const split = isSplit();
  document.body.classList.toggle("split", split);
  document.body.classList.toggle("on-series", page === seriesPage && !split);
  areas.pane.hidden = !split;
  if (split) update(areas.pane, libraryPane());
  areas.rail.hidden = !hasRail();
  if (hasRail()) update(areas.rail, rail(page));
  areas.tabs.hidden = currentPose() !== "upright";
  if (!areas.tabs.hidden) update(areas.tabs, tabs(true));
  const toolbar = (!hasRail() && page.toolbar?.()) || "";
  areas.toolbar.hidden = !toolbar;
  update(areas.toolbar, toolbar);
  const footer = page.footer?.() || "";
  areas.footer.hidden = !footer;
  update(areas.footer, footer);
  if (page.once && drawnPage === page) return;
  drawnPage = page;
  const body = page.body();
  update(areas.body, page.bare ? body : `<div class="bd">${body}</div>`);
}

const countBadge = (count, color, words) => (count ? `<span class="bdg ${color}" title="${words}">${count.toLocaleString("en-US")}</span>` : "");
const wantedBadge = () => countBadge(state.status.wanted, "red", "Missing chapters");
const queueBadge = () => countBadge(state.status.queue, "purple", "Chapters in the queue");
const foundBadge = () => countBadge(state.status.found, "amber", "Folders not in your library");
const healthBadge = () => countBadge(state.status.health, state.status.health_level === "error" ? "red" : "amber", "Problems");

function menu() {
  const { name } = route();
  const link = (target, iconName, label, badge = "", child = false) =>
    `<a href="#/${target}" class="${child ? "c" : ""}${name === target ? " on" : ""}" ${name === target ? 'aria-current="page"' : ""}>${iconName ? icon(iconName) : ""}<span>${label}</span>${badge}</a>`;
  const inMedia = ["", "series", "add", "import"].includes(name);
  return `
    <span class="g">Media</span>
    ${link("", "series", "Series", inMedia ? "" : foundBadge())}
    ${inMedia ? link("add", "", "Add new", "", true) + link("import", "", "Library import", foundBadge(), true) : ""}
    ${link("wanted", "warn", "Wanted", wantedBadge())}
    <span class="g">Activity</span>
    ${link("queue", "download", "Queue", queueBadge())}
    ${link("history", "history", "History")}
    <hr />
    ${link("settings", "settings", "Settings")}
    ${link("system", "system", "System", healthBadge())}
    ${state.status.version ? `<p class="version">Version ${esc(state.status.version)}</p>` : ""}`;
}

// ---------- iPhone Duo ----------

function libraryPane() {
  const footer = libraryPage.footer();
  return `<div class="tb">${libraryPage.paneToolbar()}</div><div class="bd">${libraryPage.body()}</div>${footer ? `<div class="tb foot">${footer}</div>` : ""}`;
}

// Page actions at the top and pages at the bottom, as icons.
function rail(page) {
  const { main, more } = page.rail?.(currentPose() === "sideways") || { main: page.toolbar?.() || "", more: "" };
  return `<div class="acts${page.rail ? "" : " scrolls"}">${main}${more ? popover("more", "More actions", more) : ""}</div><div class="acts">${tabs(false)}</div>`;
}

function tabs(withHistory) {
  const { name } = route();
  const tab = (target, iconName, label, badge = "", names = [target]) =>
    `<a class="b${names.includes(name) ? " on" : ""}" href="#/${target}" ${names.includes(name) ? 'aria-current="page"' : ""}>${icon(iconName, { size: 22 })}<span>${label}</span>${badge}</a>`;
  const history = tab("history", "history", "History");
  const rest = `${withHistory ? "" : history}<hr />${tab("import", "folder", "Library import", foundBadge())}${tab("settings", "settings", "Settings")}${tab("system", "system", "System", healthBadge())}`;
  const logOut = state.status.login_enabled
    ? `<form method="post" action="/logout"><button type="submit">${icon("logout", { size: 22 })}<span>Log out</span></button></form>`
    : "";
  const elsewhere = ["settings", "system", ...(withHistory ? [] : ["history"])].includes(name);
  return `
    ${tab("", "series", "Series", "", ["", "series", "add", "import"])}
    ${tab("wanted", "warn", "Wanted", wantedBadge())}
    ${tab("queue", "download", "Queue", queueBadge())}
    ${withHistory ? history : ""}
    ${popover("menu", "All pages", `${tab("", "series", "Series")}${tab("wanted", "warn", "Wanted", wantedBadge())}${tab("queue", "download", "Queue", queueBadge())}${rest}${logOut}`, `up${elsewhere ? " on" : ""}`)}`;
}

// ---------- refreshing ----------

export async function refresh() {
  // Work that finishes during a refresh needs a new one, not the old answer.
  if (refreshing) await refreshing.catch(() => {});
  refreshing ||= withinLimit(loadEverything()).finally(() => {
    refreshing = null;
  });
  return refreshing;
}

// A request can go unanswered, for example when the server restarts or a tablet sleeps.
// Without a limit the page would wait for it forever, and never notice an update.
function withinLimit(work) {
  let limit;
  const tooLong = new Promise((_, reject) => {
    limit = setTimeout(() => reject(new Error("Sakurarr did not answer in time.")), REFRESH_LIMIT_SECONDS * 1000);
  });
  return Promise.race([work, tooLong]).finally(() => clearTimeout(limit));
}

// At most once a minute, so a page that stays old cannot reload over and over.
function mayReload() {
  const key = "sakurarr-reloaded-at";
  try {
    if (Date.now() - Number(sessionStorage.getItem(key)) < 60_000) return false;
    sessionStorage.setItem(key, Date.now());
    return true;
  } catch {
    return false;
  }
}

async function loadEverything() {
  const [status, { series }] = await Promise.all([get(`/api/status?${hideNsfw()}`), get("/api/series")]);
  // The app was updated while this page was open, or the browser reopened an old copy of it.
  if ((OWN_VERSION || state.status.version || status.version) !== status.version && mayReload()) return void location.reload();
  state.status = status;
  state.series = series;
  accountMenu.hidden = !status.login_enabled;
  const page = currentPage();
  await page.load?.();
  if (page === currentPage()) render();
  findCovers();
}

function scheduleRefresh() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    if (!document.hidden) {
      try {
        await refresh();
        document.body.classList.remove("offline");
      } catch (error) {
        console.warn(error);
        document.body.classList.add("offline");
      }
    }
    scheduleRefresh();
  }, (currentPage().refreshSeconds || REFRESH_SECONDS) * 1000);
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && started) void refresh().catch(console.warn);
});

// ---------- moving around ----------

let shown = null;

async function navigate() {
  const page = currentPage();
  const address = location.hash;
  document.querySelectorAll("dialog[open]").forEach((dialog) => dialog.close());
  closeMenu();
  closeSuggestions();
  if (shown && shown.page !== page) shown.page.leave?.();
  if (shown?.address !== address) {
    window.scrollTo(0, 0);
    areas.content.scrollTop = 0;
  }
  if (route().name === "series") lastSeries = Number(route().parameter);
  shown = { page, address };
  drawnPage = null;
  areas.body.lastMarkup = null;
  areas.body.replaceChildren();
  if (page !== libraryPage && !isSplit() && searchBox.value) {
    searchBox.value = "";
    setLibrarySearch("");
  }
  page.enter?.();
  render();
  page.ready?.();
  scheduleRefresh();
  await refresh();
}

window.addEventListener("hashchange", () => void run(navigate));

// Opening, closing or turning the phone keeps the page, open dialogs and the place in the list.
const scrolled = () => {
  if (!isSplit()) return document.scrollingElement;
  return route().name === "series" ? areas.content : areas.pane;
};
let lastScroll = 0;
document.addEventListener("scroll", () => (lastScroll = scrolled().scrollTop), { capture: true, passive: true });

onPoseChange(() => {
  if (!started) return;
  const place = lastScroll;
  document.querySelectorAll("details.pop[open]").forEach((menu) => (menu.open = false));
  render();
  scrolled().scrollTop = place;
  void refresh().catch(console.warn);
});

// ---------- phone menu ----------

const menuButton = document.getElementById("menuButton");

function openMenu() {
  document.body.classList.add("menu-open");
  menuButton.setAttribute("aria-expanded", "true");
}

function closeMenu() {
  document.body.classList.remove("menu-open");
  menuButton.setAttribute("aria-expanded", "false");
}

on("click", {
  menu: () => (document.body.classList.contains("menu-open") ? closeMenu() : openMenu()),
  "menu-close": closeMenu,
});

areas.nav.addEventListener("click", (event) => {
  if (event.target.closest("a")) closeMenu();
});

// ---------- library search ----------

function closeSuggestions() {
  areas.suggestions.hidden = true;
}

function showSuggestions() {
  const text = searchBox.value.trim();
  if (route().name === "" || isSplit() || !text) return closeSuggestions();
  const found = state.series.filter((series) => !isHidden(series) && titleKey(series.title).includes(titleKey(text))).slice(0, 7);
  areas.suggestions.innerHTML = `${found.map((series) => `<a href="${seriesLink(series.id)}">${esc(series.title)}</a>`).join("")}<a class="more" href="#/add/${encodeURIComponent(text)}">${icon("search", { size: 16 })}Search the sites for “${esc(text)}”</a>`;
  areas.suggestions.hidden = false;
}

on("input", {
  "library-search": () => {
    setLibrarySearch(searchBox.value);
    if (route().name === "" || isSplit()) render();
    showSuggestions();
  },
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeSuggestions();
    closeMenu();
    accountMenu.open = false;
    document.querySelectorAll("details.pop[open]").forEach((menu) => (menu.open = false));
  }
  const typing = event.target.closest?.("input, textarea, select, dialog");
  if (event.key === "/" && !typing) {
    event.preventDefault();
    searchBox.focus();
  }
  if (event.target === searchBox && event.key === "Enter") areas.suggestions.querySelector("a")?.click();
  if (event.target.closest?.(".hs") && (event.key === "ArrowDown" || event.key === "ArrowUp") && !areas.suggestions.hidden) {
    event.preventDefault();
    const stops = [searchBox, ...areas.suggestions.querySelectorAll("a")];
    const next = stops.indexOf(document.activeElement) + (event.key === "ArrowDown" ? 1 : -1);
    stops.at(next % stops.length).focus();
  }
});

document.addEventListener("click", (event) => {
  if (!event.target.closest(".hs")) closeSuggestions();
  if (!event.target.closest("#account")) accountMenu.open = false;
  for (const menu of document.querySelectorAll("details.pop[open]")) {
    if (!menu.contains(event.target) || event.target.closest(".menu a, .menu button")) menu.open = false;
  }
});

// ---------- start ----------

async function start() {
  applyTheme();
  whenCoverFound(render);
  [state.meta, state.settings] = await Promise.all([get("/api/meta"), get("/api/settings")]);
  ({ series: state.series } = await get("/api/series"));
  started = true;
  await navigate();
}

start().catch((error) => {
  console.error(error);
  areas.body.innerHTML = `<div class="bd"><div class="empty"><h2>Sakurarr did not load</h2><p>${esc(error.message)}</p><button class="btn p" type="button" data-click="reload">Try again</button></div></div>`;
  notify(error.message, "error");
});

on("click", { reload: () => location.reload() });

// Shows a clear page when the server cannot be reached. Browsers offer this only over HTTPS.
navigator.serviceWorker?.register("/sw.js").catch(console.warn);

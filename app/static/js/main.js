// Starts the app: menu, addresses, library search and the regular refresh.

import { findCovers, titleKey, whenCoverFound } from "./art.js";
import { esc, get, icon, notify, on, run, state, update } from "./core.js";
import { addPage } from "./add.js";
import { historyPage, queuePage, wantedPage } from "./activity.js";
import { importPage } from "./import.js";
import { libraryPage, setLibrarySearch } from "./library.js";
import { seriesPage } from "./series.js";
import { applyTheme, settingsPage, systemPage } from "./settings.js";
import { seriesLink } from "./shared.js";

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

const areas = Object.fromEntries(["nav", "toolbar", "body", "footer", "suggestions"].map((id) => [id, document.getElementById(id)]));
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

export const currentParameter = () => route().parameter;

const currentPage = () => PAGES[route().name];

// ---------- drawing ----------

export function render() {
  if (!started) return;
  const page = currentPage();
  const title = typeof page.title === "function" ? page.title() : page.title;
  document.title = `${title} - Sakurarr`;
  update(areas.nav, menu());
  const toolbar = page.toolbar?.() || "";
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

function menu() {
  const { name } = route();
  const { wanted, queue, health, health_level: level } = state.status;
  const link = (target, iconName, label, badge = "", child = false) =>
    `<a href="#/${target}" class="${child ? "c" : ""}${name === target ? " on" : ""}" ${name === target ? 'aria-current="page"' : ""}>${iconName ? icon(iconName) : ""}<span>${label}</span>${badge}</a>`;
  const badge = (count, color, words) => (count ? `<span class="bdg ${color}" title="${words}">${count.toLocaleString("en-US")}</span>` : "");
  const inMedia = ["", "series", "add", "import"].includes(name);
  return `
    <span class="g">Media</span>
    ${link("", "series", "Series")}
    ${inMedia ? link("add", "", "Add new", "", true) + link("import", "", "Library import", "", true) : ""}
    ${link("wanted", "warn", "Wanted", badge(wanted, "red", "Missing chapters"))}
    <span class="g">Activity</span>
    ${link("queue", "download", "Queue", badge(queue, "purple", "Chapters in the queue"))}
    ${link("history", "history", "History")}
    <hr />
    ${link("settings", "settings", "Settings")}
    ${link("system", "system", "System", badge(health, level === "error" ? "red" : "amber", "Problems"))}`;
}

// ---------- refreshing ----------

export async function refresh() {
  // Work that finishes during a refresh needs a new one, not the old answer.
  if (refreshing) await refreshing.catch(() => {});
  refreshing ||= loadEverything().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function loadEverything() {
  const [status, { series }] = await Promise.all([get("/api/status"), get("/api/series")]);
  if (state.status.version && state.status.version !== status.version) {
    // The app was updated while this page was open.
    location.reload();
    return;
  }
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
  if (shown?.address !== address) window.scrollTo(0, 0);
  shown = { page, address };
  drawnPage = null;
  areas.body.lastMarkup = null;
  areas.body.replaceChildren();
  if (page !== libraryPage && searchBox.value) {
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
  if (route().name === "" || !text) return closeSuggestions();
  const found = state.series.filter((series) => titleKey(series.title).includes(titleKey(text))).slice(0, 7);
  areas.suggestions.innerHTML = `${found.map((series) => `<a href="${seriesLink(series.id)}">${esc(series.title)}</a>`).join("")}<a class="more" href="#/add/${encodeURIComponent(text)}">${icon("search", { size: 16 })}Search the sites for “${esc(text)}”</a>`;
  areas.suggestions.hidden = false;
}

on("input", {
  "library-search": () => {
    setLibrarySearch(searchBox.value);
    if (route().name === "") render();
    showSuggestions();
  },
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeSuggestions();
    closeMenu();
    accountMenu.open = false;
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

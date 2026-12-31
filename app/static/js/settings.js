// Settings on one page, and System: health, tasks, backup and about.

import { busy, confirmAction, dateTime, esc, field, get, icon, notify, on, openDialog, options, plural, post, remember, remembered, request, state, toolButton } from "./core.js";
import { namingField, namingPreview } from "./editor.js";
import { setLibraryView } from "./library.js";
import { seriesLink } from "./shared.js";
import { serviceFields, serviceValues, showSavedServices } from "./services.js";
import { refresh, render } from "./main.js";

const section = (title, text, body) => `<section class="cd pad"><h2 class="h">${title}</h2>${text ? `<p class="sub">${text}</p>` : ""}${body}</section>`;

const FOLDER_CHOICES = ["folder_check", "new_folder_action", "missing_file_action", "new_file_action"];
const folderChoice = (label, name, choices, hint) => field(label, `<select name="${name}">${options(choices, state.settings[name])}</select>`, hint);

const GAP_CHOICES = [["5", "5 minutes"], ["15", "15 minutes"], ["30", "30 minutes"], ["60", "1 hour"]];
const paceHint = (isOn, gap) =>
  isOn
    ? `Starts after 15 chapters from one site in 24 hours. 100 more chapters take about ${Math.round((gap * 100) / 60)} hours. A bulk source you chose for a series runs at full speed, except Atsumaru.`
    : "Atsumaru is always spaced out, because it refuses large requests.";

function updatePace(form) {
  const gap = form.elements.download_gap_minutes;
  gap.disabled = !form.elements.rate_limited_downloads.checked;
  form.querySelector("[data-pace-hint]").textContent = paceHint(!gap.disabled, gap.value);
}

function drawHiddenFolders(paths) {
  const area = document.getElementById("hiddenFolders");
  if (!area) return;
  area.innerHTML = paths.length
    ? `<h3 class="h">Hidden folders</h3><p class="sub">These are left out of Library import.</p><table class="t"><tbody>${paths.map((path) => `<tr><th scope="row">${esc(path)}</th><td class="act"><button class="btn" type="button" data-click="show-folder" data-path="${esc(path)}">Show again</button></td></tr>`).join("")}</tbody></table>`
    : "";
}

export const settingsPage = {
  title: "Settings",
  // The rest of the page is drawn once, but folders may have been hidden since.
  async ready() {
    drawHiddenFolders((await get("/api/settings")).hidden_folders);
  },
  toolbar: () => `<button type="submit" form="settingsForm">${icon("check")}<span>Save changes</span></button>`,
  // Drawn once per visit, so the regular refresh never clears what is being typed.
  once: true,
  body() {
    const saved = state.settings;
    return `<form id="settingsForm" class="narrow stack" data-submit="save-settings">
      ${section("Media management", "Where files go and what they are called.", `<div class="two">
        ${namingField("default_naming_format", saved.default_naming_format, "{ChapterFullTitle}", `<small>Example: <span data-preview>${esc(namingPreview(saved.default_naming_format))}</span></small>`)}
        ${field("Root folders", `<input value="${esc((saved.library_roots || []).join(", "))}" readonly />`, "Set in Docker with LIBRARY_DIRS.")}</div>`)}
      ${section("Library folders", `Sakurarr looks through ${esc((saved.library_roots || []).join(" and "))} for files you add, rename or remove yourself.`, `<div class="two even">
        ${folderChoice("Check the folders", "folder_check", [["6h", "Every 6 hours"], ["hourly", "Every hour"], ["daily", "Once a day"], ["manual", "Only when I ask"]], "Only file names are compared, so a check is quick. New files are opened once.")}
        ${folderChoice("When a new series folder appears", "new_folder_action", [["list", "List it in Library import"], ["import", "Import it if the match is certain"]], "Uncertain matches always wait for you.")}
        ${folderChoice("When a chapter’s file is gone", "missing_file_action", [["missing", "List it as missing"], ["unmonitor", "Stop monitoring the chapter"]], "It is never downloaded again without asking.")}
        ${folderChoice("When a new file appears in a series", "new_file_action", [["link", "Link it to its chapter"], ["list", "List it, and let me choose"]], "Works with any file name that has a clear chapter number. Files named with the series’ naming format are always linked.")}</div>
        <label class="ckb"><input type="checkbox" name="show_found_count" ${saved.show_found_count === "no" ? "" : "checked"} />Show the number of new folders in the menu</label>
        <div id="hiddenFolders"></div>`)}
      ${section("Sources and metadata", `${state.meta.supported_source_count} sites are supported.`, `<div class="two">
        ${field("Default metadata", `<select name="default_metadata_provider">${options((state.meta.metadata_providers || []).map((item) => [item.id, item.name]), saved.default_metadata_provider)}</select>`, "Names, covers and Ongoing or Ended.")}
        ${field("Daily check (Eastern time)", `<input name="global_scan_time" type="time" required value="${esc(saved.global_scan_time)}" />`)}</div>
        <button class="btn" type="button" data-click="show-sites">View supported sites</button>`)}
      ${section("Downloads", "", `<label class="ckb"><input type="checkbox" name="rate_limited_downloads" data-change="toggle-pace" ${saved.rate_limited_downloads === "yes" ? "checked" : ""} />Rate-limited downloads</label>
        <p class="sub">Some sites block you for a while when you download too many chapters at once. With this on, Sakurarr spaces out large requests to help prevent that. They take longer, but a few new chapters at a time still download right away.</p>
        <div class="two">${field("Time between chapters", `<select name="download_gap_minutes" data-change="pace-hint" ${saved.rate_limited_downloads === "yes" ? "" : "disabled"}>${options(GAP_CHOICES, saved.download_gap_minutes)}</select>`, `<span data-pace-hint>${paceHint(saved.rate_limited_downloads === "yes", saved.download_gap_minutes)}</span>`)}</div>`)}
      ${section("Torrents and Usenet", "Prowlarr finds the releases. qBittorrent and SABnzbd download them. Leave an address empty to go without it.", serviceFields())}
      ${section("Connect", "Adds a “Read in” button to every series.", `<div class="two">
        ${field("Kavita address", `<input name="kavita_url" type="url" maxlength="600" value="${esc(saved.kavita_url)}" placeholder="https://" />`)}
        ${field("Komga address", `<input name="komga_url" type="url" maxlength="600" value="${esc(saved.komga_url)}" placeholder="https://" />`)}</div>
        <p class="sub">{series} in an address becomes the series title, for example in a search link.</p>`)}
      ${section("Interface", "Saved in this browser and applied right away.", `<div class="two">
        ${field("Theme", `<select data-change="set-theme">${options([["dark", "Dark"], ["light", "Light"], ["system", "Match system"]], remembered("theme-v1", "dark"))}</select>`)}
        ${field("Open the library as", `<select data-change="set-view">${options([["posters", "Posters"], ["table", "Table"]], remembered("library-view", "posters"))}</select>`)}</div>`)}
    </form>`;
  },
};

export function applyTheme() {
  const choice = remembered("theme-v1", "dark");
  const dark = choice === "system" ? matchMedia("(prefers-color-scheme: dark)").matches : choice !== "light";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);

on("change", {
  "toggle-pace": (element) => updatePace(element.form),
  "pace-hint": (element) => updatePace(element.form),
  "set-theme": (element) => {
    remember("theme-v1", element.value);
    applyTheme();
  },
  "set-view": (element) => setLibraryView(element.value),
});

on("submit", {
  "save-settings": async (form, event) => {
    const values = form.elements;
    if (!values.global_scan_time.value) throw new Error("Choose a time for the daily check.");
    state.settings = await busy(event.submitter, () =>
      post("/api/settings", {
        default_naming_format: values.default_naming_format.value.trim() || "{ChapterFullTitle}",
        default_metadata_provider: values.default_metadata_provider.value,
        global_scan_time: values.global_scan_time.value,
        kavita_url: values.kavita_url.value.trim(),
        komga_url: values.komga_url.value.trim(),
        ...Object.fromEntries(FOLDER_CHOICES.map((name) => [name, values[name].value])),
        show_found_count: values.show_found_count.checked ? "yes" : "no",
        rate_limited_downloads: values.rate_limited_downloads.checked ? "yes" : "no",
        download_gap_minutes: values.download_gap_minutes.value,
        ...serviceValues(form),
      }),
    );
    showSavedServices(form);
    notify("Settings saved.", "success");
  },
});

on("click", {
  "show-folder": async (button) => {
    await busy(button, () => post("/api/library/found/hide", { path: button.dataset.path, hidden: false }));
    drawHiddenFolders((await get("/api/settings")).hidden_folders);
  },
  "show-sites": () => {
    const sites = (state.meta.supported_sources || []).flatMap((group) => group.sites);
    sites.sort((left, right) => left.name.localeCompare(right.name));
    openDialog({
      title: `${sites.length} supported sites`,
      body: `<div class="sites">${sites.map((site) => `<a href="${esc(site.url)}" target="_blank" rel="noreferrer"><strong>${esc(site.name)}</strong><span>${esc(site.domain)}</span></a>`).join("")}</div>`,
    });
  },
});

// ---------- system ----------

let system = null;

export const systemPage = {
  title: "System",
  async load() {
    system = await get("/api/system");
  },
  body() {
    if (!system) return '<p class="sub">Loading…</p>';
    const files = state.series.reduce((sum, series) => sum + series.downloaded_count, 0);
    const scan = system.scan;
    return `<div class="narrow stack">
      ${section("Health", "", system.problems.length ? system.problems.map(healthRow).join("") : `<p class="good">${icon("check")}Everything looks fine.</p>`)}
      ${section("Tasks", "", `<table class="t"><thead><tr><th scope="col">Task</th><th scope="col">Last run</th><th scope="col">Next run</th><th></th></tr></thead><tbody><tr><th scope="row">Check for new chapters${scan ? `<span class="more">${scan.done} of ${scan.total} done${scan.title ? `, now ${esc(scan.title)}` : ""}</span>` : ""}</th><td class="n">${scan ? "Running" : esc(dateTime(system.last_scan_at)) || "Never"}</td><td class="n">${esc(dateTime(system.next_scan_at))}</td><td class="act"><button class="ib" type="button" data-click="scan-all" title="Run now" aria-label="Run now" ${scan ? "disabled" : ""}>${icon("refresh", { size: 17 })}</button></td></tr></tbody></table>`)}
      ${section("Backup", "Restoring replaces the whole library. The current one is saved first.", `<div class="row"><button class="btn" type="button" data-click="backup">Download backup</button><button class="btn" type="button" data-click="restore">Restore from file</button><input type="file" id="restoreFile" accept="application/json,.json" data-change="restore-file" hidden /></div>`)}
      ${section("About", "", `<table class="t about"><tbody>
        <tr><th scope="row">Version</th><td>${esc(system.version)}</td></tr>
        <tr><th scope="row">Library</th><td>${plural(state.series.length, "series", "series")}, ${plural(files, "file")}</td></tr>
        <tr><th scope="row">Library folders</th><td>${esc(system.library_roots.join(", "))}</td></tr>
        <tr><th scope="row">Data folder</th><td>${esc(system.data_dir)}</td></tr>
        <tr><th scope="row">Sign-in</th><td>${system.login_enabled ? "On" : "Off. Set AUTH_USERNAME and AUTH_PASSWORD in Docker to turn it on."}</td></tr>
        <tr><th scope="row">Source code</th><td><a href="https://github.com/DeepDaddyTTV/Sakurarr" target="_blank" rel="noreferrer">DeepDaddyTTV/Sakurarr</a></td></tr></tbody></table>`)}
    </div>`;
  },
};

function healthRow(problem) {
  return `<div class="health ${problem.level}">${icon("warn")}<div><strong>${esc(problem.title)}</strong><p>${esc(problem.detail)}</p></div>${problem.series_id ? `<a class="btn" href="${seriesLink(problem.series_id)}">Open</a>` : ""}</div>`;
}

on("click", {
  backup: (button) =>
    busy(button, async () => {
      const response = await request("/api/library/export");
      const name = /filename="?([^";]+)"?/i.exec(response.headers.get("Content-Disposition") || "")?.[1] || "sakurarr-library.json";
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    }),
  restore: () => document.getElementById("restoreFile").click(),
});

on("change", {
  "restore-file": async (input) => {
    const file = input.files[0];
    input.value = "";
    if (!file) return;
    let snapshot;
    try {
      snapshot = JSON.parse(await file.text());
    } catch {
      throw new Error("That file is not a Sakurarr backup.");
    }
    const answer = await confirmAction({
      title: "Replace the whole library?",
      body: `Series, chapters, history and settings are replaced with ${file.name}. The current library is saved in the data folder first. CBZ files are not touched.`,
      action: "Restore",
      danger: true,
    });
    if (!answer) return;
    notify("Restoring…");
    const { counts } = await post("/api/library/import", snapshot);
    state.settings = await get("/api/settings");
    notify(`Restored ${plural(counts.series, "series", "series")} and ${plural(counts.chapters, "chapter")}.`, "success");
    await refresh();
    render();
  },
});

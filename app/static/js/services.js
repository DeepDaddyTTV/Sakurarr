// The Torrents and Usenet part of Settings: Prowlarr, qBittorrent and SABnzbd.

import { busy, esc, field, icon, on, options, post, state } from "./core.js";

const SERVICES = [
  ["prowlarr", "Prowlarr", "http://prowlarr:9696", [["prowlarr_key", "API key"]]],
  ["qbittorrent", "qBittorrent", "http://qbittorrent:8080", [["qbittorrent_username", "Username"], ["qbittorrent_password", "Password"]]],
  ["sabnzbd", "SABnzbd", "http://sabnzbd:8080", [["sabnzbd_key", "API key"]]],
];
const CHOICES = ["release_after", "release_search", "release_most_gb"];
const SEARCH_MODES = [["never", "Never, only when I press Search releases"], ["backlogs", "For big backlogs, before the sites"], ["failed", "Only for chapters the sites cannot deliver"]];
const SEARCH_HINTS = {
  never: "Nothing is downloaded until you choose a release.",
  backlogs: "A big backlog is more than 5 missing chapters of a monitored series. The sites bring what a release does not have.",
  failed: "The sites go first. Sakurarr looks for a release once a chapter of a monitored series has failed there.",
};
const NAMES = SERVICES.flatMap(([id, , , others]) => [`${id}_url`, ...others.map(([name]) => name)]);

// A saved password or key is never sent back to the browser, so the field only says that there is one.
function valueField([name, label]) {
  const isSecret = `${name}_saved` in state.settings;
  const saved = state.settings[`${name}_saved`];
  const value = isSecret ? "" : state.settings[name] || "";
  return field(label, `<input name="${name}" type="${isSecret ? "password" : "text"}" maxlength="200" autocomplete="${isSecret ? "new-password" : "off"}" value="${esc(value)}" placeholder="${saved ? "Saved. Type to replace it" : ""}" />`);
}

export const serviceFields = () => `
  ${SERVICES.map(([id, title, example, others]) => `<div class="svc"><h3 class="h">${title}</h3>
    <div class="two ${others.length > 1 ? "three" : ""}">${field("Address", `<input name="${id}_url" type="text" inputmode="url" maxlength="600" autocomplete="off" value="${esc(state.settings[`${id}_url`] || "")}" placeholder="${example}" />`)}${others.map(valueField).join("")}</div><div data-told="${id}" role="status"></div></div>`).join("")}
  <div class="two">${field("Category", `<input value="${esc(state.settings.release_category)}" readonly />`, "Sakurarr only touches downloads in this category. It adds the category by itself.")}
    ${field("After importing a torrent", `<select name="release_after">${options([["keep", "Keep the torrent, so it goes on seeding"], ["remove", "Remove the torrent and its files"]], state.settings.release_after)}</select>`, "Usenet downloads are cleared once every file is imported.")}</div>
  <button class="btn" type="button" data-click="test-services">Test all</button>
  <div class="svc auto"><h3 class="h">Search by itself</h3><div class="two">${field("Search and download without asking", `<select name="release_search" data-change="release-search">${options(SEARCH_MODES, state.settings.release_search)}</select>`, `<span data-search-hint>${SEARCH_HINTS[state.settings.release_search]}</span>`)}
    ${field("Largest download", `<select name="release_most_gb">${options([["5", "5 GB"], ["10", "10 GB"], ["25", "25 GB"], ["none", "No limit"]], state.settings.release_most_gb)}</select>`, "Anything larger waits for you.")}</div>
    <p class="sub">Only a release that is certain is downloaded. The others are listed on the series page.</p></div>`;

export const serviceValues = (form) => Object.fromEntries([...NAMES, ...CHOICES].map((name) => [name, form.elements[name].value.trim()]));

// After saving, a typed password or key turns into "Saved" like the others.
export function showSavedServices(form) {
  for (const name of NAMES) {
    const input = form.elements[name];
    const isSecret = `${name}_saved` in state.settings;
    input.value = isSecret ? "" : state.settings[name] || "";
    if (isSecret) input.placeholder = state.settings[`${name}_saved`] ? "Saved. Type to replace it" : "";
  }
}

on("change", {
  "release-search": (element) => {
    element.form.querySelector("[data-search-hint]").textContent = SEARCH_HINTS[element.value];
  },
});

on("click", {
  "test-services": async (button) => {
    const values = Object.fromEntries(Object.entries(serviceValues(button.form)).filter(([name]) => !CHOICES.includes(name)));
    const areas = [...button.form.querySelectorAll("[data-told]")];
    for (const area of areas) area.innerHTML = "";
    const results = await busy(button, () => post("/api/settings/test-services", values));
    if (!Object.keys(results).length) throw new Error("Enter an address first.");
    for (const area of areas) {
      const result = results[area.dataset.told];
      if (result) area.innerHTML = `<small class="bulk-note ${result.ok ? "good" : "warn"}">${icon(result.ok ? "check" : "warn", { size: 16 })}<span>${esc(result.message)}</span></small>`;
    }
  },
});

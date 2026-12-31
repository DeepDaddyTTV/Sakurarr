// Add new: one search over every site, and one short form.

import { imageUrl } from "./art.js";
import { busy, empty, esc, field, get, icon, notify, on, openDialog, options, pill, post, remember, remembered, state } from "./core.js";
import { MONITOR_CHOICES, bulkOptions, chosenMatch, folderName, formFolder, joinFolder, matchField, namingField, rootField, showTranslators } from "./editor.js";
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
  const sites = [...new Set(item.sources.map((source) => source.site_name))];
  const chips = [item.type, publicationLabel({ publication_status: item.status }), sites.length > 1 ? `${sites.length} sources: ${sites.join(", ")}` : sites[0]];
  return `
    <article class="cd result">
      ${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" />` : `<span class="noart">${icon("book", { size: 26 })}</span>`}
      <div>
        <div class="head"><h2 class="h">${esc(item.title)}</h2>
          ${item.library_id ? `<a class="btn" href="${seriesLink(item.library_id)}">${icon("check", { size: 16 })}In library</a>` : `<button class="btn p" type="button" data-click="add-open" data-index="${index}">Add</button>`}</div>
        <div class="chips">${chips.filter(Boolean).map((chip) => pill(chip)).join("")}</div>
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
    }
  }
}

function defaultRoot(type) {
  const roots = state.settings.library_roots || [];
  const matching = roots.find((root) => type && root.toLowerCase().split(/[\\/]/).pop() === type.toLowerCase());
  const last = remembered("add-root", "");
  return matching || (roots.includes(last) ? last : roots[0] || "");
}

const backupsOf = (item, source) => item.sources.map((other) => other.url).filter((url) => url !== source).slice(0, 8);

on("change", {
  "add-source": (element) => {
    const menu = element.form.elements.bulk_source_url;
    if (menu) menu.innerHTML = bulkOptions(element.value, backupsOf(adding, element.value), menu.value);
    return showTranslators(element.form);
  },
});

function openAdd(item) {
  adding = item;
  const cover = imageUrl(item.cover_image_url);
  const root = defaultRoot(item.type);
  const several = item.sources.length > 1;
  const dialog = openDialog({
    title: item.title,
    name: "add-series",
    body: `
      <div class="add">
        ${cover ? `<img class="wide" src="${esc(cover)}" alt="" />` : ""}
        <div>
          ${rootField(root, `Saves to ${esc(joinFolder(root, folderName(item.title)))}`)}
          ${field("Monitor", `<select name="monitor">${options(MONITOR_CHOICES, remembered("add-monitor", "all"))}</select>`, "Which chapters to download, now and later.")}
          ${field("Source", `<select name="source_url" data-change="add-source">${options(item.sources.map((source) => [source.url, source.title === item.title ? source.site_name : `${source.site_name}: ${source.title}`]), item.sources[0].url)}</select>`, several ? "Decides the chapter list, and is used for new chapters. The others are kept as backups." : "")}
          ${several ? field("Bulk downloads from", `<select name="bulk_source_url">${bulkOptions(item.sources[0].url, backupsOf(item, item.sources[0].url), "")}</select>`, "Used when more than 5 chapters are waiting, such as the first download.") : ""}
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
  void showTranslators(dialog.querySelector("form"));
}

on("submit", {
  "add-search": (form) => search(form.elements.query.value),
  "add-series": async (form, event) => {
    const values = form.elements;
    const source = values.source_url.value;
    const { series } = await busy(event.submitter, () =>
      post("/api/series", {
        ...chosenMatch(),
        title: values.title.value.trim(),
        source_url: source,
        backup_source_urls: backupsOf(adding, source),
        bulk_source_url: values.bulk_source_url?.value || "",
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

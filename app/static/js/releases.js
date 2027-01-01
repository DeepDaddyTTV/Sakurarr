// Search releases on a series page, and choosing the chapters of a finished download.

import { busy, confirmAction, empty, esc, get, icon, notify, on, openDialog, options, plural, post, send, state } from "./core.js";
import { siteName } from "./shared.js";
import { refresh } from "./main.js";

// ---------- searching ----------

let search = null;

export function openReleases(series) {
  if (!state.settings.releases_ready) {
    openDialog({
      title: `Search releases: ${series.title}`,
      wide: false,
      body: "<p>Sakurarr can find torrents and Usenet releases through Prowlarr, and download them with qBittorrent or SABnzbd. Add Prowlarr and at least one of the two in Settings first.</p>",
      footer: `<span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Close</button><a class="btn p" href="#/settings" data-click="close-dialog">Open Settings</a>`,
    });
    return;
  }
  const source = siteName(series.source_url);
  const dialog = openDialog({
    title: `Search releases: ${series.title}`,
    name: "releases-search",
    body: `<div class="big-search">${icon("search")}<input name="query" value="${esc(series.title)}" maxlength="200" aria-label="Search" /><button class="btn p" type="submit">Search</button></div><div data-results role="status"></div>`,
    footer: `${series.local_only || !source ? "" : `<label class="ckb foot"><input type="checkbox" name="fill_rest" checked />Get the chapters a release does not have from ${esc(source)}</label>`}<span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Close</button>`,
  });
  dialog.dataset.series = series.id;
  dialog.querySelector("form").requestSubmit();
}

const releaseRow = (item) => `<tr class="${item.action === "none" ? "off" : ""}" data-index="${item.index}">
  <th scope="row"><strong>${esc(item.title)}</strong><span class="path">${esc([`${item.kind} from ${item.indexer}`, item.size_label, item.age].filter(Boolean).join(", "))}</span><span class="path phone">${esc([item.holds, item.more].filter(Boolean).join(", "))}</span><div data-files></div></th>
  <td class="holds">${esc(item.holds)}<span class="path">${esc(item.more)}</span></td>
  <td class="fills">${item.is_known ? `<div class="bar"><span style="width:${search.missing ? (item.fills / search.missing) * 100 : 0}%;background:var(--green)"></span></div><span class="path">${item.fills} of ${search.missing} missing</span>` : item.action === "none" ? "" : '<span class="path">Unknown</span>'}</td>
  <td class="go">${item.action === "none" ? '<span class="path">Cannot be used</span>' : `<button class="btn ${item.best ? "p" : ""}" type="button" data-click="release-${item.action}">${item.action === "check" ? "Check files" : "Download"}</button>`}</td></tr>`;

function resultList() {
  if (!search.results.length) {
    const others = search.other_results ? ` Prowlarr found ${plural(search.other_results, "release")} for other series.` : "";
    return empty("No releases found", `Try another title, such as the Japanese one. Many series, above all manhwa, are never released as volumes.${others}`);
  }
  const intro = search.missing ? `${plural(search.missing, "chapter")} ${search.missing === 1 ? "is" : "are"} missing. Releases that fill the most of them come first.` : "No chapters are missing.";
  return `<p class="sub">${intro}</p><table class="t found rel"><thead><tr><th scope="col">Release</th><th scope="col" class="holds">Holds</th><th scope="col" class="fills">Fills</th><th class="go"><span class="sr">Actions</span></th></tr></thead><tbody>${search.results.map(releaseRow).join("")}</tbody></table>`;
}

on("submit", {
  "releases-search": async (form) => {
    const area = form.querySelector("[data-results]");
    const button = form.querySelector("[type=submit]");
    area.innerHTML = '<p class="sub">Asking your indexers. This can take a minute.</p>';
    try {
      const found = await busy(button, () => post(`/api/series/${form.closest("dialog").dataset.series}/releases/search`, { query: form.elements.query.value }));
      if (!form.isConnected) return;
      search = found;
      area.innerHTML = resultList();
      // A note on the series page about these releases has done its job.
      void refresh();
    } catch (error) {
      area.innerHTML = empty("The search did not work", error.message);
    }
  },
});

const choiceOf = (button) => ({ search_id: search.id, index: Number(button.closest("tr").dataset.index) });
const seriesOf = (button) => button.closest("dialog").dataset.series;

on("click", {
  "release-download": async (button) => {
    const dialog = button.closest("dialog");
    const fillRest = Boolean(dialog.querySelector("[name=fill_rest]")?.checked);
    await busy(button, () => post(`/api/series/${seriesOf(button)}/releases`, { ...choiceOf(button), fill_rest: fillRest }));
    dialog.close();
    notify("The download has started. Follow it in Queue.", "success");
    await refresh();
  },
  "release-check": async (button) => {
    const { files, note } = await busy(button, () => post(`/api/series/${seriesOf(button)}/releases/files`, choiceOf(button)));
    const area = button.closest("tr").querySelector("[data-files]");
    area.innerHTML = files.length
      ? `<ul class="inside" tabindex="0" aria-label="Files">${files.map((file) => `<li><span>${esc(file.name)}</span><span>${esc(file.holds)}</span></li>`).join("")}</ul><span class="path">You check the chapters again before anything is imported.</span>`
      : `<span class="path ask">${esc(note)}</span>`;
    if (!files.length && note.includes("no CBZ")) {
      button.disabled = true;
      return;
    }
    button.textContent = "Download";
    button.dataset.click = "release-download";
  },
});

// ---------- choosing the chapters of a finished download ----------

const ACTIONS = [["chapters", "Chapters"], ["extra", "Keep as an extra"], ["leave", "Leave it out"]];

function fileRow(file) {
  const input = (name, label) => `<input name="${name}" inputmode="decimal" maxlength="7" value="${esc(file[name])}" aria-label="${label} in ${esc(file.name)}" />`;
  return `<tr><th scope="row"><strong>${esc(file.name)}</strong><span class="path">${file.pages ? `${plural(file.pages, "page")}, ` : ""}${esc(file.size_label)}</span></th>
    <td class="chapter"><div class="span"><select data-change="release-action" aria-label="What to do with ${esc(file.name)}" ${file.pages ? "" : "disabled"}>${options(ACTIONS, file.action)}</select><span class="numbers" ${file.action === "chapters" ? "" : "hidden"}>${input("first", "First chapter")}<span>to</span>${input("last", "Last chapter")}</span></div>
    <span class="path ${file.action === "chapters" && !file.sure ? "ask" : ""}">${esc(file.note)}</span></td></tr>`;
}

export async function openChooser(id) {
  const release = await get(`/api/releases/${id}/files`);
  const count = release.files.length;
  const intro = release.unclear
    ? `Sakurarr could not tell which chapters are in ${count === 1 ? "this file" : `${release.unclear} of the ${count} files`}.`
    : "Sakurarr was not certain about this release, so check the chapters.";
  const dialog = openDialog({
    title: `Choose chapters: ${release.series_title}`,
    name: "release-import",
    body: `<p class="sub">The download is finished. ${intro} Nothing is imported until you say so.</p>
      <table class="t found vols"><thead><tr><th scope="col">File</th><th scope="col" class="chapter">Chapters inside</th></tr></thead><tbody>${release.files.map(fileRow).join("")}</tbody></table>`,
    footer: `<button class="btn" type="button" data-click="release-discard">Discard download</button><span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Later</button><button class="btn p" type="submit"></button>`,
  });
  Object.assign(dialog.dataset, { release: id, title: release.title });
  const form = dialog.querySelector("form");
  form.addEventListener("input", () => countFiles(form));
  countFiles(form);
}

const fileChoices = (form) =>
  [...form.querySelectorAll("tbody tr")].map((row) => ({
    action: row.querySelector("select").value,
    first: row.querySelector("[name=first]").value.trim(),
    last: row.querySelector("[name=last]").value.trim(),
  }));

function countFiles(form) {
  const files = fileChoices(form);
  const used = files.filter((file) => file.action !== "leave").length;
  const isNumber = (value) => /^\d+(\.\d+)?$/.test(value);
  const complete = files.every((file) => file.action !== "chapters" || (isNumber(file.first) && (!file.last || (isNumber(file.last) && Number(file.last) >= Number(file.first)))));
  const button = form.querySelector("[type=submit]");
  button.textContent = `Import ${plural(used, "file")}`;
  button.disabled = !used || !complete;
}

on("change", {
  "release-action": (select) => {
    select.closest("td").querySelector(".numbers").hidden = select.value !== "chapters";
    countFiles(select.form);
  },
});

on("submit", {
  "release-import": async (form, event) => {
    const dialog = form.closest("dialog");
    await busy(event.submitter, () => post(`/api/releases/${dialog.dataset.release}/files`, { files: fileChoices(form) }));
    dialog.close();
    notify("Importing the files. Follow it in Queue.", "success");
    await refresh();
  },
});

export async function discardReleases(releases) {
  const one = releases.length === 1;
  const answer = await confirmAction({
    title: one ? "Discard this download?" : `Discard ${plural(releases.length, "download")}?`,
    body: `${one ? releases[0].title : "The selected torrents and Usenet downloads"} and ${one ? "its" : "their"} files are deleted from the download client. The chapters stay in Wanted.`,
    action: "Discard",
    danger: true,
  });
  if (!answer) return false;
  for (const release of releases) {
    const { warning } = await send("DELETE", `/api/releases/${release.id}`);
    if (warning) notify(warning, "error");
  }
  return true;
}

on("click", {
  "release-choose": (button) => busy(button, () => openChooser(button.dataset.id)),
  "release-retry": async (button) => {
    await busy(button, () => post(`/api/releases/${button.dataset.id}/retry`));
    await refresh();
  },
  "release-discard": async (button) => {
    const dialog = button.closest("dialog");
    if (!(await discardReleases([{ id: dialog.dataset.release, title: dialog.dataset.title }]))) return;
    dialog.close();
    await refresh();
  },
});

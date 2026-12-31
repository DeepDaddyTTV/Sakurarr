// How a series and a chapter are described everywhere in the app.

import { refresh, render } from "./main.js";
import { confirmAction, esc, icon, notify, on, pill, plural, post, remember, remembered, send, state } from "./core.js";

export const findSeries = (id) => state.series.find((series) => series.id === Number(id));

// ---------- NSFW ----------

let nsfwShown = remembered("nsfw", "hide") === "show";

export const isHidden = (series) => !nsfwShown && series.nsfw;

// Added to requests whose lists and counts leave hidden series out.
export const hideNsfw = () => `hide_nsfw=${!nsfwShown}`;

// Said where a list looks empty, so it never claims more than it shows.
export const hiddenNote = () => (state.series.some(isHidden) ? " NSFW series are hidden." : "");

// One switch for the whole app, shown once the library has an NSFW series.
export function nsfwButton() {
  if (!state.series.some((series) => series.nsfw)) return "";
  return `<button type="button" class="${nsfwShown ? "on" : ""}" data-click="toggle-nsfw" aria-pressed="${nsfwShown}" aria-label="Show NSFW series" title="${nsfwShown ? "Hide" : "Show"} NSFW series">${icon(nsfwShown ? "eye" : "hidden")}<span>NSFW<span class="wide"> ${nsfwShown ? "shown" : "hidden"}</span></span></button>`;
}

on("click", {
  "toggle-nsfw": async () => {
    nsfwShown = !nsfwShown;
    remember("nsfw", nsfwShown ? "show" : "hide");
    render();
    await refresh();
  },
});

export const seriesLink = (id) => `#/series/${id}`;

// Queued and downloading chapters come first, then the same colors as Sonarr.
export function progressColor(series) {
  if (series.pending_count + series.downloading_count > 0) return "purple";
  if (series.downloaded_count >= series.wanted_count) return series.publication_status === "ended" ? "green" : "blue";
  return series.enabled ? "red" : "amber";
}

export function progressBar(done, total, color) {
  const percent = total ? Math.min(100, (100 * done) / total) : done ? 100 : 0;
  return `<div class="bar"><span style="width:${percent.toFixed(1)}%;background:var(--${color})"></span></div>`;
}

export const countLabel = (series) =>
  `${series.downloaded_count.toLocaleString("en-US")} / ${series.wanted_count.toLocaleString("en-US")}`;

export const publicationLabel = (series) => ({ ongoing: "Ongoing", ended: "Ended" })[series.publication_status] || "";

// Without a catalog match, a library folder called "manhwa" still tells the type.
export function typeLabel(series) {
  if (series.comic_type) return series.comic_type;
  const folder = String(series.folder || "").toLowerCase();
  return ["Manhwa", "Manhua", "Manga"].find((type) => folder.split(/[\\/]/).includes(type.toLowerCase())) || "";
}

export function siteName(url) {
  let host;
  try {
    host = new URL(url).host.replace(/^www\./i, "");
  } catch {
    return "";
  }
  const sites = (state.meta.supported_sources || []).flatMap((group) => group.sites);
  return sites.find((site) => host === site.domain || host.endsWith(`.${site.domain}`))?.name || host;
}

export function chapterName(chapter) {
  const season = /^S(\d+)-(.+)$/.exec(chapter.chapter_key);
  if (season) return `Season ${season[1]}, chapter ${season[2]}`;
  return /^\d/.test(chapter.chapter_key) ? `Chapter ${chapter.chapter_key}` : chapter.display_title;
}

// The part of the site's title that says more than the series name and number.
export function chapterSubtitle(seriesTitle, chapter) {
  let rest = String(chapter.display_title || "").trim();
  if (rest.toLowerCase().startsWith(String(seriesTitle).toLowerCase())) rest = rest.slice(seriesTitle.length);
  const number = chapter.chapter_key.replace(/^S\d+-/, "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  rest = rest.replace(new RegExp(`^[\\s:–-]*(?:chapter|ch\\.?|episode|ep\\.?)?\\s*0*${number}(?![\\d.])[\\s:–-]*`, "i"), "").trim();
  return rest === chapterName(chapter) ? "" : rest;
}

// A torrent or Usenet download in the queue brings this chapter.
export const isInRelease = (chapter) => chapter.status === "skipped" && chapter.error === "Part of a download in the queue.";

export function chapterStatus(chapter) {
  if (isInRelease(chapter)) return pill("Queued", "purple", chapter.error);
  switch (chapter.status) {
    case "downloaded":
      return pill("CBZ", "green", "Downloaded");
    case "downloading":
      return pill("Downloading", "purple");
    case "pending":
      return pill("Queued", "purple");
    case "failed":
      return pill("Failed", "red", chapter.error || "");
    default:
      return chapter.monitored ? pill("Missing", "red", chapter.error || "") : pill("Not chosen", "mute");
  }
}

export function monitorButton(action, monitored, label, extra = "") {
  const text = `${monitored ? "Stop monitoring" : "Monitor"} ${label}`;
  return `<button class="ib${monitored ? " mon" : ""}" type="button" data-click="${action}" ${extra} aria-pressed="${monitored}" title="${esc(text)}" aria-label="${esc(text)}">${icon("bookmark", { filled: monitored })}</button>`;
}

export async function deleteSeries(list) {
  const names = list.length === 1 ? list[0].title : plural(list.length, "series", "series");
  const answer = await confirmAction({
    title: `Delete ${names}?`,
    body: "Sakurarr forgets the series, its chapter list and its history. The CBZ files stay on disk.",
    action: "Delete",
    danger: true,
  });
  if (!answer) return false;
  for (const series of list) await send("DELETE", `/api/series/${series.id}`);
  notify(`Deleted ${names}.`, "success");
  return true;
}

export async function setMonitored(list, enabled) {
  const usable = list.filter((series) => !enabled || !series.local_only);
  for (const series of usable) await post(`/api/series/${series.id}/enabled`, { enabled });
  const left = list.length - usable.length;
  if (left) notify(`${plural(left, "series", "series")} skipped: add a source in Edit first.`, "error");
}

export async function downloadMissing(list) {
  const usable = list.filter((series) => !series.local_only);
  let queued = 0;
  for (const series of usable) queued += (await post(`/api/series/${series.id}/download-missing`)).queued;
  notify(queued ? `Queued ${plural(queued, "missing chapter")}.` : "No monitored chapters are missing.", queued ? "success" : "info");
}

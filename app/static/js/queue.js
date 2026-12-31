// The windows of the queue: what it shows, and moving waiting chapters to another site.

import { busy, esc, field, icon, notify, on, openDialog, options, plural, post, remember, remembered, state, update } from "./core.js";
import { findSeries, siteName } from "./shared.js";
import { refresh, render } from "./main.js";

// ---------- what the queue shows ----------

const DETAILS = [
  ["source", "Source", "The site or program each chapter comes from"],
  ["kind", "Source type", "Main, bulk or backup"],
  ["title", "Chapter title", "When the site gives one"],
  ["status", "Status", ""],
  ["progress", "Progress", "Pages done, or when the chapter starts"],
  ["found", "Date found", ""],
];
const DEFAULT_DETAILS = "source,status,progress";

let details = new Set(remembered("queue-details", DEFAULT_DETAILS).split(","));
export const shows = (name) => details.has(name);

const detailList = () =>
  DETAILS.map(([id, label, hint]) => `<label class="ckb opt"><input type="checkbox" data-change="queue-detail" data-id="${id}" ${shows(id) ? "checked" : ""} /><span>${label}${hint ? `<small>${hint}</small>` : ""}</span></label>`).join("");

function saveDetails() {
  remember("queue-details", [...details].join(","));
  render();
}

on("click", {
  "queue-options": () =>
    openDialog({
      title: "Queue options",
      wide: false,
      body: `<p>Choose what the queue shows for each chapter.</p><div data-details>${detailList()}</div><p class="sub">Saved on this device, so your phone and computer can differ.</p>`,
      footer: `<button class="btn" type="button" data-click="queue-details-reset">Reset</button><span class="sp"></span><button class="btn p" type="button" data-click="close-dialog">Done</button>`,
    }),
  "queue-details-reset": (button) => {
    details = new Set(DEFAULT_DETAILS.split(","));
    button.closest("dialog").querySelector("[data-details]").innerHTML = detailList();
    saveDetails();
  },
});

on("change", {
  "queue-detail": (box) => {
    if (box.checked) details.add(box.dataset.id);
    else details.delete(box.dataset.id);
    saveDetails();
  },
});

// ---------- change source ----------

const domainOf = (url) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
};
const nameOf = (site) => siteName(`https://${site}`) || site;
const sourcesOf = (series) => [series.source_url, ...series.backup_source_urls].filter(Boolean);

// The open window: the chosen site and a row for each series, with what the site has of it.
let move = null;

export function openChangeSource(chapters, done) {
  const groups = new Map();
  for (const chapter of chapters) groups.set(chapter.series_id, [...(groups.get(chapter.series_id) || []), chapter.id]);
  const rows = [...groups].map(([id, ids]) => ({ series: findSeries(id), ids })).filter((row) => row.series);
  const from = [...new Set(chapters.map((chapter) => chapter.download_site))];
  const only = from.length === 1 ? from[0] : "";
  // Sites that most of these series already use come first.
  const uses = new Map();
  for (const { series } of rows) for (const site of new Set(sourcesOf(series).map(domainOf))) uses.set(site, (uses.get(site) || 0) + 1);
  uses.delete(only);
  const known = [...uses].sort((a, b) => b[1] - a[1]).map(([site]) => site);
  const others = state.meta.supported_sources.flatMap((group) => group.sites).filter((site) => site.findable && site.domain !== only && !known.includes(site.domain));
  const group = (label, sites) => (sites.length ? `<optgroup label="${label}">${options(sites.map((site) => [site, nameOf(site)]), known[0])}</optgroup>` : "");
  move = { rows, only, site: known[0] || "", done };
  const count = rows.reduce((total, row) => total + row.ids.length, 0);
  move.dialog = openDialog({
    title: `Change source for ${plural(count, "chapter")}`,
    name: "move-chapters",
    wide: false,
    body: `
      ${field("Download from", `<select name="site" data-change="move-site">${known.length ? "" : '<option value="">Choose a site</option>'}${group("Sources of these series", known)}${group("Other sites", others.map((site) => site.domain))}</select>`)}
      <label class="f"><span data-lacks></span><select name="rest" data-change="move-draw">${options([["keep", only ? `Keep it on ${nameOf(only)}` : "Keep it where it is"], ["remove", "Remove it from the queue"]], "keep")}</select></label>
      <div data-rows></div>`,
    footer: `<span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Cancel</button><button class="btn p" type="submit"></button>`,
    onClose: () => (move = null),
  });
  void checkAll();
}

// Asks the site for a few series at a time.
async function checkAll() {
  const mine = move;
  const { site } = move;
  for (const row of move.rows) {
    const url = sourcesOf(row.series).find((source) => domainOf(source) === site) || "";
    Object.assign(row, { url, check: null, error: "", offer: null, looked: false, searching: false, picked: undefined });
  }
  draw();
  if (!site) return;
  const waiting = move.rows.filter((row) => row.url);
  const next = async () => {
    while (waiting.length && move === mine && mine.site === site) await check(waiting.shift());
  };
  await Promise.all([next(), next(), next()]);
}

async function check(row) {
  const mine = move;
  const { url } = row;
  const isCurrent = () => move === mine && row.url === url;
  try {
    const answer = await post("/api/queue/source-check", { series_id: row.series.id, url, chapter_ids: row.ids });
    if (isCurrent()) row.check = answer;
  } catch (error) {
    if (isCurrent()) row.error = error.message;
  }
  if (isCurrent()) draw();
}

const matchesWell = ({ check }) => Boolean(check?.found) && check.found >= check.waiting / 2;
const isPicked = (row) => Boolean(row.check?.found) && (row.picked ?? matchesWell(row));

function describe(row) {
  const name = nameOf(move.site);
  if (row.searching) return ["", `Looking for it on ${name}…`];
  if (row.offer) return ["", `Found on ${name}: <a href="${esc(row.offer.url)}" target="_blank" rel="noreferrer">${esc(row.offer.title)}</a>. Is this the same series?`];
  if (!row.url) return ["warn", row.looked ? `Not found on ${esc(name)} under this title. You can add its link in Edit.` : `${esc(name)} is not a source of this series yet.`];
  if (row.error) return ["warn", `${esc(name)}: ${esc(row.error)}`];
  if (!row.check) return ["", `Reading the chapter list of ${esc(name)}…`];
  const { waiting, found, lacking } = row.check;
  if (!waiting) return ["good", `${row.ids.length === 1 ? "It already comes" : "They already come"} from ${esc(name)}.`];
  if (found === waiting) return ["good", `${esc(name)} has ${waiting === 1 ? "the chapter" : `all ${waiting} chapters`}.`];
  if (!matchesWell(row)) {
    const advice = found ? ", so check before you tick it" : "";
    return ["warn", `${found ? `Only ${found}` : "None"} of the ${plural(waiting, "chapter")} ${found === 1 ? "matches" : "match"}. ${esc(name)} may lack them or number this series differently${advice}.`];
  }
  return ["good", `${esc(name)} has ${found} of the ${waiting} chapters.${lacking.startsWith("chapter") ? ` It lacks ${esc(lacking)}.` : ""}`];
}

function rowMarkup(row, index) {
  const [tone, text] = describe(row);
  const button = row.offer
    ? `<button class="btn" type="button" data-click="move-use" data-index="${index}">Use it</button>`
    : row.url || row.looked || row.searching
      ? ""
      : `<button class="btn" type="button" data-click="move-find" data-index="${index}">Find it on ${esc(nameOf(move.site))}</button>`;
  return `<div class="mv"><label class="ckb"><input type="checkbox" data-change="move-pick" data-index="${index}" ${isPicked(row) ? "checked" : ""} ${row.check?.found ? "" : "disabled"} /><strong>${esc(row.series.title)}</strong></label>
    <small class="bulk-note ${tone}">${tone ? icon(tone === "good" ? "check" : "warn", { size: 16 }) : ""}<span>${text}</span></small>${button}</div>`;
}

function draw() {
  const { dialog, rows, site } = move;
  dialog.querySelector("[data-lacks]").textContent = `If ${site ? nameOf(site) : "the site"} lacks a chapter`;
  update(dialog.querySelector("[data-rows]"), site ? rows.map(rowMarkup).join("") : "");
  const picked = rows.filter(isPicked);
  const found = picked.reduce((total, row) => total + row.check.found, 0);
  const rest = picked.reduce((total, row) => total + row.check.waiting - row.check.found, 0);
  const button = dialog.querySelector("[type=submit]");
  const removes = rest && dialog.querySelector("[name=rest]").value === "remove" ? ` and remove ${rest}` : "";
  button.textContent = found ? `Switch ${plural(found, "chapter")}${removes}` : "Switch";
  button.disabled = !found || move.isSaving;
}

on("change", {
  "move-site": (menu) => {
    move.site = menu.value;
    return checkAll();
  },
  "move-draw": draw,
  "move-pick": (box) => {
    move.rows[box.dataset.index].picked = box.checked;
    draw();
  },
});

on("click", {
  "move-find": async (button) => {
    const mine = move;
    const { site } = move;
    const row = move.rows[button.dataset.index];
    row.searching = true;
    draw();
    const answer = await post(`/api/series/${row.series.id}/find-source`, { site }).catch((error) => ({ error: error.message }));
    if (move !== mine || mine.site !== site) return;
    Object.assign(row, { searching: false, looked: !answer.error, offer: answer.source || null });
    draw();
    if (answer.error) notify(answer.error, "error");
  },
  "move-use": (button) => {
    const row = move.rows[button.dataset.index];
    row.url = row.offer.url;
    row.offer = null;
    draw();
    return check(row);
  },
});

on("submit", {
  "move-chapters": async (form) => {
    const mine = move;
    const moves = move.rows.filter(isPicked).map((row) => ({ series_id: row.series.id, url: row.url, chapter_ids: row.ids }));
    if (!moves.length) return;
    const name = nameOf(move.site);
    mine.isSaving = true;
    try {
      const { moved, removed, problems } = await busy(form.querySelector("[type=submit]"), () => post("/api/queue/move", { moves, remove_rest: form.elements.rest.value === "remove" }));
      const text = `${plural(moved, "chapter")} now ${moved === 1 ? "comes" : "come"} from ${name}.${removed ? ` Removed ${removed} from the queue.` : ""}`;
      mine.done();
      mine.dialog.close();
      notify([moved || !problems.length ? text : "", ...problems].filter(Boolean).join(" "), problems.length ? "error" : "success");
    } finally {
      mine.isSaving = false;
    }
    await refresh();
  },
});

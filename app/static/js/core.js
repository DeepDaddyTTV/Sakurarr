// Shared pieces: server calls, page updates, dialogs, messages and dates.

export const state = {
  series: [],
  settings: { variables: [], library_roots: [] },
  meta: { supported_sources: [], metadata_providers: [] },
  status: { wanted: 0, queue: 0, found: 0, health: 0, health_level: "", scan: null, version: "" },
};

// ---------- text ----------

export function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function plural(count, one, many = `${one}s`) {
  return `${Number(count).toLocaleString("en-US")} ${Number(count) === 1 ? one : many}`;
}

export function webLink(url) {
  return /^https?:\/\//i.test(String(url || "")) ? String(url) : "";
}

const ICONS = {
  series: "M4 5h4v14H4zM10 5h4v14h-4zM16.2 5.6l3.6-.9 2.6 13.5-3.7.8z",
  warn: "M12 4 2.8 20h18.4zM12 10v4.5M12 17.4v.1",
  download: "M12 4v11M7 10.5l5 5 5-5M4.5 20h15",
  history: "M4 12a8 8 0 1 0 2.6-5.9M4 4v4h4M12 8v4.5l3 2",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.500v5M9 14.500v5",
  cog: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM10.300 3h3.400l.5 2.700 1.700 1 2.600-1 1.700 3-2.100 1.700v2l2.100 1.700-1.700 3-2.600-1-1.700 1-.5 2.700h-3.400l-.5-2.700-1.700-1-2.600 1-1.700-3 2.100-1.700v-2L3.800 8.700l1.700-3 2.600 1 1.700-1z",
  swap: "M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4",
  system: "M4 5h16v11H4zM9 20h6M12 16v4",
  refresh: "M19.5 9A8 8 0 0 0 5 8M4.5 15A8 8 0 0 0 19 16M5 3.5V8h4.5M19 20.5V16h-4.5",
  check: "M4.5 12.5l5 5 10-11",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  search: "M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12zM15 15l5 5",
  close: "M6 6l12 12M18 6 6 18",
  edit: "M4 20l1-4.5L16.5 4 20 7.5 8.5 19z",
  trash: "M5 7h14M10 4h4M7 7l1 13h8l1-13",
  file: "M6 3h8l4 4v14H6zM14 3v4h4",
  bookmark: "M7 4h10v16l-5-4-5 4z",
  link: "M10 14 20 4M14 4h6v6M18 13v7H4V6h7",
  folder: "M3 6h6l2 2h10v11H3z",
  menu: "M4 7h16M4 12h16M4 17h16",
  plus: "M12 5v14M5 12h14",
  back: "M15 5l-7 7 7 7",
  more: "M4.5 12a.5.5 0 1 0 1 0 .5.5 0 0 0-1 0M11.5 12a.5.5 0 1 0 1 0 .5.5 0 0 0-1 0M18.5 12a.5.5 0 1 0 1 0 .5.5 0 0 0-1 0",
  logout: "M14 4H5v16h9M10 12h11M17.5 8.5 21 12l-3.5 3.5",
  sort: "M7 5v14M4 16l3 3 3-3M17 19V5M14 8l3-3 3 3",
  filter: "M4 5h16l-6 7.5V19l-4-2v-4.5z",
  down: "M6 9l6 6 6-6",
  eye: "M2.5 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  hidden: "M4 4l16 16M9.500 6A9 9 0 0 1 12 5.500c6 0 9.500 6.500 9.500 6.500a16 16 0 0 1-3 3.700M6.500 7.700A15.500 15.500 0 0 0 2.500 12S6 18.500 12 18.500a9 9 0 0 0 4.300-1.100M10 10a3 3 0 0 0 4.100 4.200",
  list: "M4 6h16M4 12h16M4 18h16",
  book: "M4 5c3-1 6-1 8 1 2-2 5-2 8-1v14c-3-1-6-1-8 1-2-2-5-2-8-1zM12 6v14",
  globe:
    "M12 3.5a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17zM3.500 12h17M12 3.500c5 5 5 12 0 17M12 3.500c-5 5-5 12 0 17",
  disk: "M4 5h16v14H4zM4 14h16M16.500 16.600v.1",
};

export function icon(name, { size = 18, filled = false } = {}) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${filled ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[name]}"></path></svg>`;
}

// ---------- server ----------

function readErrorMessage(text) {
  try {
    const detail = JSON.parse(text)?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          const message = String(item?.msg || "");
          // Our own messages are full sentences; built-in ones need the field name.
          if (message.startsWith("Value error, ")) return message.slice("Value error, ".length);
          const field = String(item?.loc?.at(-1) ?? "").replaceAll("_", " ");
          return field ? `${field}: ${message}.` : message;
        })
        .filter(Boolean)
        .join(" ");
    }
  } catch {
    // Proxies and server crashes answer with plain text or HTML.
  }
  return /^\s*</.test(text) ? "" : text.trim().slice(0, 300);
}

export async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Sakurarr cannot be reached. Check that it is running.");
  }
  if (response.status === 401) {
    // The session ended. The part after # brings the person back to this page.
    location.assign(`/login${location.hash}`);
    return new Promise(() => {});
  }
  if (!response.ok) {
    const message = readErrorMessage(await response.text());
    throw new Error(message || response.statusText || `The server returned error ${response.status}.`);
  }
  return response;
}

export async function get(path) {
  return (await request(path)).json();
}

export async function send(method, path, body = {}) {
  const response = await request(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return response.json();
}

export const post = (path, body) => send("POST", path, body);

// ---------- page updates ----------

// Changes only what differs, so covers do not flicker and focus, scrolling and
// open menus survive the regular refresh.
export function update(element, markup) {
  if (element.lastMarkup === markup) return;
  element.lastMarkup = markup;
  const next = document.createElement(element.tagName);
  next.innerHTML = markup;
  patchChildren(element, next);
}

function patchChildren(current, next) {
  const wanted = [...next.childNodes];
  wanted.forEach((node, index) => {
    const existing = current.childNodes[index];
    if (!existing) {
      current.append(node);
    } else if (existing.nodeType !== node.nodeType || existing.nodeName !== node.nodeName || existing.dataset?.key !== node.dataset?.key) {
      existing.replaceWith(node);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      patchElement(existing, node);
    } else if (existing.data !== node.data) {
      existing.data = node.data;
    }
  });
  while (current.childNodes.length > wanted.length) current.lastChild.remove();
}

function patchElement(current, next) {
  if (current.isEqualNode(next) && !("checked" in current)) return;
  for (const { name } of [...current.attributes]) {
    // Whether a section is open belongs to the person, not the refresh.
    if (!next.hasAttribute(name) && !(name === "open" && current.tagName === "DETAILS")) current.removeAttribute(name);
  }
  for (const { name, value } of next.attributes) {
    if (current.getAttribute(name) !== value) current.setAttribute(name, value);
  }
  if ("checked" in current) current.checked = next.hasAttribute("checked");
  patchChildren(current, next);
}

// Buttons, links and fields name what they do with data-click, data-change,
// data-input or data-submit, and pages register the matching function here.
const handlers = { click: {}, change: {}, input: {}, submit: {} };

export function on(type, actions) {
  Object.assign(handlers[type], actions);
}

for (const type of Object.keys(handlers)) {
  document.addEventListener(type, (event) => {
    const element = event.target.closest?.(`[data-${type}]`);
    const action = element && handlers[type][element.dataset[type]];
    if (!action || element.disabled) return;
    if (type === "submit") event.preventDefault();
    void run(() => action(element, event));
  });
}

export async function run(work) {
  try {
    return await work();
  } catch (error) {
    console.error(error);
    notify(error.message || "Something went wrong.", "error");
  }
}

export async function busy(button, work) {
  if (button) button.disabled = true;
  try {
    return await work();
  } finally {
    if (button) button.disabled = false;
  }
}

// ---------- messages and dialogs ----------

let noticeTimer;

export function notify(message, tone = "info") {
  const area = document.getElementById("notice");
  area.className = `notice ${tone}`;
  area.innerHTML = `<span>${esc(message)}</span><button class="ib" type="button" data-click="close-notice" aria-label="Dismiss">${icon("close", { size: 16 })}</button>`;
  area.hidden = false;
  // An open dialog covers the page, so the message has to sit inside it.
  (document.querySelector("dialog[open]") || document.body).append(area);
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(closeNotice, tone === "error" ? 9000 : 5000);
}

function closeNotice() {
  document.getElementById("notice").hidden = true;
}

on("click", { "close-notice": closeNotice, "close-dialog": (element) => element.closest("dialog").close() });

export function openDialog({ title, body, footer = "", name = "", wide = true, onClose }) {
  const dialog = document.createElement("dialog");
  dialog.className = wide ? "md" : "md small";
  dialog.setAttribute("aria-label", title);
  dialog.innerHTML = `
    <form ${name ? `data-submit="${name}"` : 'data-submit="none"'} novalidate>
      <div class="mh"><h2>${esc(title)}</h2><button class="ib" type="button" data-click="close-dialog" aria-label="Close">${icon("close")}</button></div>
      <div class="mb">${body}</div>
      ${footer ? `<div class="mf">${footer}</div>` : ""}
    </form>`;
  document.body.append(dialog);
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = event.target === dialog;
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog && pressedOutside) dialog.close();
  });
  dialog.addEventListener("close", () => {
    document.body.append(document.getElementById("notice"));
    dialog.remove();
    onClose?.();
  });
  dialog.showModal();
  return dialog;
}

on("submit", { none: () => {} });

export function confirmAction({ title, body, action, danger = false, checkbox = "", list = [] }) {
  return new Promise((resolve) => {
    let answer = null;
    const dialog = openDialog({
      title,
      wide: false,
      body: `<p>${esc(body)}</p>${list.length ? `<ul class="files" tabindex="0" aria-label="Files">${list.map((name) => `<li>${esc(name)}</li>`).join("")}</ul>` : ""}${checkbox ? `<label class="ckb"><input type="checkbox" name="extra" />${esc(checkbox)}</label>` : ""}`,
      footer: `<span class="sp"></span><button class="btn" type="button" data-click="close-dialog">Cancel</button><button class="btn ${danger ? "d" : "p"}" type="button" data-answer>${esc(action)}</button>`,
      onClose: () => resolve(answer),
    });
    dialog.querySelector("[data-answer]").addEventListener("click", () => {
      answer = { checked: Boolean(dialog.querySelector("[name=extra]")?.checked) };
      dialog.close();
    });
  });
}

// ---------- dates and sizes ----------

export function shortDate(value) {
  const date = new Date(value || "");
  if (Number.isNaN(date.getTime())) return "";
  const thisYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString([], { month: "short", day: "numeric", ...(thisYear ? {} : { year: "numeric" }) });
}

export function dateTime(value) {
  const date = new Date(value || "");
  if (Number.isNaN(date.getTime())) return "";
  const time = date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const days = Math.round((startOfDay(date) - startOfDay(new Date())) / 86_400_000);
  const day = { 0: "Today", "-1": "Yesterday", 1: "Tomorrow" }[days] || shortDate(value);
  return `${day}, ${time}`;
}

function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

export function fileSize(bytes) {
  const size = Number(bytes || 0);
  if (!size) return "";
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GB`;
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(size >= 100 * 1024 ** 2 ? 0 : 1)} MB`;
  return `${Math.max(1, Math.round(size / 1024))} KB`;
}

// ---------- small markup helpers ----------

export function field(label, control, hint = "") {
  return `<label class="f"><span>${label}</span>${control}${hint ? `<small>${hint}</small>` : ""}</label>`;
}

export function options(items, selected) {
  return items
    .map(([value, label]) => `<option value="${esc(value)}" ${String(value) === String(selected) ? "selected" : ""}>${esc(label)}</option>`)
    .join("");
}

export function pill(label, color, title = "") {
  return `<span class="pill" ${title ? `title="${esc(title)}"` : ""}>${color ? `<b style="background:var(--${color})"></b>` : ""}${esc(label)}</span>`;
}

export function toolButton(action, iconName, label, extra = "", className = "") {
  return `<button type="button" class="${className}" data-click="${action}" ${extra}>${icon(iconName)}<span>${esc(label)}</span></button>`;
}

export const linkButton = (address, iconName, label) => `<a class="b" href="${address}">${icon(iconName)}<span>${esc(label)}</span></a>`;

// A button that opens a small menu beside it.
export function popover(iconName, label, content, className = "") {
  return `<details class="pop ${className}"><summary>${icon(iconName)}<span>${esc(label)}</span></summary><div class="menu">${content}</div></details>`;
}

export function empty(title, text, action = "") {
  return `<div class="empty"><h2>${esc(title)}</h2><p>${esc(text)}</p>${action}</div>`;
}

// ---------- choices kept in this browser ----------

export function remembered(key, fallback) {
  try {
    return localStorage.getItem(`sakurarr-${key}`) ?? fallback;
  } catch {
    return fallback;
  }
}

export function remember(key, value) {
  try {
    localStorage.setItem(`sakurarr-${key}`, value);
  } catch {
    // Private windows can refuse storage; the choice then lasts until reload.
  }
}

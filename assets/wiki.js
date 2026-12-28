// Menu, theme, search, page contents, copy buttons and fullscreen screenshots.
const root = document.documentElement;
const byId = (id) => document.getElementById(id);

// ---------- theme ----------

byId("theme").addEventListener("click", () => {
  root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light";
  try {
    localStorage.setItem("sakurarr-wiki-theme", root.dataset.theme);
  } catch {
    // Private windows can refuse storage; the choice then lasts until reload.
  }
});

// ---------- phone menu ----------

const menuButton = byId("menuButton");

function setMenu(open) {
  document.body.classList.toggle("menu-open", open);
  menuButton.setAttribute("aria-expanded", String(open));
}

menuButton.addEventListener("click", () => setMenu(!document.body.classList.contains("menu-open")));
byId("shade").addEventListener("click", () => setMenu(false));

// ---------- on this page ----------

const toc = byId("toc");
const headings = [...document.querySelectorAll(".doc article h2[id]")];
if (toc && headings.length > 1) {
  const label = document.createElement("span");
  label.className = "g";
  label.textContent = "On this page";
  toc.append(label);
  for (const heading of headings) {
    const link = document.createElement("a");
    link.href = `#${heading.id}`;
    link.textContent = heading.textContent;
    toc.append(link);
  }
  toc.hidden = false;
}

// ---------- copy buttons and wide tables ----------

for (const block of document.querySelectorAll("article pre")) {
  const box = document.createElement("div");
  box.className = "code";
  block.before(box);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn";
  button.textContent = "Copy";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(block.textContent.trimEnd());
      button.textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(block);
      button.textContent = "Selected";
    }
    setTimeout(() => (button.textContent = "Copy"), 1600);
  });
  block.tabIndex = 0;
  box.append(block, button);
}

for (const table of document.querySelectorAll("article table")) {
  const box = document.createElement("div");
  box.className = "tw";
  // Long names or three columns do not fit side by side on a phone, so each row becomes a block there.
  const names = [...table.tHead.rows[0].cells].map((cell) => cell.textContent);
  if (names.length > 2 || [...table.querySelectorAll("td:first-child code")].some((code) => code.textContent.length > 16)) {
    table.className = "blocks";
    for (const row of table.tBodies[0].rows) [...row.cells].slice(2).forEach((cell, index) => (cell.dataset.label = names[index + 2]));
  }
  table.before(box);
  box.append(table);
}

// ---------- screenshots ----------

const zoom = byId("zoom");
document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-zoom]");
  if (link && !event.metaKey && !event.ctrlKey) {
    event.preventDefault();
    const picture = zoom.querySelector("img");
    picture.src = link.href;
    picture.alt = link.querySelector("img").alt;
    zoom.showModal();
  } else if (event.target.closest("#zoom")) {
    zoom.close();
  }
});

// ---------- search ----------

const search = byId("search");
const found = byId("found");
let sections = null;

// One entry per heading, so a result opens at the right place.
// Pages can hold template tags for screenshots, which are not text to search.
async function loadSections() {
  const pages = await (await fetch(search.dataset.index)).json();
  const list = [];
  for (const page of pages) {
    if (page.id === "index") continue;
    const body = new DOMParser().parseFromString(page.text.replace(/\{%.*?%\}/gs, ""), "text/html").body;
    let current = { page: page.title, heading: "", url: `${search.dataset.base}${page.id}.html`, text: "" };
    list.push(current);
    for (const node of body.children) {
      if (/^H[23]$/.test(node.tagName)) {
        current = { page: page.title, heading: node.textContent, url: `${search.dataset.base}${page.id}.html#${node.id}`, text: "" };
        list.push(current);
      } else {
        current.text += ` ${node.textContent.replace(/\s+/g, " ")}`;
      }
    }
  }
  return list;
}

function score(section, words) {
  const title = section.page.toLowerCase();
  const heading = section.heading.toLowerCase();
  const text = section.text.toLowerCase();
  let total = 0;
  for (const word of words) {
    const points = (title.includes(word) ? (heading ? 3 : 12) : 0) + (heading.includes(word) ? 6 : 0) + (text.includes(word) ? 1 : 0);
    if (!points) return 0;
    total += points;
  }
  return total;
}

function excerpt(text, word) {
  const at = text.toLowerCase().indexOf(word);
  const start = at < 40 ? 0 : text.indexOf(" ", at - 40);
  return `${start ? "… " : ""}${text.slice(start, start + 110).trim()}${text.length > start + 110 ? " …" : ""}`;
}

async function showResults() {
  const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return (found.hidden = true);
  try {
    sections ||= loadSections();
    const list = (await sections).map((section) => ({ section, points: score(section, words) })).filter((item) => item.points);
    if (search.value.toLowerCase().split(/\s+/).filter(Boolean).join() !== words.join()) return;
    list.sort((left, right) => right.points - left.points);
    found.replaceChildren(
      ...list.slice(0, 8).map(({ section }) => {
        const link = document.createElement("a");
        link.href = section.url;
        const title = document.createElement("strong");
        title.textContent = section.heading ? `${section.page}: ${section.heading}` : section.page;
        const text = document.createElement("span");
        text.textContent = excerpt(section.text.trim(), words[0]);
        link.append(title, text);
        return link;
      }),
    );
    if (!list.length) found.textContent = "Nothing found. Try another word.";
  } catch {
    sections = null;
    found.textContent = "The search did not load. Try again.";
  }
  found.hidden = false;
}

search.addEventListener("input", showResults);
search.addEventListener("focus", showResults);
found.addEventListener("click", () => {
  found.hidden = true;
});

document.addEventListener("click", (event) => {
  if (!event.target.closest(".hs")) found.hidden = true;
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    found.hidden = true;
    setMenu(false);
  }
  if (event.key === "/" && !event.target.closest("input, dialog")) {
    event.preventDefault();
    search.focus();
  }
  if (!event.target.closest(".hs") || found.hidden) return;
  const stops = [search, ...found.querySelectorAll("a")];
  if (event.key === "Enter" && event.target === search) stops[1]?.click();
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    stops.at((stops.indexOf(document.activeElement) + (event.key === "ArrowDown" ? 1 : -1)) % stops.length).focus();
  }
});

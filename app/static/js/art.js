// Finds covers for the library and keeps them in this browser for a day.

import { get, state } from "./core.js";

const CACHE_KEY = "tcbscanner-series-art-v10";
const CACHE_MS = 24 * 60 * 60 * 1000;
const RETRY_MS = 60 * 60 * 1000;
const LOOKUPS_AT_ONCE = 2;
const ENOUGH_POSTERS = 5;

const cache = loadCache();
const misses = new Map();
const waiting = [];
const requested = new Set();
let running = 0;
let onFound = () => {};

export function whenCoverFound(callback) {
  onFound = callback;
}

function loadCache() {
  try {
    const saved = JSON.parse(localStorage.getItem(CACHE_KEY) || "{}");
    return Object.fromEntries(
      Object.entries(saved).filter(([, entry]) => Date.now() - Number(entry?.cached_at || 0) < CACHE_MS),
    );
  } catch {
    return {};
  }
}

function saveCache() {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(cache));
  } catch {
    console.warn("Covers could not be kept in this browser.");
  }
}

export function titleKey(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

// Other sites often refuse pictures shown on another page, so the server fetches them.
export function imageUrl(url) {
  const cleaned = String(url || "").trim();
  return /^https?:\/\//i.test(cleaned) ? `/api/artwork/image?url=${encodeURIComponent(cleaned)}` : "";
}

// Pictures that did not load, so the next choice or the title is shown instead.
const broken = new Set();

export function coverFor(series) {
  const entry = cache[titleKey(series.title)];
  return (
    [series.poster_image_url, entry?.cover_image_url, entry?.hero_image_url]
      .map(imageUrl)
      .find((url) => url && !broken.has(url)) || ""
  );
}

document.addEventListener(
  "error",
  (event) => {
    const url = event.target.tagName === "IMG" && event.target.getAttribute("src");
    if (!url || broken.has(url)) return;
    broken.add(url);
    onFound();
  },
  true,
);

export function findCovers() {
  for (const series of state.series) {
    const key = titleKey(series.title);
    const missedRecently = Date.now() - (misses.get(key) || 0) < RETRY_MS;
    if (cache[key] || requested.has(key) || missedRecently) continue;
    requested.add(key);
    waiting.push(series);
  }
  while (running < LOOKUPS_AT_ONCE && waiting.length) void lookUpNext();
}

async function lookUpNext() {
  const series = waiting.shift();
  const key = titleKey(series.title);
  running += 1;
  try {
    if (await lookUp(series)) onFound();
    else misses.set(key, Date.now());
  } catch (error) {
    misses.set(key, Date.now());
    console.warn(error);
  } finally {
    running -= 1;
    requested.delete(key);
    if (waiting.length) void lookUpNext();
  }
}

async function lookUp(series, moreChoices = false) {
  const query = new URLSearchParams({ title: series.title, source_url: series.source_url || "" });
  if (moreChoices) query.set("more_choices", "true");
  const found = await get(`/api/artwork?${query}`);
  const choices = [...new Set([found.cover_image_url, found.hero_image_url, ...(found.poster_choices || [])].filter(Boolean))];
  if (!choices.length) return null;
  const entry = {
    cached_at: Date.now(),
    cover_image_url: found.cover_image_url || "",
    hero_image_url: found.hero_image_url || "",
    poster_choices: choices,
    lookup_complete: found.lookup_complete !== false,
  };
  cache[titleKey(series.title)] = entry;
  saveCache();
  return entry;
}

export async function posterChoices(series) {
  let entry = cache[titleKey(series.title)];
  if (!entry || (!entry.lookup_complete && (entry.poster_choices || []).length < ENOUGH_POSTERS)) {
    entry = (await lookUp(series, true)) || entry;
  }
  return entry?.poster_choices || [];
}

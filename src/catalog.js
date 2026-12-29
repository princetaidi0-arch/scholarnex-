const BOOKMARKS_KEY = "scholarsync.saved-source-ids";

export async function loadCatalog() {
  const response = await fetch("/public/data/catalog.json", { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Could not load the source catalog (${response.status}).`);
  }
  return response.json();
}

export function readBookmarks() {
  const stored = window.localStorage.getItem(BOOKMARKS_KEY);
  if (!stored) return [];

  let parsed;
  try {
    parsed = JSON.parse(stored);
  } catch (error) {
    throw new Error("Saved sources could not be read from this browser.", {
      cause: error,
    });
  }

  if (!Array.isArray(parsed) || parsed.some((id) => typeof id !== "string")) {
    throw new Error("Saved sources have an invalid format.");
  }
  return parsed;
}

export function writeBookmarks(ids) {
  window.localStorage.setItem(BOOKMARKS_KEY, JSON.stringify(ids));
}

export function formatCount(value) {
  return new Intl.NumberFormat().format(value);
}

// Importing several files: checks done before sending, and the meaning of
// each state of an import (as returned by POST /upload and GET /imports).

import { t } from "./i18n";

export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".pptx", ".txt", ".md"];
export const MAX_FILES_PER_BATCH = 20;
export const UPLOAD_CONCURRENCY = 3;

// States still moving: waiting / uploading in the browser, queued / indexing on the server
export const ACTIVE = new Set(["waiting", "uploading", "queued", "indexing"]);
export const ON_SERVER = new Set(["queued", "indexing"]);

const extensionOf = (name) => {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
};

// Splits a selection into files to send and files refused right away (with the reason)
export function triage(files, maxBytes) {
  const accepted = [];
  const refused = [];
  const seen = new Set();
  for (const file of files) {
    const ext = extensionOf(file.name);
    const key = `${file.name}:${file.size}:${file.lastModified}`;
    if (seen.has(key)) continue;                        // the same file dropped twice in one go
    seen.add(key);
    if (!ACCEPTED_EXTENSIONS.includes(ext)) {
      refused.push({ file, error: t("Unsupported format ({ext}). Accepted: {list}", { ext: ext || t("no extension"), list: ACCEPTED_EXTENSIONS.join(", ") }) });
    } else if (maxBytes && file.size > maxBytes) {
      refused.push({ file, error: t("Too large ({size} MB, limit {limit} MB)", { size: Math.ceil(file.size / 1048576), limit: Math.round(maxBytes / 1048576) }) });
    } else if (file.size === 0) {
      refused.push({ file, error: t("Empty file") });
    } else if (accepted.length >= MAX_FILES_PER_BATCH) {
      refused.push({ file, error: t("{n} files at most at a time: import this one in a second batch", { n: MAX_FILES_PER_BATCH }) });
    } else {
      accepted.push(file);
    }
  }
  return { accepted, refused };
}

// Runs worker(item) on every item, at most `limit` at once
export async function runPool(items, limit, worker) {
  let next = 0;
  const lanes = Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (next < items.length) {
      const item = items[next++];
      await worker(item);
    }
  });
  await Promise.all(lanes);
}

export function describe(item) {
  switch (item.status) {
    case "waiting": return t("Waiting…");
    case "uploading": return t("Uploading to Drive…");
    case "queued": return t("Waiting to be indexed…");
    case "indexing": return item.ocr ? t("Reading with OCR · page {page} of {pages}", item.ocr) : t("Indexing…");
    case "indexed": return t("Indexed · {n} passages", { n: item.chunks });
    case "empty": return t("No text found (scanned PDF?): not searchable");
    case "duplicate": return item.duplicateOf ? t("Already in your documents: {name}", { name: item.duplicateOf }) : t("Already in your documents");
    default: return item.error || t("Import failed");
  }
}

export function summary(items) {
  const active = items.filter(i => ACTIVE.has(i.status)).length;
  const failed = items.filter(i => i.status === "error").length;
  if (active) return t("Importing {n} files · {done} done", { n: items.length, done: items.length - active });
  return failed ? t("Import finished · {failed} failed", { failed }) : t("Import finished");
}

// Choosing the documents a conversation searches: a tree of folders and
// files built from the document list, and a selection of folders and files
// where a chosen folder covers everything under it.

// Files that can be chosen: indexed ones, and those still being imported
const CHOOSABLE = new Set(["indexed", "empty", "error", "queued", "indexing"]);

export const keyOf = (item) => `${item.type}:${item.id}`;

// keep: which files enter the tree (by default those a conversation can search)
// Sources: "drive" is the main Drive folder; an added one is "<kind>-<id>" (kind: drive | local)
export const addedSource = (f) => Boolean(f.source_id) && f.source_id !== "drive";
export const sourceKind = (sourceId) => (sourceId || "").split("-")[0];

export function buildTree(files, keep = (f) => CHOOSABLE.has(f.status)) {
  const root = { name: "", path: "", folders: new Map(), files: [] };
  for (const f of files) {
    if (!keep(f)) continue;
    const parts = f.path.split("/");
    let node = root;
    for (let i = 0; i < parts.length - 1; i++) {
      const path = parts.slice(0, i + 1).join("/");
      if (!node.folders.has(parts[i])) node.folders.set(parts[i], { name: parts[i], path, folders: new Map(), files: [] });
      node = node.folders.get(parts[i]);
      // The top folder of an added source (its files' paths start with its name)
      if (i === 0 && addedSource(f)) node.source = f.source_id;
    }
    node.files.push(f);
  }
  return root;
}

export function countFiles(node) {
  let n = node.files.filter(f => f.status === "indexed").length;
  for (const child of node.folders.values()) n += countFiles(child);
  return n;
}

const inside = (path, folder) => path.startsWith(`${folder}/`);

// The chosen folder that already covers this file or folder, if any
export function coveredBy(selection, item) {
  const path = item.type === "folder" ? item.id : item.path;
  for (const key of selection.keys()) {
    const [type, ...rest] = key.split(":");
    const folder = rest.join(":");
    if (type === "folder" && folder !== item.id && inside(path, folder)) return folder;
  }
  return null;
}

// selection: Map key -> {type, id}. Choosing a folder drops what it now covers.
export function toggle(selection, item, files) {
  const next = new Map(selection);
  const key = keyOf(item);
  if (next.has(key)) {
    next.delete(key);
    return next;
  }
  if (item.type === "folder") {
    const pathOf = new Map(files.map(f => [f.drive_id, f.path]));
    for (const [k, v] of next) {
      const path = v.type === "folder" ? v.id : pathOf.get(v.id) || "";
      if (inside(path, item.id)) next.delete(k);
    }
  }
  next.set(key, { type: item.type, id: item.id });
  return next;
}

// Scope items with these files added (files just imported "to use here")
export function withFiles(items, driveIds) {
  const kept = items.map(({ type, id }) => ({ type, id }));
  const known = new Set(kept.filter(i => i.type === "file").map(i => i.id));
  for (const id of driveIds) {
    if (!known.has(id)) { kept.push({ type: "file", id }); known.add(id); }
  }
  return kept;
}

// Files and folders whose name or path contains the query (case and accents ignored)
const fold = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
export function search(files, query) {
  const q = fold(query.trim());
  if (!q) return { folders: [], files: [] };
  const chosen = files.filter(f => CHOOSABLE.has(f.status));
  const folders = new Set();
  for (const f of chosen) {
    const parts = f.path.split("/").slice(0, -1);
    parts.forEach((_, i) => folders.add(parts.slice(0, i + 1).join("/")));
  }
  return {
    folders: [...folders].filter(p => fold(p.split("/").pop()).includes(q)).sort(),
    files: chosen.filter(f => fold(f.path).includes(q)),
  };
}

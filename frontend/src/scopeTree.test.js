import { buildTree, countFiles, coveredBy, search, toggle, withFiles } from "./scopeTree";

const files = [
  { drive_id: "ia1", name: "Intro.pdf", path: "S1/IA/Intro.pdf", status: "indexed" },
  { drive_id: "ia2", name: "Recherche.pdf", path: "S1/IA/Recherche.pdf", status: "indexed" },
  { drive_id: "bd1", name: "SQL.pdf", path: "S1/BD/SQL.pdf", status: "indexed" },
  { drive_id: "td", name: "TD3.pdf", path: "TD3.pdf", status: "indexing" },
  { drive_id: "old", name: "Ancien.pdf", path: "S2/Ancien.pdf", status: "excluded" },
];

test("the tree follows the folders and leaves out removed files", () => {
  const root = buildTree(files);
  expect([...root.folders.keys()]).toEqual(["S1"]);
  expect([...root.folders.get("S1").folders.keys()]).toEqual(["IA", "BD"]);
  expect(root.files.map(f => f.name)).toEqual(["TD3.pdf"]);
  expect(countFiles(root.folders.get("S1"))).toBe(3);
});

test("choosing a folder replaces the files and folders it covers", () => {
  let selection = toggle(new Map(), { type: "file", id: "ia1" }, files);
  selection = toggle(selection, { type: "file", id: "bd1" }, files);
  selection = toggle(selection, { type: "folder", id: "S1/IA" }, files);
  expect([...selection.keys()]).toEqual(["file:bd1", "folder:S1/IA"]);
  expect(coveredBy(selection, { type: "file", id: "ia2", path: "S1/IA/Recherche.pdf" })).toBe("S1/IA");
  expect(coveredBy(selection, { type: "file", id: "bd1", path: "S1/BD/SQL.pdf" })).toBeNull();
  selection = toggle(selection, { type: "folder", id: "S1" }, files);
  expect([...selection.keys()]).toEqual(["folder:S1"]);
  expect([...toggle(selection, { type: "folder", id: "S1" }, files).keys()]).toEqual([]);
});

test("a folder named like the start of another is not covered by it", () => {
  const selection = toggle(new Map(), { type: "folder", id: "S1/I" }, files);
  expect(coveredBy(selection, { type: "file", id: "ia1", path: "S1/IA/Intro.pdf" })).toBeNull();
});

test("search finds folders and files, accents and case ignored", () => {
  expect(search(files, "recherche").files.map(f => f.drive_id)).toEqual(["ia2"]);
  expect(search(files, "ia").folders).toEqual(["S1/IA"]);
  expect(search(files, "ancien").files).toEqual([]);                 // removed from the index
  expect(search(files, "  ")).toEqual({ folders: [], files: [] });
});

test("the library tree can keep removed files too", () => {
  const root = buildTree(files, () => true);
  expect([...root.folders.keys()]).toEqual(["S1", "S2"]);
  expect(root.folders.get("S2").files[0].status).toBe("excluded");
});

test("imported files are added to the scope once, after what was chosen", () => {
  const items = [{ type: "folder", id: "S1/IA", name: "IA", status: "ready" }, { type: "file", id: "bd1" }];
  expect(withFiles(items, ["new1", "bd1", "new1"])).toEqual([
    { type: "folder", id: "S1/IA" }, { type: "file", id: "bd1" }, { type: "file", id: "new1" }]);
  expect(withFiles([], ["new1"])).toEqual([{ type: "file", id: "new1" }]);
});

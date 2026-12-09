import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SourcesSection from "./SourcesSection";
import { api } from "../api";

jest.mock("../api", () => ({
  api: {
    getSources: jest.fn(), addDriveSource: jest.fn(), addLocalSource: jest.fn(), browseFolders: jest.fn(), removeSource: jest.fn(),
    pickFolder: jest.fn(),
  },
}));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const MAIN = { id: "drive", kind: "drive", name: "Google Drive", location: "abc", main: true, files: 32 };
const PC = { id: "local-1", kind: "local", name: "Cours S2", location: "C:\Users\me\Cours S2", main: false, files: 2 };

let container;
let root;
beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const click = async (el) => { await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true }))); await flush(); };
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim() === text || b.title === text);
const show = async (props = {}) => { await act(async () => root.render(<SourcesSection {...props} />)); await flush(); };

test("the sources are listed; the main Drive folder cannot be removed", async () => {
  api.getSources.mockResolvedValue([MAIN, PC]);
  await show();
  const rows = [...container.querySelectorAll(".src-row")];
  expect(rows.map(r => r.querySelector(".src-name").textContent)).toEqual(["Google Drive", "Cours S2"]);
  expect(rows[0].textContent).toContain("32 files");
  expect(rows[0].querySelector("button")).toBeNull();
  expect(rows[1].textContent).toContain("C:\Users\me\Cours S2");
});

test("a source is removed after a confirmation", async () => {
  api.getSources.mockResolvedValueOnce([MAIN, PC]).mockResolvedValue([MAIN]);
  api.removeSource.mockResolvedValue({ id: "local-1", files: 0, later: true });
  const onChanged = jest.fn();
  await show({ onChanged });
  await click(button("Remove Cours S2"));
  expect(api.removeSource).not.toHaveBeenCalled();
  expect(container.textContent).toContain("The folder itself is not touched");
  await click(button("Remove"));
  expect(api.removeSource).toHaveBeenCalledWith("local-1");
  expect(onChanged).toHaveBeenCalled();
  expect(container.querySelectorAll(".src-row")).toHaveLength(1);
  expect(container.textContent).toContain("Cours S2 removed. Its passages leave the index when the current sync ends.");
});

test("a folder of this computer is chosen in the system's folder window", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  let choose;
  api.pickFolder.mockReturnValue(new Promise(resolve => { choose = resolve; }));
  api.addLocalSource.mockResolvedValue(PC);
  const onChanged = jest.fn();
  await show({ onChanged });
  await click(button("Folder of this computer"));
  expect(container.textContent).toContain("Choose a folder in the window that opened");
  await act(async () => choose({ available: true, path: "C:\\Users\\me\\Cours S2" }));
  await flush();
  expect(api.addLocalSource).toHaveBeenCalledWith("C:\\Users\\me\\Cours S2");
  expect(onChanged).toHaveBeenCalled();
  expect(container.textContent).toContain("Cours S2 added");
  expect(api.browseFolders).not.toHaveBeenCalled();
});

test("closing the folder window adds nothing", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.pickFolder.mockResolvedValue({ available: true, path: null });
  await show();
  await click(button("Folder of this computer"));
  expect(api.addLocalSource).not.toHaveBeenCalled();
  expect(container.querySelector(".src-folders")).toBeNull();
});

test("without a folder window (Docker), the folder is chosen in the app's browser", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.pickFolder.mockResolvedValue({ available: false, path: null });
  api.browseFolders.mockImplementation(async (path) => (path
    ? { path, parent: "C:\Users\me", folders: [], documents: 3 }
    : { path: "C:\Users\me", parent: "C:\Users", folders: [{ name: "Cours S2", path: "C:\Users\me\Cours S2" }], documents: 0 }));
  api.addLocalSource.mockResolvedValue(PC);
  const onChanged = jest.fn();
  await show({ onChanged });
  await click(button("Folder of this computer"));
  expect(container.querySelector(".src-path code").textContent).toBe("C:\Users\me");
  await click([...container.querySelectorAll(".src-folders button")][0]);
  expect(api.browseFolders).toHaveBeenLastCalledWith("C:\Users\me\Cours S2");
  expect(container.textContent).toContain("3 documents directly in this folder");
  await click(button("Add this folder"));
  expect(api.addLocalSource).toHaveBeenCalledWith("C:\Users\me\Cours S2");
  expect(onChanged).toHaveBeenCalled();
  expect(container.textContent).toContain("Cours S2 added");
  expect(container.querySelector(".src-folders")).toBeNull();
});

test("a Drive link that is refused says why", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.addDriveSource.mockRejectedValue(new Error("This link opens a file, not a folder."));
  await show();
  await click(button("Drive folder"));
  const input = container.querySelector("input");
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { setter.call(input, "https://drive.google.com/file/d/xyz"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => container.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  await flush();
  expect(api.addDriveSource).toHaveBeenCalledWith("https://drive.google.com/file/d/xyz");
  expect(container.textContent).toContain("This link opens a file, not a folder.");
});

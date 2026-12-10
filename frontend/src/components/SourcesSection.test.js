import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SourcesSection from "./SourcesSection";
import { api } from "../api";

jest.mock("../api", () => ({
  api: {
    getSources: jest.fn(), addDriveSource: jest.fn(), addLocalSource: jest.fn(), browseFolders: jest.fn(), removeSource: jest.fn(),
    pickFolder: jest.fn(), getAccounts: jest.fn(), connectAccount: jest.fn(), removeAccount: jest.fn(), getDriveFolders: jest.fn(),
  },
}));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const MAIN = { id: "drive", kind: "drive", name: "Google Drive", location: "abc", main: true, files: 32 };
const PC = { id: "local-1", kind: "local", name: "Cours S2", location: "C:\Users\me\Cours S2", main: false, files: 2 };

let container;
let root;
const ACCOUNTS = {
  accounts: [{ id: "main", email: "ecole@univ.ma", main: true, state: "connected", message: null, sources: ["Google Drive"] }],
  connecting: false, connected: null, error: null,
};

beforeEach(() => {
  jest.clearAllMocks();
  api.getAccounts.mockResolvedValue(ACCOUNTS);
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
  const rows = [...container.querySelectorAll(".src-sources .src-row")];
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
  expect(container.querySelectorAll(".src-sources .src-row")).toHaveLength(1);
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
  api.getDriveFolders.mockResolvedValue({ folders: [] });
  api.addDriveSource.mockRejectedValue(new Error("This link opens a file, not a folder."));
  await show();
  await click(button("Drive folder"));
  const input = container.querySelector(".drv-link input");
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { setter.call(input, "https://drive.google.com/file/d/xyz"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => container.querySelector(".drv-link").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  await flush();
  expect(api.addDriveSource).toHaveBeenCalledWith("https://drive.google.com/file/d/xyz", null, "main");
  expect(container.textContent).toContain("This link opens a file, not a folder.");
});

const RUNNING = {
  state: "reading", total: 3, done: 1, errors: 0, up_to_date: 5, error: null, more_waiting: 0,
  files: [
    { id: "b", name: "Scan.pdf", path: "Cours S2/Scan.pdf", state: "reading", error: null, ocr: { file: "Scan.pdf", page: 3, pages: 37 } },
    { id: "c", name: "TD.pdf", path: "Cours S2/TD.pdf", state: "waiting", error: null },
    { id: "a", name: "tcp.txt", path: "Cours S2/tcp.txt", state: "indexed", error: null },
  ],
};

test("a source being indexed shows its bar, and its files on demand", async () => {
  api.getSources.mockResolvedValue([MAIN, { ...PC, progress: RUNNING }]);
  await show();
  const row = container.querySelectorAll(".src-sources .src-row")[1];
  expect(row.textContent).toContain("Indexing · 1 / 3");
  expect(row.querySelector("[role=progressbar] .os-meter-fill").style.width).toBe("33%");
  expect(row.querySelector(".src-files")).toBeNull();

  await click(button("Details"));
  const files = [...row.querySelectorAll(".src-file")];
  expect(files.map(f => f.className.split("--")[1])).toEqual(["reading", "waiting", "indexed"]);
  expect(files[0].textContent).toContain("OCR · page 3 / 37");
  expect(files[0].querySelector("svg").getAttribute("class")).toContain("st-spin");
});

test("the bar is full at the end, a failure is said", async () => {
  api.getSources.mockResolvedValue([MAIN, {
    ...PC,
    progress: { ...RUNNING, state: "done", done: 3, errors: 1, files: [
      { id: "b", name: "Scan.pdf", path: "Cours S2/Scan.pdf", state: "error", error: "damaged file" }] },
  }]);
  await show();
  const row = container.querySelectorAll(".src-sources .src-row")[1];
  expect(row.textContent).toContain("Done · 3 read, 1 failed");
  expect(row.querySelector(".os-meter-fill").style.width).toBe("100%");
  await click(button("Details"));
  expect(row.querySelector(".src-file--error").textContent).toContain("damaged file");
});

test("a source that cannot be read says why, without a bar", async () => {
  api.getSources.mockResolvedValue([MAIN, {
    ...PC, progress: { ...RUNNING, state: "error", error: "The folder is no longer on this computer.", files: [] },
  }]);
  await show();
  const row = container.querySelectorAll(".src-sources .src-row")[1];
  expect(row.querySelector(".src-progress--error").textContent).toContain("no longer on this computer");
  expect(row.querySelector("[role=progressbar]")).toBeNull();
});

test("a folder added during another sync waits for it, without a bar", async () => {
  api.getSources.mockResolvedValue([MAIN, { ...PC, files: 0, progress: { ...RUNNING, state: "queued", total: 0, done: 0, files: [] } }]);
  await show();
  const row = container.querySelectorAll(".src-sources .src-row")[1];
  expect(row.querySelector(".src-progress--queued").textContent).toContain("as soon as the current sync ends");
  expect(row.querySelector("[role=progressbar]")).toBeNull();
});

test("the sources are read every second while a sync runs", async () => {
  jest.useFakeTimers();
  try {
    api.getSources.mockResolvedValue([MAIN, { ...PC, progress: RUNNING }]);
    await act(async () => root.render(<SourcesSection />));
    await act(async () => { await Promise.resolve(); });
    const before = api.getSources.mock.calls.length;
    await act(async () => { jest.advanceTimersByTime(3000); });
    expect(api.getSources.mock.calls.length - before).toBeGreaterThanOrEqual(3);
  } finally {
    jest.useRealTimers();
  }
});

// ─── Google accounts ─────────────────────────────────────

const TWO = {
  ...ACCOUNTS,
  accounts: [...ACCOUNTS.accounts,
    { id: "acc-1", email: "perso@gmail.com", main: false, state: "connected", message: null, sources: [] }],
};

test("a Drive folder is chosen in the folders of the account picked", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.getAccounts.mockResolvedValue(TWO);
  api.getDriveFolders.mockImplementation(async (account, parent) => ({
    folders: parent === "root" ? [{ id: "f-cours", name: `Cours de ${account}` }] : parent === "shared"
      ? [{ id: "f-groupe", name: "Groupe projet" }] : [{ id: "f-s8", name: "S8" }],
  }));
  api.addDriveSource.mockResolvedValue({ id: "drive-x", name: "S8" });
  await show();
  await click(button("Drive folder"));
  expect(api.getDriveFolders).toHaveBeenLastCalledWith("main", "root");
  expect(button("Add this folder").disabled).toBe(true);                    // a place, not a folder

  await click([...container.querySelectorAll(".drv-chip")][1]);               // the personal account
  expect(api.getDriveFolders).toHaveBeenLastCalledWith("acc-1", "root");
  await click([...container.querySelectorAll(".src-folders button")][0]);
  expect(api.getDriveFolders).toHaveBeenLastCalledWith("acc-1", "f-cours");
  expect(container.querySelector(".drv-trail").textContent).toBe("My DriveCours de acc-1");
  await click([...container.querySelectorAll(".src-folders button")][0]);
  await click(button("Add this folder"));
  expect(api.addDriveSource).toHaveBeenCalledWith("f-s8", null, "acc-1");
  expect(container.textContent).toContain("S8 added");

  await click(button("Drive folder"));
  await click([...container.querySelectorAll(".drv-place")][1]);
  expect(api.getDriveFolders).toHaveBeenLastCalledWith("main", "shared");
  expect(container.textContent).toContain("Groupe projet");
});

test("another Google account is connected from the settings", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.getAccounts.mockResolvedValueOnce(ACCOUNTS).mockResolvedValueOnce({ ...ACCOUNTS, connecting: true })
    .mockResolvedValue({ ...TWO, connected: "perso@gmail.com" });
  api.connectAccount.mockResolvedValue({ started: true });
  await show();
  expect(container.querySelector(".drv-block").textContent).toContain("ecole@univ.ma");
  await click(button("Connect another Google account"));
  expect(api.connectAccount).toHaveBeenCalled();
  expect(container.textContent).toContain("Choose the account on Google's page");
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 1100)); });
  expect(container.textContent).toContain("perso@gmail.com is connected");
});

test("an account is removed after a confirmation, the main one cannot be", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.getAccounts.mockResolvedValueOnce(TWO).mockResolvedValue(ACCOUNTS);
  api.removeAccount.mockResolvedValue(null);
  await show();
  const rows = [...container.querySelectorAll(".drv-block .src-row")];
  expect(rows[0].querySelector("button")).toBeNull();
  await click(button("Remove perso@gmail.com"));
  await click(button("Remove"));
  expect(api.removeAccount).toHaveBeenCalledWith("acc-1");
  expect(container.textContent).toContain("perso@gmail.com removed from OStudy.");
  expect(container.querySelectorAll(".drv-block .src-row")).toHaveLength(1);
});

test("an account to reconnect says so", async () => {
  api.getSources.mockResolvedValue([MAIN]);
  api.getAccounts.mockResolvedValue({ ...ACCOUNTS, accounts: [{ ...TWO.accounts[1], state: "not_authorized", message: "Revoked." }] });
  api.connectAccount.mockResolvedValue({ started: true });
  await show();
  expect(container.querySelector(".drv-warn").textContent).toContain("Revoked.");
  await click(button("Reconnect"));
  expect(api.connectAccount).toHaveBeenCalled();
});

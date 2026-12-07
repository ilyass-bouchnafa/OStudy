import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { MAX_FILES_PER_BATCH, describe as describeItem, runPool, summary, triage } from "./imports";
import { useImports } from "./useImports";
import { api } from "./api";

jest.mock("./api", () => ({ api: { upload: jest.fn(), getImports: jest.fn() } }));

const file = (name, size = 10, lastModified = 1) => ({ name, size, lastModified });

test("unsupported, empty, repeated and extra files are refused before sending", () => {
  const many = Array.from({ length: MAX_FILES_PER_BATCH + 2 }, (_, i) => file(`c${i}.pdf`));
  const { accepted, refused } = triage([file("a.exe"), file("vide.txt", 0), file("A.PDF"), file("A.PDF"), ...many]);
  expect(accepted).toHaveLength(MAX_FILES_PER_BATCH);
  expect(accepted[0].name).toBe("A.PDF");
  expect(refused.map(r => r.file.name)).toEqual(["a.exe", "vide.txt", `c${MAX_FILES_PER_BATCH - 1}.pdf`, `c${MAX_FILES_PER_BATCH}.pdf`, `c${MAX_FILES_PER_BATCH + 1}.pdf`]);
  expect(refused[0].error).toContain("Unsupported format (.exe)");
  expect(refused[2].error).toContain("second batch");
  expect(triage([file("gros.pdf", 3 * 1048576)], 1048576).refused[0].error).toContain("Too large");
});

test("the pool never runs more tasks at once than its limit", async () => {
  let running = 0;
  let peak = 0;
  const done = [];
  await runPool([1, 2, 3, 4, 5, 6, 7], 3, async (n) => {
    running += 1;
    peak = Math.max(peak, running);
    await new Promise(r => setTimeout(r, 5));
    running -= 1;
    done.push(n);
  });
  expect(peak).toBe(3);
  expect(done.sort()).toEqual([1, 2, 3, 4, 5, 6, 7]);
});

test("each state is described for the user", () => {
  expect(describeItem({ status: "indexed", chunks: 12 })).toBe("Indexed · 12 passages");
  expect(describeItem({ status: "duplicate", duplicateOf: "S1/IA.pdf" })).toBe("Already in your documents: S1/IA.pdf");
  expect(describeItem({ status: "error", error: "Too large" })).toBe("Too large");
  expect(summary([{ status: "indexed" }, { status: "indexing" }])).toBe("Importing 2 files · 1 done");
  expect(summary([{ status: "indexed" }, { status: "error" }])).toBe("Import finished · 1 failed");
});

// ── The hook, with a fake server ─────────────────────────────────────────────

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

test("a batch is sent, followed until indexed, and the document list is refreshed", async () => {
  jest.useFakeTimers();
  let n = 0;
  api.upload.mockImplementation(async (f) => (f.name === "copie.pdf"
    ? { job_id: "j0", status: "duplicate", duplicate_of: "IA.pdf", chunks: 0 }
    : { job_id: `j${++n}`, status: "queued", chunks: 0 }));
  api.getImports.mockResolvedValue([{ job_id: "j1", status: "indexed", chunks: 4 }, { job_id: "j2", status: "indexing" }]);
  const onChange = jest.fn();
  let hook;
  function Probe() { hook = useImports(onChange); return null; }
  const root = createRoot(document.createElement("div"));
  await act(async () => { root.render(<Probe />); });

  await act(async () => { await hook.addFiles([file("a.pdf"), file("b.pdf"), file("copie.pdf"), file("x.exe")]); });
  const byName = () => Object.fromEntries(hook.items.map(i => [i.name, i.status]));
  expect(byName()).toEqual({ "a.pdf": "queued", "b.pdf": "queued", "copie.pdf": "duplicate", "x.exe": "error" });
  expect(onChange).toHaveBeenCalled();                      // queued files appear in the list
  onChange.mockClear();

  await act(async () => { jest.advanceTimersByTime(1600); });
  expect(byName()["a.pdf"]).toBe("indexed");
  expect(byName()["b.pdf"]).toBe("indexing");
  expect(hook.items.find(i => i.name === "a.pdf").chunks).toBe(4);
  expect(onChange).toHaveBeenCalledTimes(1);                // a file finished: list refreshed

  act(() => hook.clearFinished());
  expect(Object.keys(byName())).toEqual(["b.pdf"]);
  act(() => root.unmount());
  jest.useRealTimers();
});

test("a failed upload is shown on its own line and does not stop the others", async () => {
  api.upload.mockImplementation(async (f) => {
    if (f.name === "refuse.pdf") throw new Error("Google Drive refused to add the file");
    return { job_id: "ok", status: "duplicate", chunks: 0 };
  });
  let hook;
  function Probe() { hook = useImports(() => {}); return null; }
  const root = createRoot(document.createElement("div"));
  await act(async () => { root.render(<Probe />); });
  await act(async () => { await hook.addFiles([file("refuse.pdf"), file("b.pdf")]); });
  const refused = hook.items.find(i => i.name === "refuse.pdf");
  expect(refused.status).toBe("error");
  expect(refused.error).toContain("refused");
  expect(hook.items.find(i => i.name === "b.pdf").status).toBe("duplicate");
  act(() => root.unmount());
});

test("a batch tells what each sent file became, to use it in the conversation", async () => {
  api.upload.mockImplementation(async (f) => {
    if (f.name === "refuse.pdf") throw new Error("Google Drive refused to add the file");
    if (f.name === "copie.pdf") return { job_id: "d", status: "duplicate", drive_id: "old1", duplicate_of: "IA.pdf" };
    return { job_id: "n", status: "queued", drive_id: "new1" };
  });
  let hook;
  function Probe() { hook = useImports(() => {}); return null; }
  const root = createRoot(document.createElement("div"));
  await act(async () => { root.render(<Probe />); });
  let results;
  await act(async () => { results = await hook.addFiles([file("a.pdf"), file("copie.pdf"), file("refuse.pdf"), file("x.exe")]); });
  const byName = Object.fromEntries(results.map(r => [r.name, r.drive_id]));
  expect(byName).toEqual({ "a.pdf": "new1", "copie.pdf": "old1", "refuse.pdf": null });   // x.exe was never sent
  act(() => root.unmount());
});

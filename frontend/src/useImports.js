import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { ACTIVE, ON_SERVER, UPLOAD_CONCURRENCY, runPool, triage } from "./imports";

const POLL_MS = 1500;
const AUTO_CLEAR_MS = 8000;      // a batch that went well disappears by itself

// State of the files being imported, from the selection to their indexing.
// onChange is called when the list of documents changed on the server.
export function useImports(onChange) {
  const [items, setItems] = useState([]);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const itemsRef = useRef(items);
  itemsRef.current = items;

  const update = useCallback((key, patch) => {
    setItems(prev => prev.map(i => (i.key === key ? { ...i, ...patch } : i)));
  }, []);

  const addFiles = useCallback(async (fileList) => {
    const { accepted, refused } = triage(Array.from(fileList || []));
    const stamp = Date.now();
    const make = (file, n, extra) => ({ key: `${stamp}-${n}-${file.name}`, name: file.name, chunks: 0, ...extra });
    const queued = accepted.map((file, n) => ({ file, ...make(file, n, { status: "waiting" }) }));
    const rejected = refused.map(({ file, error }, n) => make(file, accepted.length + n, { status: "error", error }));
    setItems(prev => [...queued.map(({ file, ...item }) => item), ...rejected, ...prev]);

    // What each sent file became: its document (drive_id) unless it failed
    const results = [];
    await runPool(queued, UPLOAD_CONCURRENCY, async ({ file, key }) => {
      update(key, { status: "uploading" });
      try {
        const job = await api.upload(file);
        update(key, { status: job.status, jobId: job.job_id, chunks: job.chunks || 0,
                      duplicateOf: job.duplicate_of, error: job.error });
        results.push({ name: file.name, status: job.status, drive_id: job.drive_id || null });
        if (ON_SERVER.has(job.status)) onChangeRef.current?.();
      } catch (err) {
        update(key, { status: "error", error: err.message });
        results.push({ name: file.name, status: "error", drive_id: null });
      }
    });
    return results;
  }, [update]);

  // Follows the indexing done in the background by the server
  const tracking = items.some(i => ON_SERVER.has(i.status));
  useEffect(() => {
    if (!tracking) return undefined;
    const timer = setInterval(async () => {
      let jobs;
      try { jobs = await api.getImports(); } catch { return; }
      const byId = new Map(jobs.map(j => [j.job_id, j]));
      // A new status, or one more scanned page read
      const moved = (i) => {
        const job = i.jobId && byId.get(i.jobId);
        return job && (job.status !== i.status || job.ocr?.page !== i.ocr?.page) ? job : null;
      };
      const current = itemsRef.current;
      if (!current.some(moved)) return;
      const finished = current.some(i => { const job = moved(i); return job && !ACTIVE.has(job.status); });
      setItems(prev => prev.map(i => {
        const job = moved(i);
        return job ? { ...i, status: job.status, chunks: job.chunks || 0, error: job.error, ocr: job.ocr || null } : i;
      }));
      if (finished) onChangeRef.current?.();     // the document list shows the new statuses
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [tracking]);

  // Everything indexed without a problem: the panel clears itself after a moment
  const allGood = items.length > 0 && items.every(i => i.status === "indexed");
  useEffect(() => {
    if (!allGood) return undefined;
    const timer = setTimeout(() => setItems([]), AUTO_CLEAR_MS);
    return () => clearTimeout(timer);
  }, [allGood]);

  const dismiss = useCallback((key) => setItems(prev => prev.filter(i => i.key !== key)), []);
  const clearFinished = useCallback(() => setItems(prev => prev.filter(i => ACTIVE.has(i.status))), []);

  return { items, addFiles, dismiss, clearFinished };
}

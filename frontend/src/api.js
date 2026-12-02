const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

const handle = async (res) => {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    // Validation errors (422) list each invalid field
    const detail = Array.isArray(err.detail) ? err.detail.map(d => d.msg).join("; ") : err.detail;
    throw new Error(detail || "Request failed");
  }
  return res.json();
};

export const api = {
  health: () => fetch(`${BASE}/health`).then(handle),

  chat: (payload) =>
    fetch(`${BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),

  getFiles: () => fetch(`${BASE}/files`).then(handle),

  transcribe: (audioBlob) => {
    const form = new FormData();
    form.append("audio", audioBlob, "recording.webm");
    return fetch(`${BASE}/transcribe`, { method: "POST", body: form }).then(handle);
  },

  upload: (file) => {
    const form = new FormData();
    form.append("file", file);
    return fetch(`${BASE}/upload`, { method: "POST", body: form }).then(handle);
  },

  // Starts a background sync (202); progress is read from syncStatus()
  sync: () => fetch(`${BASE}/sync`, { method: "POST" }).then(handle),
  syncStatus: () => fetch(`${BASE}/sync/status`).then(handle),

  clearMemory: (threadId) =>
    fetch(`${BASE}/clear`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id: threadId }),
    }).then(handle),

  // Deletes a question and its answer (ids from /chat or /history)
  deleteMessages: (threadId, ids) =>
    fetch(`${BASE}/messages/delete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id: threadId, ids }),
    }).then(handle),

  // Removes a file from the index and from later syncs (it stays in Drive)
  excludeFile: (driveId) => fetch(`${BASE}/files/${encodeURIComponent(driveId)}`, { method: "DELETE" }).then(handle),
  restoreFile: (driveId) =>
    fetch(`${BASE}/files/${encodeURIComponent(driveId)}/restore`, { method: "POST" }).then(handle),

  getThreads: () => fetch(`${BASE}/threads`).then(handle),
  getHistory: (threadId) => fetch(`${BASE}/history/${encodeURIComponent(threadId)}`).then(handle),
};

// Link to a file in Google Drive (the Drive viewer opens at the first page)
export const driveUrl = (driveId) => `https://drive.google.com/file/d/${encodeURIComponent(driveId)}/view`;

import { t } from "./i18n";

const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

const handle = async (res) => {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    // Validation errors (422) list each invalid field
    const detail = Array.isArray(err.detail) ? err.detail.map(d => d.msg).join("; ") : err.detail;
    throw new Error(detail || t("Request failed"));
  }
  return res.json();
};

// A file sent back (Word export): errors read like the others
const handleFile = async (res) => {
  if (!res.ok) await handle(res);
  return res.blob();
};

const sendJson = (method, path, body) =>
  fetch(`${BASE}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then(handle);

export const api = {
  health: () => fetch(`${BASE}/health`).then(handle),

  chat: (payload) =>
    fetch(`${BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),

  // The same answer read as it is written: onEvent gets each stage and the text so far.
  // Resolves with the final answer; aborting the signal stops it (nothing is saved).
  chatStream: async (payload, onEvent, signal) => {
    const res = await fetch(`${BASE}/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    });
    if (!res.ok) await handle(res);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines.filter(l => l.trim())) {
        const event = JSON.parse(line);
        if (event.type === "done") return event;
        if (event.type === "error") throw new Error(event.message || t("Request failed"));
        onEvent(event);
      }
      if (done) throw new Error(t("The answer was cut off. Try again."));
    }
  },

  getFiles: () => fetch(`${BASE}/files`).then(handle),

  // Content of a DOCX, PPTX, TXT or MD file for the built-in viewer
  getFileView: (driveId) => fetch(`${BASE}/files/${encodeURIComponent(driveId)}/view`).then(handle),

  transcribe: (audioBlob) => {
    const form = new FormData();
    form.append("audio", audioBlob, "recording.webm");
    return fetch(`${BASE}/transcribe`, { method: "POST", body: form }).then(handle);
  },

  // One file per request; the server indexes it in the background (state: getImports)
  upload: (file) => {
    const form = new FormData();
    form.append("file", file);
    return fetch(`${BASE}/upload`, { method: "POST", body: form }).then(handle);
  },

  getImports: () => fetch(`${BASE}/imports`).then(handle),

  // Documents a conversation searches (items empty: all documents)
  getScope: (threadId) => fetch(`${BASE}/threads/${encodeURIComponent(threadId)}/scope`).then(handle),
  setScope: (threadId, items) => sendJson("PUT", `/threads/${encodeURIComponent(threadId)}/scope`, { items }),

  // Starts a background sync (202); progress is read from syncStatus()
  sync: () => fetch(`${BASE}/sync`, { method: "POST" }).then(handle),
  syncStatus: () => fetch(`${BASE}/sync/status`).then(handle),

  // Opens Google's consent page in the browser of the server's machine; progress: health().drive
  connectDrive: () => fetch(`${BASE}/drive/connect`, { method: "POST" }).then(handle),
  // Sources: the main Drive folder (.env), added Drive folders, folders of this computer
  getSources: () => fetch(`${BASE}/sources`).then(handle),
  addDriveSource: (link, name, account) => sendJson("POST", "/sources/drive", { link, name: name || null, account: account || null }),
  // Google accounts: each Drive folder is read with its own
  getAccounts: () => fetch(`${BASE}/accounts`).then(handle),
  connectAccount: () => fetch(`${BASE}/accounts/connect`, { method: "POST" }).then(handle),
  removeAccount: (id) => fetch(`${BASE}/accounts/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),
  getDriveFolders: (account, parent) =>
    fetch(`${BASE}/accounts/${encodeURIComponent(account)}/folders?parent=${encodeURIComponent(parent || "root")}`).then(handle),
  addLocalSource: (path, name) => sendJson("POST", "/sources/local", { path, name: name || null }),
  pickFolder: () => fetch(`${BASE}/sources/pick-folder`, { method: "POST" }).then(handle),
  browseFolders: (path) => fetch(`${BASE}/sources/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`).then(handle),
  removeSource: (id) => fetch(`${BASE}/sources/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),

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

  // Runs a skill: { thread_id, skill, topic } (no topic: the conversation's documents)
  study: (payload) => sendJson("POST", "/study", payload),
  // A full reading: the pieces of the course, then their notes one by one (kept by the server)
  studyPlan: (payload) => sendJson("POST", "/study/plan", payload),
  studyRead: (payload) => sendJson("POST", "/study/read", payload),

  // A result as a Word document: { title, content (Markdown), sources }
  exportDocx: (payload) => fetch(`${BASE}/export/docx`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  }).then(handleFile),

  // Skills library: built-in ones can only be (de)activated; the user's own are edited and deleted
  getSkills: () => fetch(`${BASE}/skills`).then(handle),
  createSkill: (draft) => sendJson("POST", "/skills", draft),
  updateSkill: (id, draft) => sendJson("PUT", `/skills/${encodeURIComponent(id)}`, draft),
  deleteSkill: (id) => fetch(`${BASE}/skills/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),
  setSkillActive: (id, active) => sendJson("PUT", `/skills/${encodeURIComponent(id)}/active`, { active }),
  // Runs a draft in this conversation without saving anything
  trySkill: (draft, threadId, topic) => sendJson("POST", "/skills/try", { ...draft, thread_id: threadId, topic: topic || null }),

  // Rating of an answer: "up", "down" or null (removed), with an optional comment
  rateAnswer: (threadId, messageId, rating, comment) =>
    sendJson("PUT", `/messages/${messageId}/feedback`, { thread_id: threadId, rating, comment: comment || null }),

  // Removes a file from the index and from later syncs (it stays in Drive)
  excludeFile: (driveId) => fetch(`${BASE}/files/${encodeURIComponent(driveId)}`, { method: "DELETE" }).then(handle),
  // A past exam (true), not one (false), or from its name (null): used by Exam questions
  markExam: (driveId, exam) => sendJson("PUT", `/files/${encodeURIComponent(driveId)}/exam`, { exam }),
  // course: { type: "auto" | "folder" | "file" | "none", id }
  setExamCourse: (driveId, course) => sendJson("PUT", `/files/${encodeURIComponent(driveId)}/exam-course`, course),
  suggestExamCourse: (driveId) => fetch(`${BASE}/files/${encodeURIComponent(driveId)}/exam-course/suggestion`).then(handle),
  restoreFile: (driveId) =>
    fetch(`${BASE}/files/${encodeURIComponent(driveId)}/restore`, { method: "POST" }).then(handle),

  // Settings: API keys are sent, never received back (only a masked hint)
  getSettings: () => fetch(`${BASE}/settings`).then(handle),
  // Local mode: every answer by an Ollama model on this computer
  getLocalMode: () => fetch(`${BASE}/settings/local`).then(handle),
  setLocalMode: (enabled, model) => sendJson("PUT", "/settings/local", { enabled, model: model || null }),
  pullLocalModel: (model) => sendJson("POST", "/settings/local/pull", { model }),
  saveKey: (provider, apiKey) => sendJson("PUT", `/settings/keys/${provider}`, { api_key: apiKey }),
  deleteKey: (provider) => fetch(`${BASE}/settings/keys/${provider}`, { method: "DELETE" }).then(handle),
  // apiKey omitted: tests the saved key
  testKey: (provider, apiKey) => sendJson("POST", `/settings/keys/${provider}/test`, apiKey ? { api_key: apiKey } : {}),
  saveModels: (models, reasoning = {}) => sendJson("PUT", "/settings/models", { models, reasoning }),
  saveFallback: (order, models) => sendJson("PUT", "/settings/fallback", { order, models }),
  getUsage: (days = 7) => fetch(`${BASE}/settings/usage?days=${days}`).then(handle),

  getThreads: () => fetch(`${BASE}/threads`).then(handle),
  getHistory: (threadId) => fetch(`${BASE}/history/${encodeURIComponent(threadId)}`).then(handle),
};

// The file as PDF, for the built-in viewer
export const fileContentUrl = (driveId) => `${BASE}/files/${encodeURIComponent(driveId)}/content`;

// Link to a file in Google Drive (the Drive viewer opens at the first page)
export const driveUrl = (driveId) => `https://drive.google.com/file/d/${encodeURIComponent(driveId)}/view`;

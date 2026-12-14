import { t } from "./i18n";

const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

// Every call carries the session cookie (HttpOnly: never read here)
const call = (url, options = {}) => fetch(url, { credentials: "include", ...options });

// The session ended (signed out elsewhere, expired): the app goes back to the sign-in page
export const SIGNED_OUT_EVENT = "ostudy:signed-out";

const handle = async (res) => {
  if (res.status === 401 && !(res.url || "").includes("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    // Validation errors (422) list each invalid field
    const detail = Array.isArray(err.detail) ? err.detail.map(d => d.msg).join("; ") : err.detail;
    const error = new Error(detail || t("Request failed"));
    error.code = err.code;
    error.status = res.status;
    throw error;
  }
  return res.json();
};

// A file sent back (Word export): errors read like the others
const handleFile = async (res) => {
  if (!res.ok) await handle(res);
  return res.blob();
};

const sendJson = (method, path, body) =>
  call(`${BASE}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then(handle);

export const api = {
  // Accounts (backend/accounts_routes.py)
  authMethods: () => call(`${BASE}/auth/methods`).then(handle),
  me: () => call(`${BASE}/auth/me`).then(handle),
  register: (body) => sendJson("POST", "/auth/register", body),
  login: (body) => sendJson("POST", "/auth/login", body),
  logout: () => sendJson("POST", "/auth/logout", {}),
  googleSignInUrl: () => `${BASE}/auth/google/start`,
  // The account from the settings
  updateProfile: (name) => sendJson("PATCH", "/auth/me", { name }),
  photoUrl: (version) => `${BASE}/auth/me/photo?v=${encodeURIComponent(version || "")}`,
  uploadPhoto: (file) => {
    const form = new FormData();
    form.append("file", file);
    return call(`${BASE}/auth/me/photo`, { method: "PUT", body: form }).then(handle);
  },
  removePhoto: () => call(`${BASE}/auth/me/photo`, { method: "DELETE" }).then(handle),
  changePassword: (current, next) => sendJson("POST", "/auth/password", { current: current || null, new: next }),
  getSessions: () => call(`${BASE}/auth/sessions`).then(handle),
  endSession: (id) => call(`${BASE}/auth/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),
  endOtherSessions: () => sendJson("POST", "/auth/sessions/end-others", {}),
  deleteAccount: (confirmation) => sendJson("POST", "/auth/delete", { confirmation }),
  // E-mails: address check, forgotten password
  sendVerification: (lang) => sendJson("POST", "/auth/verify/send", { lang }),
  verifyEmail: (token) => sendJson("POST", "/auth/verify", { token }),
  requestReset: (email, lang) => sendJson("POST", "/auth/reset/request", { email, lang }),
  resetPassword: (token, password) => sendJson("POST", "/auth/reset", { token, password }),

  health: () => call(`${BASE}/health`).then(handle),

  chat: (payload) =>
    call(`${BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),

  // The same answer read as it is written: onEvent gets each stage and the text so far.
  // Resolves with the final answer; aborting the signal stops it (nothing is saved).
  chatStream: async (payload, onEvent, signal) => {
    const res = await call(`${BASE}/chat/stream`, {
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

  getFiles: () => call(`${BASE}/files`).then(handle),

  // Content of a DOCX, PPTX, TXT or MD file for the built-in viewer
  getFileView: (driveId) => call(`${BASE}/files/${encodeURIComponent(driveId)}/view`).then(handle),

  transcribe: (audioBlob) => {
    const form = new FormData();
    form.append("audio", audioBlob, "recording.webm");
    return call(`${BASE}/transcribe`, { method: "POST", body: form }).then(handle);
  },

  // One file per request; the server indexes it in the background (state: getImports)
  upload: (file) => {
    const form = new FormData();
    form.append("file", file);
    return call(`${BASE}/upload`, { method: "POST", body: form }).then(handle);
  },

  getImports: () => call(`${BASE}/imports`).then(handle),

  // Documents a conversation searches (items empty: all documents)
  getScope: (threadId) => call(`${BASE}/threads/${encodeURIComponent(threadId)}/scope`).then(handle),
  setScope: (threadId, items) => sendJson("PUT", `/threads/${encodeURIComponent(threadId)}/scope`, { items }),

  // Starts a background sync (202); progress is read from syncStatus()
  sync: () => call(`${BASE}/sync`, { method: "POST" }).then(handle),
  syncStatus: () => call(`${BASE}/sync/status`).then(handle),

  // Opens Google's consent page in the browser of the server's machine; progress: health().drive
  connectDrive: () => call(`${BASE}/drive/connect`, { method: "POST" }).then(handle),
  // Sources: the main Drive folder (.env), added Drive folders, folders of this computer
  getSources: () => call(`${BASE}/sources`).then(handle),
  addDriveSource: (link, name, account) => sendJson("POST", "/sources/drive", { link, name: name || null, account: account || null }),
  // Google accounts: each Drive folder is read with its own
  getAccounts: () => call(`${BASE}/accounts`).then(handle),
  connectAccount: () => call(`${BASE}/accounts/connect`, { method: "POST" }).then(handle),
  removeAccount: (id) => call(`${BASE}/accounts/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),
  getDriveFolders: (account, parent) =>
    call(`${BASE}/accounts/${encodeURIComponent(account)}/folders?parent=${encodeURIComponent(parent || "root")}`).then(handle),
  addLocalSource: (path, name) => sendJson("POST", "/sources/local", { path, name: name || null }),
  pickFolder: () => call(`${BASE}/sources/pick-folder`, { method: "POST" }).then(handle),
  browseFolders: (path) => call(`${BASE}/sources/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`).then(handle),
  removeSource: (id) => call(`${BASE}/sources/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),

  clearMemory: (threadId) =>
    call(`${BASE}/clear`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id: threadId }),
    }).then(handle),

  // Deletes a question and its answer (ids from /chat or /history)
  deleteMessages: (threadId, ids) =>
    call(`${BASE}/messages/delete`, {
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
  exportDocx: (payload) => call(`${BASE}/export/docx`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  }).then(handleFile),

  // Skills library: built-in ones can only be (de)activated; the user's own are edited and deleted
  getSkills: () => call(`${BASE}/skills`).then(handle),
  createSkill: (draft) => sendJson("POST", "/skills", draft),
  updateSkill: (id, draft) => sendJson("PUT", `/skills/${encodeURIComponent(id)}`, draft),
  deleteSkill: (id) => call(`${BASE}/skills/${encodeURIComponent(id)}`, { method: "DELETE" }).then(handle),
  setSkillActive: (id, active) => sendJson("PUT", `/skills/${encodeURIComponent(id)}/active`, { active }),
  // Runs a draft in this conversation without saving anything
  trySkill: (draft, threadId, topic) => sendJson("POST", "/skills/try", { ...draft, thread_id: threadId, topic: topic || null }),

  // Rating of an answer: "up", "down" or null (removed), with an optional comment
  // What OStudy knows about the student (backend/learner_routes.py)
  questionnaire: () => call(`${BASE}/learner/questionnaire`).then(handle),
  questionnaireShown: () => sendJson("POST", "/learner/questionnaire/shown", {}),
  answerProfile: (question, value) => sendJson("PUT", "/learner/answers", { question, value }),
  skipQuestion: (question) => sendJson("POST", "/learner/questionnaire/skip", { question }),
  skipAllQuestions: () => sendJson("POST", "/learner/questionnaire/skip-all", {}),
  learnerProfile: () => call(`${BASE}/learner/profile`).then(handle),
  // The memory in three layers: traces (L1), facts concluded from them (L2), the profile (L3)
  learnerMemory: () => call(`${BASE}/learner/memory`).then(handle),
  // A note the AI wrote: confirmed, written again (it no longer changes it), or forgotten (never written again)
  confirmNote: (id) => call(`${BASE}/learner/notes/${id}/confirm`, { method: "POST" }).then(handle),
  editNote: (id, text) => call(`${BASE}/learner/notes/${id}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) }).then(handle),
  addNote: (category, text) => sendJson("POST", "/learner/notes", { category, text }),
  forgetNote: (id) => call(`${BASE}/learner/notes/${id}`, { method: "DELETE" }).then(handle),
  confirmAnswer: (question) => sendJson("POST", `/learner/answers/${question}/confirm`, {}),
  // withMessage: the question it was deduced from, and its answer, are deleted too
  forgetAnswer: (question, withMessage = false) =>
    call(`${BASE}/learner/answers/${question}${withMessage ? "?with_message=true" : ""}`, { method: "DELETE" }).then(handle),
  setDeducing: (on) => sendJson("PUT", "/learner/deducing", { on }),
  exportLearner: () => call(`${BASE}/learner/export`).then(handle),
  eraseLearner: () => sendJson("POST", "/learner/erase", {}),

  learnerProgress: () => call(`${BASE}/learner/progress`).then(handle),
  // "I knew it" / "To review" on a flashcard (null: removed), kept as a signal of progress
  markFlashcard: (threadId, messageId, card, mark) =>
    sendJson("POST", "/study/flashcard", { thread_id: threadId, message_id: messageId, card, mark }),

  // "Test me" of the tutor: the answer is checked by the server, first answer only
  answerQuiz: (threadId, messageId, question, choice) =>
    sendJson("POST", "/study/answer", { thread_id: threadId, message_id: messageId, question, choice }),

  // A hint on a question of a quiz or of an exam; the answer to an exam question, corrected
  studyHint: (threadId, messageId, question) =>
    sendJson("POST", "/study/hint", { thread_id: threadId, message_id: messageId, question }),
  answerExam: (threadId, messageId, question, answer, answerSeen) =>
    sendJson("POST", "/study/exam/answer", { thread_id: threadId, message_id: messageId, question, answer, answer_seen: answerSeen }),

  rateAnswer: (threadId, messageId, rating, comment) =>
    sendJson("PUT", `/messages/${messageId}/feedback`, { thread_id: threadId, rating, comment: comment || null }),

  // Removes a file from the index and from later syncs (it stays in Drive)
  excludeFile: (driveId) => call(`${BASE}/files/${encodeURIComponent(driveId)}`, { method: "DELETE" }).then(handle),
  // A past exam (true), not one (false), or from its name (null): used by Exam questions
  markExam: (driveId, exam) => sendJson("PUT", `/files/${encodeURIComponent(driveId)}/exam`, { exam }),
  // course: { type: "auto" | "folder" | "file" | "none", id }
  setExamCourse: (driveId, course) => sendJson("PUT", `/files/${encodeURIComponent(driveId)}/exam-course`, course),
  suggestExamCourse: (driveId) => call(`${BASE}/files/${encodeURIComponent(driveId)}/exam-course/suggestion`).then(handle),
  restoreFile: (driveId) =>
    call(`${BASE}/files/${encodeURIComponent(driveId)}/restore`, { method: "POST" }).then(handle),

  // Settings: API keys are sent, never received back (only a masked hint)
  getSettings: () => call(`${BASE}/settings`).then(handle),
  // Local mode: every answer by an Ollama model on this computer
  getLocalMode: () => call(`${BASE}/settings/local`).then(handle),
  setLocalMode: (enabled, model) => sendJson("PUT", "/settings/local", { enabled, model: model || null }),
  pullLocalModel: (model) => sendJson("POST", "/settings/local/pull", { model }),
  // This computer as a provider: asked once, then its installed models join the order
  allowLocalModels: (allowed) => sendJson("PUT", "/settings/local/allowed", { allowed }),
  addLocalModel: (model) => sendJson("POST", "/settings/local/models", { model }),
  saveKey: (provider, apiKey) => sendJson("PUT", `/settings/keys/${provider}`, { api_key: apiKey }),
  deleteKey: (provider) => call(`${BASE}/settings/keys/${provider}`, { method: "DELETE" }).then(handle),
  // apiKey omitted: tests the saved key
  testKey: (provider, apiKey) => sendJson("POST", `/settings/keys/${provider}/test`, apiKey ? { api_key: apiKey } : {}),
  saveModels: (models, reasoning = {}) => sendJson("PUT", "/settings/models", { models, reasoning }),
  saveFallback: (order, models) => sendJson("PUT", "/settings/fallback", { order, models }),
  // The order of the models, and the models each provider offers (read from it)
  getProviderModels: (provider) => call(`${BASE}/settings/providers/${provider}/models`).then(handle),
  saveChain: (groups) => sendJson("PUT", "/settings/chain", { groups }),
  addChainModel: (provider, model, name) => sendJson("POST", "/settings/chain/models", { provider, model, name: name || null }),
  getUsage: (days = 7) => call(`${BASE}/settings/usage?days=${days}`).then(handle),

  getThreads: () => call(`${BASE}/threads`).then(handle),
  getHistory: (threadId) => call(`${BASE}/history/${encodeURIComponent(threadId)}`).then(handle),
};

// The file as PDF, for the built-in viewer
export const fileContentUrl = (driveId) => `${BASE}/files/${encodeURIComponent(driveId)}/content`;

// Link to a file in Google Drive (the Drive viewer opens at the first page)
export const driveUrl = (driveId) => `https://drive.google.com/file/d/${encodeURIComponent(driveId)}/view`;

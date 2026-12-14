import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { MessageCircle, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, Settings, Trash2, WifiOff } from "lucide-react";
import { api, driveUrl } from "./api";
import { DEFAULT_MODE, lastAnswerMode } from "./answerModes";
import { PDF_FORMATS, VIEWABLE_FORMATS, ViewerContext } from "./viewerContext";
import { withFiles } from "./scopeTree";
import { useImports } from "./useImports";
import ChatWindow from "./components/ChatWindow";
import InputBar from "./components/InputBar";
import DocViewer from "./components/DocViewer";
import DocumentsPanel from "./components/DocumentsPanel";
import ImportTray from "./components/ImportTray";
import ScopeBar from "./components/ScopeBar";
import PdfViewer from "./components/PdfViewer";
import SettingsPanel from "./components/SettingsPanel";
import SettingsPage, { partOf } from "./components/SettingsPage";
import { ProfileCard } from "./components/LearnerProfile";
import { chooseModel, chosenModel } from "./components/ModelChoice";
import { LanguageMenu, ProfileMenu } from "./components/AccountMenu";
import SkillsPanel from "./components/SkillsPanel";
import { DEFAULT_SKILLS } from "./skills";
import SyncBadge from "./components/SyncBadge";
import ExportMenu, { conversationMarkdown } from "./components/ExportMenu";
import { BrandLink } from "./components/Brand";
import { DailyLimit, EmptyState, Notice } from "./components/States";
import Onboarding, { onboardedKey, shouldOnboard } from "./components/Onboarding";
import { useTheme } from "./theme";
import { formatTime, useI18n } from "./i18n";

const NARROW = 820;   // below this width the sidebar overlays the chat

const now = () => formatTime(new Date());

// Background glow following the cursor, at most one style write per frame
function useCursorGlow() {
  useEffect(() => {
    let frame = null;
    const move = (e) => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        document.body.style.setProperty("--cx", e.clientX + "px");
        document.body.style.setProperty("--cy", e.clientY + "px");
        frame = null;
      });
    };
    window.addEventListener("mousemove", move);
    return () => {
      window.removeEventListener("mousemove", move);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);
}

// Development only (removed from the production build): localhost:3000/?preview=states
// shows the system states that are rare to meet for real, with sample values
const PREVIEW_STATES = process.env.NODE_ENV === "development"
  && new URLSearchParams(window.location.search).get("preview") === "states";
const inMinutes = (m) => new Date(Date.now() + m * 60000).toISOString();
const PREVIEW = PREVIEW_STATES ? {
  drive: { state: "not_authorized", message: "Google refused to refresh the Drive token (revoked or expired)." },
  llm: { model: "groq:openai/gpt-oss-20b", provider: "Groq", exhausted: true, back_at: inMinutes(432),
         backup: "OpenRouter (openai/gpt-oss-20b)", requests_limit: 1000, requests_left: 0, requests_reset_at: inMinutes(432) },
  ocr: { file: "Oracle course — scanned.pdf", page: 23, pages: 37 },
} : null;

export default function App({ account = null, onSignOut }) {
  const { t } = useI18n();
  const [messages, setMessages]       = useState([]);
  const [loading, setLoading]         = useState(false);
  const [stage, setStage]             = useState(null);   // step of the answer on its way
  const [mode, setMode]               = useState(DEFAULT_MODE);   // tutor | rag (course only) | direct
  const [syncStatus, setSyncStatus]   = useState("idle"); // idle | syncing | error
  const [files, setFiles]             = useState([]);
  const [filesLoaded, setFilesLoaded] = useState(false);
  const [syncError, setSyncError]     = useState(null);
  const [onboarding, setOnboarding]   = useState(false);
  const [online, setOnline]           = useState(true);
  // Sync state reported by the backend (its own auto-sync thread is the only scheduler)
  const [backendSync, setBackendSync] = useState({ syncing: false, last_time: null });
  const [system, setSystem]           = useState({ drive: null, llm: null });   // Drive link, daily limit
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > NARROW);
  const [threadId, setThreadId]       = useState(() => crypto.randomUUID());
  // The model this conversation imposes (the "+" menu); null: the order of the settings
  const [model, setModel]             = useState(null);
  useEffect(() => { setModel(chosenModel(threadId)); }, [threadId]);
  const handleModel = useCallback((choice) => { chooseModel(threadId, choice); setModel(choice); }, [threadId]);
  const [pastThreads, setPastThreads] = useState([]);
  // Files sent with /upload whose request has not returned yet (Drive upload + indexing)
  const [dragging, setDragging] = useState(false);          // files dragged over the window
  const [scopeView, setScopeView] = useState(null);
  const [studyProgress, setStudyProgress] = useState(null);   // a full reading: which piece is being read         // documents this conversation searches
  const [settingsOpen, setSettingsOpen] = useState(false);
  // The welcome questionnaire, as the server keeps it; its card (the questions left) for an account with documents
  const questionnaireRef = useRef(null);
  const [profileCard, setProfileCard] = useState(null);
  useEffect(() => {
    api.questionnaire().then(q => { questionnaireRef.current = q; }).catch(() => {});
  }, [account?.email]);
  const [settingsPart, setSettingsPart] = useState(() => partOf(window.location.hash));   // the full page, at #settings/<part>
  const settingsFromApp = useRef(false);
  const [skillsOpen, setSkillsOpen] = useState(false);
  const [skills, setSkills] = useState(DEFAULT_SKILLS);      // the library (GET /skills)
  const [viewerSource, setViewerSource] = useState(null);   // cited source open in the built-in viewer
  const loadingRef = useRef(false);
  const abortRef = useRef(null);       // stops the answer being written
  const threadIdRef = useRef(threadId);
  threadIdRef.current = threadId;

  useCursorGlow();
  const { choice: themeChoice, choose: chooseTheme } = useTheme();

  const closeSidebarIfNarrow = () => { if (window.innerWidth <= NARROW) setSidebarOpen(false); };

  // ── Conversations ─────────────────────────────────────────────────────────
  const loadThreads = useCallback(async () => {
    try {
      const data = await api.getThreads();
      setPastThreads(Array.isArray(data) ? data : []);
    } catch {}
  }, []);

  // Read again when an answer is complete: only then is a new conversation saved
  useEffect(() => { if (!loading) loadThreads(); }, [loadThreads, messages.length, loading]);

  const handleNewConversation = useCallback(() => {
    setThreadId(crypto.randomUUID());
    setMessages([]);
    closeSidebarIfNarrow();
  }, []);

  const handleSelectThread = useCallback(async (selectedThreadId) => {
    setThreadId(selectedThreadId);
    closeSidebarIfNarrow();
    try {
      const history = await api.getHistory(selectedThreadId);
      // A conversation reopens in the mode of its last answer
      const reopened = lastAnswerMode(history);
      if (reopened) setMode(reopened);
      // Each answer keeps its question: "Ask in Direct mode" after a refusal re-asks it
      setMessages(history.map((m, i) => ({
        ...m,
        dbId: m.id,
        id: crypto.randomUUID(),
        question: m.role === "assistant" && history[i - 1]?.role === "user" ? history[i - 1].content : undefined,
      })));
    } catch {
      setMessages([]);
    }
  }, []);

  // ── Online check + backend sync state, Drive link, daily limit ────────────
  const checkHealth = useCallback(async () => {
    try {
      const health = await api.health();
      setBackendSync(health.sync || {});
      setSystem({ drive: health.drive || null, llm: health.llm || null });
      setOnline(true);
    } catch {
      setOnline(false);
    }
  }, []);
  // Every 15 s; every 2 s while something moves (a sync, scanned pages, Google's consent page)
  const watching = Boolean(backendSync.syncing) || system.drive?.state === "connecting";
  useEffect(() => {
    checkHealth();
    const t = setInterval(checkHealth, watching ? 2000 : 15000);
    return () => clearInterval(t);
  }, [checkHealth, watching]);

  // ── Files ─────────────────────────────────────────────────────────────────
  const loadFiles = useCallback(async () => {
    try {
      const data = await api.getFiles();
      setFiles(Array.isArray(data) ? data : []);
      setFilesLoaded(true);
    } catch {}
  }, []);

  useEffect(() => { loadFiles(); }, [loadFiles]);

  // First launch with an empty library: the onboarding (once opened, it stays until finished or skipped)
  useEffect(() => {
    if (shouldOnboard({ filesLoaded, files, key: onboardedKey(account) })) setOnboarding(true);
  }, [filesLoaded, files, account]);
  // localhost:3000/#welcome opens it again, whatever the library holds; #sources opens the settings at the sources;
  // #settings/<part> is the full settings page (the browser's Back closes it)
  useEffect(() => {
    const open = () => {
      if (window.location.hash === "#welcome") setOnboarding(true);
      if (window.location.hash === "#sources") setSettingsOpen("sources");
      setSettingsPart(partOf(window.location.hash));
    };
    open();
    window.addEventListener("hashchange", open);
    return () => window.removeEventListener("hashchange", open);
  }, []);

  // A sync started elsewhere (auto-sync, restored file) just finished: refresh the list
  const wasSyncing = useRef(false);
  useEffect(() => {
    if (wasSyncing.current && !backendSync.syncing) loadFiles();
    wasSyncing.current = Boolean(backendSync.syncing);
  }, [backendSync.syncing, loadFiles]);

  const indexedCount = useMemo(() => files.filter(f => f.status === "indexed").length, [files]);

  // ── Manual sync (scheduled syncs run in the backend, not here) ────────────
  const handleSync = useCallback(async () => {
    if (syncStatus === "syncing" || backendSync.syncing) return;
    setSyncStatus("syncing");
    setSyncError(null);
    try {
      // The backend answers at once and syncs in the background: wait for it
      await api.sync();
      let status = await api.syncStatus();
      while (status.syncing) {
        setBackendSync(status);              // scanned pages read so far
        await new Promise(resolve => setTimeout(resolve, 2000));
        status = await api.syncStatus();
      }
      setBackendSync(status);
      await loadFiles();
      if (status.last_result?.errors?.length) throw new Error(status.last_result.errors[0]);
      setSyncStatus("idle");
    } catch (e) {
      setSyncError(e.message || t("The sync failed."));
      setSyncStatus("error");
      setTimeout(() => setSyncStatus("idle"), 4000);
    } finally {
      checkHealth();      // a refused Drive token shows at once
    }
  }, [syncStatus, backendSync.syncing, loadFiles, checkHealth]);

  // "Reconnect Google Drive": Google's page opens in the browser, the state is read from /health
  const handleConnectDrive = useCallback(async () => {
    try {
      await api.connectDrive();
    } catch (e) {
      setSyncError(e.message);
    }
    checkHealth();
  }, [checkHealth]);

  // Drive just connected from the app: its folder is read at once
  const driveWas = useRef(null);
  useEffect(() => {
    const state = system.drive?.state;
    if (driveWas.current === "connecting" && state === "connected") handleSync();
    driveWas.current = state;
  }, [system.drive?.state, handleSync]);

  // ── Send message ──────────────────────────────────────────────────────────
  // modeOverride: "Ask in Direct mode" after a refusal, without switching the input mode.
  // searchAll: "Search all my documents" after a refusal inside the conversation's scope.
  // explainAnyway: tutor mode, a general explanation although the conversation's documents do not cover it.
  // move: tutor mode, a quick-reply button under the last answer (the text is the button's label).
  // inCourse: tutor mode, "is this in my course?" (yes with the pages, or no).
  const handleSend = useCallback(async (text, modeOverride, { searchAll = false, explainAnyway = false, move = null,
                                                              inCourse = false } = {}) => {
    if (!text.trim() || loadingRef.current) return;
    const sendMode = modeOverride || mode;
    // An account that had documents before the questionnaire: asked once, at its first tutor message
    const asked = questionnaireRef.current;
    if (sendMode === "tutor" && asked && !asked.shown && asked.pending.length) {
      questionnaireRef.current = { ...asked, shown: true };
      setProfileCard(asked.pending);
      api.questionnaireShown().catch(() => {});
    }

    const userId = crypto.randomUUID();
    setMessages(prev => [...prev, { id: userId, role: "user", content: text, timestamp: now() }]);
    loadingRef.current = true;
    setLoading(sendMode);

    // The answer shows up as it is written, under one id from the first words to the end
    const answerKey = crypto.randomUUID();
    const upsert = (fields) => setMessages(prev => (prev.some(m => m.id === answerKey)
      ? prev.map(m => (m.id === answerKey ? { ...m, ...fields } : m))
      : [...prev, { id: answerKey, role: "assistant", mode: sendMode, question: text, timestamp: now(), ...fields }]));
    const stopper = new AbortController();
    abortRef.current = stopper;
    setStage(null);

    try {
      const result = await api.chatStream(
        { message: text, mode: sendMode, thread_id: threadId, search_all: searchAll,
          ...(explainAnyway ? { explain_anyway: true } : {}), ...(move ? { move } : {}),
          ...(inCourse ? { in_course: true } : {}),
          ...(model ? { model: model.ref } : {}) },
        (event) => {
          if (event.type === "stage") setStage(event.stage);
          if (event.type === "text") upsert({ content: event.text, sources: event.sources || [], segments: event.segments || null, streaming: true });
        },
        stopper.signal,
      );
      const [questionId, answerId] = result.message_ids || [];
      setMessages(prev => prev.map(m => (m.id === userId ? { ...m, dbId: questionId } : m)));
      upsert({
        streaming: false,
        dbId: answerId,
        role: "assistant",
        content: result.answer || t("No response."),
        sources: result.sources || [],
        refused: Boolean(result.refused),
        unsourced: Boolean(result.unsourced),
        notice: result.notice || null,   // another provider answered (daily quota used up)
        truncated: Boolean(result.truncated),
        scope: result.scope || null,     // documents searched (none: all documents)
        suggestions: result.suggestions || [],   // refused but close: the closest passages
        verdict: result.verdict || null,         // tutor: where the answer comes from, decided by the server
        segments: result.segments || null,       // tutor: the course and general blocks
        policy: result.policy || null,           // tutor: how the answer was made (hint, check…)
        tutor_state: result.tutor_state || null, // tutor: the exercise in progress (hint ladder)
        ...(result.study ? { study: result.study } : {}),   // tutor, "test me": the quiz, answers on the server
        learned: result.learned || null,  // tutor: what was just deduced about the student, announced once
        suggest_test: Boolean(result.suggest_test),   // tutor: "test me" put forward
        mode: result.mode || sendMode,
      });
    } catch (err) {
      if (stopper.signal.aborted) {
        // Stopped by the student: what was written stays on screen, nothing was saved
        setMessages(prev => prev.map(m => (m.id === answerKey ? { ...m, streaming: false, stopped: true } : m)));
      } else {
        setMessages(prev => [...prev.filter(m => m.id !== answerKey), {
          id: answerKey,
          role: "assistant",
          error: true,
          content: `Error: ${err.message}`,
          timestamp: now(),
        }]);
      }
    } finally {
      abortRef.current = null;
      loadingRef.current = false;
      setLoading(false);
      setStage(null);
      checkHealth();     // this answer may have used up the day's quota
    }
  }, [mode, threadId, model, checkHealth]);

  const handleStop = useCallback(() => abortRef.current?.abort(), []);

  const handleAskDirect = useCallback((question) => handleSend(question, "direct"), [handleSend]);

  // ── Study tools: quiz, revision sheet, summary ────────────────────────────
  // On a topic (the text typed), else on the conversation's documents
  const loadSkills = useCallback(async () => {
    try { setSkills(await api.getSkills()); } catch {}
  }, []);
  useEffect(() => { loadSkills(); }, [loadSkills]);

  // options: { count, part } (the next part of a long course: same skill, topic and count)
  const handleStudy = useCallback(async (skill, topic, options = {}) => {
    if (loadingRef.current) return;
    const userId = crypto.randomUUID();
    setMessages(prev => [...prev, {
      id: userId, role: "user", mode: "study", timestamp: now(),
      content: `${skill.name} · ${topic || "documents of this conversation"}${options.part ? ` · part ${options.part}` : ""}`
               + (options.depth === "full" ? " · full" : ""),
    }]);
    loadingRef.current = true;
    setLoading("study");
    try {
      if (options.depth === "full") {
        // Every piece of the course is read once (its notes are kept), one request each: the
        // reading shows its progress and goes on from where it stopped if it is started again
        const plan = await api.studyPlan({ thread_id: threadId, topic });
        const toRead = plan.pieces.filter(p => !p.cached);
        for (const [i, piece] of toRead.entries()) {
          setStudyProgress(t("Reading part {i} of {n} ({file})…", { i: i + 1, n: toRead.length, file: `${piece.file}${piece.pages ? `, ${piece.pages}` : ""}` })
                           + " The first full reading takes a few minutes; the next ones are immediate.");
          await api.studyRead({ thread_id: threadId, topic, key: piece.key });
        }
        setStudyProgress(t("Writing from the notes on all {n} pages…", { n: plan.pages_total }));
      }
      const result = await api.study({ thread_id: threadId, skill: skill.id, topic, ...options });
      const [questionId, answerId] = result.message_ids || [];
      setMessages(prev => [...prev.map(m => (m.id === userId ? { ...m, content: result.title, dbId: questionId } : m)), {
        id: crypto.randomUUID(),
        dbId: answerId,
        role: "assistant",
        mode: "study",
        content: result.answer,
        sources: result.sources || [],
        study: result.study,
        scope: result.scope || null,
        notice: result.notice || null,
        timestamp: now(),
      }]);
    } catch (err) {
      setMessages(prev => [...prev, {
        id: crypto.randomUUID(), role: "assistant", error: true, content: err.message, timestamp: now(),
      }]);
    } finally {
      loadingRef.current = false;
      setLoading(false);
      setStudyProgress(null);
    }
  }, [threadId]);

  // ── Import ────────────────────────────────────────────────────────────────
  // Several files at once, from the menu or dropped on the window; the server
  // indexes them in the background and the document list follows
  const imports = useImports(loadFiles);
  const { addFiles } = imports;
  const uploadingItems = imports.items.filter(i => i.status === "waiting" || i.status === "uploading");

  useEffect(() => {
    const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes("Files");
    let depth = 0;
    const enter = (e) => { if (!hasFiles(e)) return; e.preventDefault(); depth += 1; setDragging(true); };
    const over = (e) => { if (hasFiles(e)) e.preventDefault(); };
    const leave = (e) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) setDragging(false); };
    const drop = (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      addFiles(e.dataTransfer.files);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [addFiles]);

  // ── Edit a question ───────────────────────────────────────────────────────
  // The edited question replaces its answer and everything after it: later
  // turns depended on the old answer and would give the model an
  // inconsistent history. They are deleted on the server before re-asking.
  const handleEditQuestion = useCallback(async (message, text) => {
    const i = messages.findIndex(m => m.id === message.id);
    if (i < 0 || loadingRef.current) return;
    const tail = messages.slice(i);
    const answerMode = messages[i + 1]?.role === "assistant" ? messages[i + 1].mode : undefined;
    setMessages(messages.slice(0, i));
    const ids = tail.map(m => m.dbId).filter(id => id != null);
    if (ids.length) {
      try { await api.deleteMessages(threadId, ids); } catch {}
    }
    handleSend(text, answerMode);
  }, [messages, threadId, handleSend]);

  // The same question asked again in place of its answer: in all documents (a refusal inside the
  // conversation's scope), or explained anyway (tutor mode, the chosen documents do not cover it)
  const reask = useCallback(async (answer, options) => {
    const i = messages.findIndex(m => m.id === answer.id);
    if (i < 1 || loadingRef.current) return;
    const pair = messages.slice(i - 1, i + 1);
    setMessages(messages.filter(m => !pair.includes(m)));
    const ids = pair.map(m => m.dbId).filter(id => id != null);
    if (ids.length) {
      try { await api.deleteMessages(threadId, ids); } catch {}
    }
    handleSend(answer.question, answer.mode === "tutor" ? "tutor" : "rag", options);
  }, [messages, threadId, handleSend]);
  const handleSearchAll = useCallback((answer) => reask(answer, { searchAll: true }), [reask]);
  const handleExplainAnyway = useCallback((answer) => reask(answer, { explainAnyway: true }), [reask]);
  // A quick-reply button under the tutor's last answer: sent as a message, the server takes up that answer
  const handleMove = useCallback((move, label) => handleSend(label, "tutor", { move }), [handleSend]);
  // "Test me": the choice is checked by the server, which then gives the answer and its explanation
  // Under a tutor answer: what it deduced about the student, kept, changed (settings) or forgotten
  const learnedActions = (learned) => ({
    onConfirm: () => api.confirmAnswer(learned.question),
    onForget: () => api.forgetAnswer(learned.question),
    onChange: () => openSettingsPart("memory"),
  });

  // A flashcard mark, kept on the server; on failure it stays on screen only (nothing to undo)
  const handleFlashcardMark = useCallback((message, card, mark) => {
    api.markFlashcard(threadId, message.dbId, card, mark).catch(() => {});
  }, [threadId]);

  // What the server says of a question of a quiz or of an exam, put on it
  const updateQuestion = useCallback((message, question, change) => {
    const list = message.study?.kind === "exam" ? "exam_questions" : "questions";
    setMessages(prev => prev.map(m => (m.id !== message.id ? m : {
      ...m, study: { ...m.study, [list]: m.study[list].map((q, i) => (i === question ? { ...q, ...change } : q)) },
    })));
  }, []);

  const handleQuizAnswer = useCallback(async (message, question, choice) => {
    try {
      updateQuestion(message, question, await api.answerQuiz(threadId, message.dbId, question, choice));
    } catch (err) {
      window.alert(t("Your answer could not be checked: {error}", { error: err.message }));
    }
  }, [threadId, updateQuestion]);

  // An error stays under the box, with the text written (components/ExamQuestions.jsx)
  const handleExamAnswer = useCallback(async (message, question, answer, answerSeen) => {
    updateQuestion(message, question, { attempt: await api.answerExam(threadId, message.dbId, question, answer, answerSeen) });
  }, [threadId, updateQuestion]);

  const handleHint = useCallback(async (message, question) => {
    try {
      const { hints } = await api.studyHint(threadId, message.dbId, question);
      updateQuestion(message, question, { hints });
    } catch (err) {
      window.alert(t("No hint could be given: {error}", { error: err.message }));
    }
  }, [threadId, updateQuestion]);

  // ── Rating of an answer ───────────────────────────────────────────────────
  // Shown at once; put back if the server did not save it
  const handleRate = useCallback(async (message, rating, comment) => {
    const set = (feedback) => setMessages(prev => prev.map(m => (m.id === message.id ? { ...m, feedback } : m)));
    const before = message.feedback || null;
    set(rating ? { rating, comment: comment || null } : null);
    try {
      const saved = await api.rateAnswer(threadId, message.dbId, rating, comment);
      set(saved.rating ? saved : null);
    } catch (err) {
      set(before);
      window.alert(t("Your rating could not be saved: {error}", { error: err.message }));
    }
  }, [threadId]);

  // ── Scope of the conversation ─────────────────────────────────────────────
  // Read again when the documents change: a file being indexed becomes searchable
  useEffect(() => {
    let cancelled = false;
    api.getScope(threadId).then(v => { if (!cancelled) setScopeView(v); }).catch(() => {});
    return () => { cancelled = true; };
  }, [threadId, files]);

  const handleScopeChange = useCallback(async (items) => {
    try {
      setScopeView(await api.setScope(threadId, items));
    } catch (err) {
      window.alert(t("The documents of this conversation could not be changed: {error}", { error: err.message }));
    }
  }, [threadId]);

  // A past exam of the course, outside the conversation's documents: added to
  // them on the user's click, then the same questions are written again with it
  const handleAddExam = useCallback(async (study, exam) => {
    try {
      const items = (scopeView?.items || []).map(i => ({ type: i.type, id: i.id }));
      setScopeView(await api.setScope(threadId, [...items, { type: "file", id: exam.drive_id }]));
    } catch (err) {
      window.alert(t("The exam could not be added to this conversation: {error}", { error: err.message }));
      return;
    }
    handleStudy(study.skill, study.topic, study.count ? { count: study.count } : {});
  }, [threadId, scopeView, handleStudy]);

  // "Chat about this document / folder": a new conversation limited to it.
  // The scope is saved before switching, so the conversation opens with it.
  const handleChatAbout = useCallback(async (item) => {
    const newThread = crypto.randomUUID();
    try {
      const view = await api.setScope(newThread, [{ type: item.type, id: item.id }]);
      setThreadId(newThread);
      setMessages([]);
      setScopeView(view);
      closeSidebarIfNarrow();
    } catch (err) {
      window.alert(t("A conversation about \"{name}\" could not be started: {error}", { name: item.name, error: err.message }));
    }
  }, []);

  // "Add files to this conversation": they join the library and this conversation's
  // scope (the conversation they were imported in, even if another one is open now)
  const handleImportHere = useCallback(async (fileList) => {
    const thread = threadIdRef.current;
    const results = await addFiles(fileList);
    const ids = results.map(r => r.drive_id).filter(Boolean);
    if (!ids.length) return;
    try {
      const current = await api.getScope(thread);
      const view = await api.setScope(thread, withFiles(current.items || [], ids));
      if (threadIdRef.current === thread) setScopeView(view);
    } catch (err) {
      window.alert(t("The imported files could not be added to this conversation: {error}", { error: err.message }));
    }
  }, [addFiles]);

  // A document of the library opens in the built-in viewer, at its first page
  const handleOpenFile = useCallback((file) => {
    if (VIEWABLE_FORMATS.has(file.format) && file.status !== "excluded") {
      setViewerSource({ drive_id: file.drive_id, file: file.name, path: file.path, format: file.format, page: 1, excerpts: [] });
    } else {
      window.open(driveUrl(file.drive_id), "_blank", "noopener");
    }
  }, []);

  // ── Delete ────────────────────────────────────────────────────────────────
  const handleDeleteThread = useCallback(async (thread) => {
    if (!window.confirm(t("Delete the conversation \"{name}\"?", { name: thread.preview || t("New conversation") }))) return;
    try { await api.clearMemory(thread.thread_id); } catch {}
    if (thread.thread_id === threadId) {
      setThreadId(crypto.randomUUID());
      setMessages([]);
    }
    loadThreads();
  }, [threadId, loadThreads]);

  const handleExcludeFile = useCallback(async (file) => {
    if (!window.confirm(t("Remove \"{name}\" from the index?\n\nIt stays in your Google Drive, but its pages will no longer be searched or synced until you restore it.", { name: file.name }))) return;
    try {
      await api.excludeFile(file.drive_id);
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleMarkExam = useCallback(async (file, exam) => {
    try {
      await api.markExam(file.drive_id, exam);
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleExamCourse = useCallback(async (file, course) => {
    try {
      await api.setExamCourse(file.drive_id, course);
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleRestoreFile = useCallback(async (file) => {
    try {
      await api.restoreFile(file.drive_id);
      setBackendSync(prev => ({ ...prev, syncing: true }));   // re-indexed by a background sync
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleClear = useCallback(async () => {
    setMessages([]);
    try { await api.clearMemory(threadId); } catch {}
    api.getScope(threadId).then(setScopeView).catch(() => {});   // clearing also resets the scope
  }, [threadId]);

  // The documents a limited conversation searches (welcome suggestions)
  const scopeItems = scopeView?.items;
  const scopedFiles = useMemo(() => {
    if (!scopeItems?.length) return null;
    return files.filter(f => scopeItems.some(i => (i.type === "file" ? i.id === f.drive_id : f.path.startsWith(`${i.id}/`))));
  }, [files, scopeItems]);

  // The full settings page: opened from the quick panel (one history entry, so Back returns here);
  // moving between its parts replaces the address instead of piling entries up
  const openSettingsPart = (part) => {
    settingsFromApp.current = true;
    setSettingsOpen(false);
    window.location.hash = `#settings/${part}`;
  };
  const navigateSettings = (part) => {
    window.history.replaceState(null, "", `#settings/${part}`);
    setSettingsPart(part);
  };
  const closeSettingsPage = useCallback(() => {
    if (settingsFromApp.current) {
      settingsFromApp.current = false;
      window.history.back();
    } else {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      setSettingsPart(null);
    }
  }, []);

  // A notion clicked in "My progress": a new conversation limited to its document, then a quiz,
  // a revision sheet or an explanation of it, once that conversation is open
  const pendingNotion = useRef(null);
  const handleNotionAction = useCallback(async (doc, notion, action) => {
    const newThread = crypto.randomUUID();
    try {
      const view = await api.setScope(newThread, [{ type: "file", id: doc.drive_id }]);
      pendingNotion.current = { thread: newThread, notion, action };
      closeSettingsPage();
      setThreadId(newThread);
      setMessages([]);
      setScopeView(view);
      closeSidebarIfNarrow();
    } catch (err) {
      window.alert(t("A conversation about \"{name}\" could not be started: {error}", { name: notion, error: err.message }));
    }
  }, [closeSettingsPage]);
  useEffect(() => {
    const pending = pendingNotion.current;
    if (!pending || pending.thread !== threadId) return;
    pendingNotion.current = null;
    if (pending.action === "explain") {
      setMode("tutor");
      handleSend(t("Explain {notion}", { notion: pending.notion }), "tutor");
      return;
    }
    const skill = skills.find(s => s.id === pending.action) || DEFAULT_SKILLS.find(s => s.id === pending.action);
    if (skill) handleStudy(skill, pending.notion);
  }, [threadId, handleSend, handleStudy, skills]);

  const currentTitle = pastThreads.find(t => t.thread_id === threadId)?.preview
    || messages.find(m => m.role === "user")?.content
    || t("New conversation");

  return (
    <ViewerContext.Provider value={setViewerSource}>
    <div className="app">
      {/* ── Sidebar ───────────────────────────────────────────── */}
      {sidebarOpen && <div className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar--open" : "sidebar--closed"}`}>
        <div className="sidebar-header">
          {sidebarOpen && (
            <div className="sidebar-logo">
              <BrandLink start onClick={handleNewConversation} />
            </div>
          )}
          <button
            className="sidebar-toggle"
            onClick={() => setSidebarOpen(v => !v)}
            title={sidebarOpen ? t("Hide sidebar") : t("Show sidebar")}
          >
            {sidebarOpen ? <PanelLeftClose size={15} className="flip-rtl" /> : <PanelLeftOpen size={15} className="flip-rtl" />}
          </button>
        </div>

        {!sidebarOpen && (
          <>
            <button className="sidebar-icon-btn" onClick={handleNewConversation} title={t("New conversation")}>
              <Plus size={16} />
            </button>
            <button className="sidebar-icon-btn sidebar-icon-btn--bottom" onClick={() => setSettingsOpen(true)} title={t("Settings")}>
              <Settings size={16} />
            </button>
          </>
        )}

        {sidebarOpen && (
          <div className="sidebar-body">
            <div className="sidebar-section">
              <button className="new-conv-btn" onClick={handleNewConversation}>
                <Plus size={14} /> {t("New conversation")}
              </button>
              <div className="sidebar-section-header">{t("Conversations")}</div>
              <div className="thread-list">
                {pastThreads.length === 0 && (
                  <EmptyState icon={MessageCircle} title={t("Your conversations will appear here")} variant="dashed" compact>
                    {t("Each one keeps its own documents, so you can have one per course.")}
                  </EmptyState>
                )}
                {pastThreads.map((thread) => (
                  <div key={thread.thread_id} className={`list-row ${thread.thread_id === threadId ? "list-row--active" : ""}`}>
                    <button className="thread-item" onClick={() => handleSelectThread(thread.thread_id)} title={thread.preview}>
                      <MessageSquare size={12} className="thread-icon" />
                      <span className="thread-text">{thread.preview || t("New conversation")}</span>
                    </button>
                    <button className="row-action row-action--danger" onClick={() => handleDeleteThread(thread)} title={t("Delete conversation")}>
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <DocumentsPanel
              files={files}
              uploading={uploadingItems}
              syncing={syncStatus === "syncing" || Boolean(backendSync.syncing)}
              onImport={addFiles}
              onSync={handleSync}
              onAddSource={() => setSettingsOpen("sources")}
              drive={PREVIEW?.drive || system.drive}
              onConnectDrive={PREVIEW ? () => {} : handleConnectDrive}
              syncOcr={PREVIEW?.ocr || (backendSync.syncing ? backendSync.ocr : null)}
              onAsk={(term) => handleSend(term)}
              onOpen={handleOpenFile}
              onChatAbout={handleChatAbout}
              onExclude={handleExcludeFile}
              onRestore={handleRestoreFile}
              onMarkExam={handleMarkExam}
              onExamCourse={handleExamCourse}
              suggestExamCourse={api.suggestExamCourse}
            />

            <div className="sidebar-footer">
              {account ? (
                <ProfileMenu account={account} onOpenPart={openSettingsPart} onOpenSettings={() => setSettingsOpen(true)}
                             onSignOut={onSignOut} />
              ) : (
                <button className="settings-btn" onClick={() => setSettingsOpen(true)}>
                  <Settings size={14} /> {t("Settings")}
                </button>
              )}
              <LanguageMenu />
            </div>
          </div>
        )}
      </aside>

      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} focus={settingsOpen === "sources" ? "sources" : null}
                                      llm={system.llm} onOpenPart={openSettingsPart}
                                      onSourcesChanged={() => { checkHealth(); loadFiles(); }} />}
      {settingsPart && <SettingsPage part={settingsPart} onNavigate={navigateSettings} onClose={closeSettingsPage}
                                     theme={{ choice: themeChoice, choose: chooseTheme }}
                                     onSourcesChanged={() => { checkHealth(); loadFiles(); }}
                                     onModelChanged={checkHealth}
                                     onOpenThread={(id) => { closeSettingsPage(); handleSelectThread(id); }}
                                     onNotionAction={handleNotionAction} />}
      {skillsOpen && (
        <SkillsPanel skills={skills} threadId={threadId} onChange={setSkills} onReload={loadSkills}
                     onClose={() => setSkillsOpen(false)} />
      )}
      {dragging && (
        <div className="drop-overlay" aria-hidden="true">
          <div className="drop-card">{t("Drop your files to import them")}<span>PDF · DOCX · PPTX · TXT · MD · {t("20 files at most")}</span></div>
        </div>
      )}
      {viewerSource && (
        PDF_FORMATS.has(viewerSource.format)
          ? <PdfViewer key={`${viewerSource.drive_id}:${viewerSource.page}`} source={viewerSource} onClose={() => setViewerSource(null)} />
          : <DocViewer key={`${viewerSource.drive_id}:${viewerSource.page}`} source={viewerSource} onClose={() => setViewerSource(null)} />
      )}

      {/* ── Main ──────────────────────────────────────────────── */}
      <main className="main">
        <header className="topbar">
          <div className="topbar-left">
            <div
              className={`status-dot ${online ? "status-dot--online" : "status-dot--offline"}`}
              title={online ? t("Server connected") : t("Server unreachable")}
            />
            <span className="topbar-title">{messages.length ? currentTitle : t("New conversation")}</span>
          </div>
          <div className="topbar-right">
            {messages.length > 0 && !loading && (
              <ExportMenu title={currentTitle} content={conversationMarkdown(messages)} below
                          buttonClassName="os-btn os-btn--icon topbar-export" label={t("Export this conversation")} iconSize={16} />
            )}
            <SyncBadge
              status={syncStatus === "idle" && backendSync.syncing ? "syncing" : syncStatus}
              lastSync={backendSync.last_time}
              fileCount={indexedCount}
              onSync={handleSync}
            />
          </div>
        </header>

        <div className="scroll-area">
          <div className="chat-container">
            <ChatWindow
              messages={messages}
              loading={loading}
              stage={stage}
              progress={studyProgress}
              files={scopedFiles || files}
              scoped={Boolean(scopedFiles)}
              onSuggestion={handleSend}
              onAskDirect={handleAskDirect}
              onSearchAll={handleSearchAll}
              onExplainAnyway={handleExplainAnyway}
              onMove={handleMove}
              onQuizAnswer={handleQuizAnswer}
              onExamAnswer={handleExamAnswer}
              onHint={handleHint}
              onLearned={learnedActions}
              onOpenMemory={() => openSettingsPart("memory")}
              onFlashcardMark={handleFlashcardMark}
              onEditQuestion={handleEditQuestion}
              onRate={handleRate}
              onStudy={handleStudy}
              onAddExam={handleAddExam}
            />
          </div>
        </div>

        <div className="input-area">
          <div className="input-container">
            {!online && (
              <Notice tone="danger" icon={WifiOff} title={t("OStudy can't reach its server")} className="offline-notice">
                {t("Your question stays in the box: send it once the server is back. Is the backend running?")}
              </Notice>
            )}
            {online && <DailyLimit llm={PREVIEW?.llm || system.llm} onOpenSettings={() => setSettingsOpen(true)} />}
            <ImportTray items={imports.items} onDismiss={imports.dismiss} onClearFinished={imports.clearFinished} />
            {profileCard && <ProfileCard pending={profileCard} onClose={() => setProfileCard(null)} />}
            <ScopeBar view={scopeView} files={files} mode={mode} onChange={handleScopeChange} />
            <InputBar
              onSend={handleSend}
              mode={mode}
              onModeChange={setMode}
              onClear={handleClear}
              onImportHere={handleImportHere}
              onStudy={handleStudy}
              onManageSkills={() => setSkillsOpen(true)}
              model={model}
              onModelChange={handleModel}
              skills={skills}
              scoped={Boolean(scopeView && !scopeView.searched_all)}
              disabled={Boolean(loading) || !online}
              onStop={loading && loading !== "study" ? handleStop : null}
              fileCount={indexedCount}
              local={system.llm?.provider === "ollama"}
            />
          </div>
        </div>
      </main>

      <style>{`
        /* ── Layout ─────────────────────────────────────────── */
        .app {
          display: flex;
          height: 100vh;
          overflow: hidden;
          background: var(--bg);
          position: relative;
        }

        /* ── Sidebar ────────────────────────────────────────── */
        .sidebar {
          display: flex;
          flex-direction: column;
          background: var(--surface);
          border-inline-end: 1px solid var(--border);
          transition: width 0.25s cubic-bezier(0.16,1,0.3,1);
          overflow: hidden;
          flex-shrink: 0;
          z-index: 20;
        }
        .sidebar--open  { width: 260px; }
        .sidebar--closed { width: 52px; align-items: center; }
        .sidebar-backdrop { display: none; }

        .sidebar-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          padding: 14px 12px;
          border-bottom: 1px solid var(--border);
          min-height: 56px;
          width: 100%;
          flex-shrink: 0;
        }
        .sidebar--closed .sidebar-header { justify-content: center; }
        .sidebar-logo { display: flex; align-items: center; min-width: 0; padding-inline-start: 4px; }
        .sidebar-toggle, .sidebar-icon-btn {
          width: 28px; height: 28px;
          display: flex; align-items: center; justify-content: center;
          border-radius: 7px;
          border: 1px solid var(--border);
          background: none;
          color: var(--text-3);
          flex-shrink: 0;
          transition: all 0.15s;
        }
        .sidebar-icon-btn { margin-top: 12px; color: var(--text-2); }
        .sidebar-toggle:hover, .sidebar-icon-btn:hover { border-color: var(--accent); color: var(--accent-2); }

        .sidebar-body { display: flex; flex-direction: column; flex: 1; min-height: 0; }
        .sidebar-section {
          padding: 14px 10px;
          border-bottom: 1px solid var(--border);
          display: flex;
          flex-direction: column;
          min-height: 0;
        }
        .sidebar-section--grow { flex: 1; border-bottom: none; }
        .sidebar-section-header {
          display: flex;
          align-items: center;
          gap: 6px;
          font-size: 11px;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.07em;
          color: var(--text-3);
          padding: 0 6px 8px;
        }
        .nav-count {
          margin-inline-start: auto;
          background: var(--surface-3);
          border: 1px solid var(--border);
          border-radius: 10px;
          padding: 0 7px;
          font-size: 11px;
          letter-spacing: 0;
          color: var(--text-2);
        }
        .sidebar-icon-btn--bottom { margin-top: auto; margin-bottom: 12px; }
        .sidebar-footer { display: flex; align-items: center; gap: 6px; padding: 8px 10px 10px; border-top: 1px solid var(--border); }
        .sidebar-footer .settings-btn { flex: 1; width: auto; }
        .settings-btn {
          display: flex; align-items: center; gap: 8px; width: 100%;
          padding: 7px 8px; border: none; border-radius: 8px; background: none;
          color: var(--text-2); font: inherit; font-size: 13px; cursor: pointer;
        }
        .settings-btn:hover { background: var(--surface-2); color: var(--accent-2); }

        .new-conv-btn {
          width: 100%;
          padding: 8px 12px;
          border-radius: 9px;
          border: 1px solid var(--border-hi);
          background: var(--surface-2);
          color: var(--text);
          font-size: 13px;
          font-weight: 500;
          margin-bottom: 14px;
          transition: all 0.15s ease;
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
        }
        .new-conv-btn:hover {
          background: var(--teal-tint);
          border-color: var(--accent);
          color: var(--accent-2);
        }

        .thread-list {
          display: flex;
          flex-direction: column;
          gap: 2px;
          max-height: 220px;
          overflow-y: auto;
        }
        .thread-item, .file-item {
          display: flex;
          align-items: center;
          gap: 8px;
          width: 100%;
          padding: 7px 8px;
          border-radius: 7px;
          border: none;
          background: none;
          font-size: 12.5px;
          color: var(--text-2);
          text-align: start;
          transition: color 0.12s ease;
        }
        .list-row {
          display: flex;
          align-items: center;
          border-radius: 7px;
          transition: background 0.12s ease;
        }
        .list-row:hover { background: var(--surface-2); }
        .list-row .thread-item, .list-row .file-item { flex: 1; min-width: 0; }
        .list-row:hover .thread-item, .list-row:hover .file-item { color: var(--text); }
        .list-row--active { background: var(--teal-glow); }
        .list-row--active:hover { background: var(--teal-glow); }
        .list-row--active .thread-item, .list-row--active:hover .thread-item { color: var(--accent-2); font-weight: 500; }
        .row-action {
          display: flex;
          align-items: center;
          justify-content: center;
          width: 24px;
          height: 24px;
          margin-inline-end: 4px;
          border-radius: 6px;
          border: none;
          background: none;
          color: var(--text-3);
          flex-shrink: 0;
          opacity: 0;
          transition: all 0.12s;
        }
        .list-row:hover .row-action, .row-action--visible { opacity: 1; }
        .row-action:hover { background: var(--surface-3); color: var(--accent-2); }
        .row-action--danger:hover { background: var(--danger-soft); color: var(--red); }
        .row-action--on { opacity: 1; color: var(--accent-2); }
        .exs {
          margin: 2px 4px 8px 18px; padding: 10px 12px; border-radius: 10px; background: var(--surface-2);
          border: 1px solid var(--border); display: flex; flex-direction: column; gap: 8px; font-size: 12px;
        }
        .exs-row { display: flex; align-items: center; gap: 8px; }
        .exs-row--suggest { padding-inline-start: 64px; }
        .exs-label { min-width: 56px; flex-shrink: 0; white-space: nowrap; color: var(--text-2); font-weight: 500; }
        .exs-switch {
          position: relative; width: 30px; height: 17px; border-radius: 9px; border: none; padding: 0;
          background: var(--hairline-strong); cursor: pointer; transition: background 0.15s;
        }
        .exs-switch span {
          position: absolute; top: 2px; left: 2px; width: 13px; height: 13px; border-radius: 50%; background: var(--paper);
          box-shadow: 0 1px 2px var(--shadow-tint); transition: transform 0.15s;
        }
        .exs-switch--on { background: var(--teal); }
        .exs-switch--on span { transform: translateX(13px); }
        .exs-close {
          margin-inline-start: auto; display: flex; align-items: center; justify-content: center; width: 20px; height: 20px;
          border: none; border-radius: 5px; background: none; color: var(--text-3); cursor: pointer;
        }
        .exs-close:hover { background: var(--surface-3); color: var(--text); }
        .exs-select {
          flex: 1; min-width: 0; font: inherit; font-size: 12px; padding: 4px 6px; border-radius: 7px;
          border: 1px solid var(--border-hi); background: var(--surface); color: var(--text);
        }
        .exs-suggest {
          display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; cursor: pointer;
          font: inherit; font-size: 11.5px; border: 1px dashed var(--accent); background: none; color: var(--accent-2);
        }
        .exs-suggest--use { border-style: solid; background: var(--accent-glow); font-weight: 600; }
        .exs-none { font-size: 11.5px; color: var(--text-3); font-style: italic; }
        .exs-help { margin: 0; font-size: 11px; color: var(--text-3); }
        .file-exam {
          flex-shrink: 0; font-size: 9.5px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase;
          color: var(--accent-2); background: var(--accent-glow); border-radius: 4px; padding: 1px 5px; margin-inline-start: 4px;
        }
        .file-exam--unlinked { color: var(--amber); background: var(--warning-soft); }
        .list-row--excluded .file-name { text-decoration: line-through; }
        .file-item--excluded { color: var(--text-3); }
        .thread-icon, .file-icon { flex-shrink: 0; opacity: 0.6; }
        .thread-text, .file-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

        .file-search {
          display: flex;
          align-items: center;
          gap: 6px;
          margin: 0 2px 8px;
          padding: 6px 9px;
          border: 1px solid var(--border);
          border-radius: 8px;
          background: var(--surface-2);
          color: var(--text-3);
          transition: border-color 0.15s;
        }
        .file-search input {
          flex: 1;
          min-width: 0;
          border: none;
          outline: none;
          background: none;
          font-family: var(--font-body);
          font-size: 12.5px;
          color: var(--text);
        }
        .file-search input::placeholder { color: var(--text-3); }
        .file-list { display: flex; flex-direction: column; gap: 1px; overflow-y: auto; min-height: 0; }
        .file-item:hover .file-icon { color: var(--accent-2); opacity: 1; }
        .drop-overlay {
          position: fixed; inset: 0; z-index: 80; pointer-events: none;
          background: var(--teal-tint); border: 2px dashed var(--accent-2);
          display: flex; align-items: center; justify-content: center;
        }
        .drop-card {
          background: var(--surface); border-radius: 12px; padding: 18px 26px; box-shadow: 0 8px 28px var(--shadow-tint);
          font-weight: 600; color: var(--accent); display: flex; flex-direction: column; align-items: center; gap: 4px;
        }
        .drop-card span { font-size: 12px; font-weight: 400; color: var(--text-2); }
        .file-item--empty, .file-item--error { color: var(--text-3); }
        .file-tag {
          margin-inline-start: auto; flex-shrink: 0; display: inline-flex; align-items: center; gap: 3px; padding: 1px 6px;
          border-radius: var(--radius-full); font-size: 10.5px; font-weight: 600;
        }
        .file-tag--warning { color: var(--warning); background: var(--warning-soft); }
        .file-tag--danger { color: var(--danger); background: var(--danger-soft); }
        .offline-notice { margin-bottom: var(--space-3); }
        .list-row--pending:hover { background: none; }
        .file-item--pending, .list-row--pending:hover .file-item--pending { color: var(--text-3); cursor: progress; }
        .file-spinner { margin-inline-start: auto; margin-inline-end: 6px; flex-shrink: 0; color: var(--accent-2); animation: fileSpin 0.9s linear infinite; }
        @keyframes fileSpin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) { .file-spinner { animation-duration: 2.4s; } }

        /* ── Main ───────────────────────────────────────────── */
        .main {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
          min-width: 0;
        }

        .topbar {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 16px;
          padding: 10px 24px;
          border-bottom: 1px solid var(--border);
          background: var(--glass);
          backdrop-filter: blur(8px);
          flex-shrink: 0;
          min-height: 56px;
        }
        .topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
        .topbar-title {
          font-size: 13.5px;
          font-weight: 500;
          color: var(--text);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .status-dot {
          width: 8px; height: 8px;
          border-radius: 50%;
          flex-shrink: 0;
        }
        .status-dot--online  { background: var(--green); box-shadow: 0 0 8px var(--green); animation: pulse 2s ease-in-out infinite; }
        .status-dot--offline { background: var(--red); }
        @keyframes pulse {
          0%,100% { opacity:1; }
          50% { opacity:0.5; }
        }
        .topbar-right { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
        .topbar-export { width: 32px; height: 32px; min-height: 0; }
        .topbar-export:hover { color: var(--teal-strong); background: var(--surface-2); }

        .scroll-area {
          flex: 1;
          overflow-y: auto;
          padding: 0 24px;
        }
        .chat-container {
          max-width: 780px;
          margin: 0 auto;
          min-height: 100%;
          display: flex;
          flex-direction: column;
        }

        .input-area {
          background: linear-gradient(to top, var(--bg) 80%, transparent);
          padding: 12px 24px 18px;
          flex-shrink: 0;
        }
        .input-container {
          max-width: 780px;
          margin: 0 auto;
        }

        /* ── Narrow screens: the sidebar overlays the chat ─── */
        @media (max-width: ${NARROW}px) {
          .sidebar--open {
            position: absolute;
            top: 0; bottom: 0; inset-inline-start: 0;
            box-shadow: 8px 0 32px var(--shadow-tint);
          }
          .sidebar-backdrop {
            display: block;
            position: absolute;
            inset: 0;
            background: var(--overlay);
            z-index: 15;
          }
          .topbar { padding: 10px 16px; }
          .scroll-area { padding: 0 16px; }
          .input-area { padding: 10px 16px 14px; }
        }
      `}</style>
      {onboarding && (
        <Onboarding files={files} imports={imports.items} syncing={syncStatus === "syncing" || Boolean(backendSync.syncing)}
                    syncError={syncError} onSync={handleSync} onImport={addFiles} onRefresh={loadFiles}
                    drive={system.drive} onConnectDrive={handleConnectDrive} storageKey={onboardedKey(account)}
                    onAsk={(question) => handleSend(question)}
                    onDone={() => { setOnboarding(false);
                                    api.questionnaire().then(q => { questionnaireRef.current = q; }).catch(() => {}); if (window.location.hash === "#welcome") window.history.replaceState(null, "", window.location.pathname + window.location.search); }} />
      )}
    </div>
    </ViewerContext.Provider>
  );
}

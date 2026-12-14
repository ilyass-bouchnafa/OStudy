"""
src/generation/conversation_store.py

Conversations, in SQLite, scoped by thread_id.

Why not a list in memory?
-------------------------
A history kept in a module-level variable is shared by every conversation:
the messages of conversation A end up in the history of conversation B as
soon as two of them are open. A dict in memory scoped by thread_id would fix
the mix, but not the loss at each restart of the server. With SQLite (a local
.db file), the student can turn their computer off, open the application the
next day and find their conversations again, as expected from a study tool
used over several weeks.
"""

import json
import sqlite3
import time
from typing import Dict, Iterable, List, Optional
from contextlib import contextmanager

from langchain.schema import HumanMessage, AIMessage, BaseMessage

from src.config import CONVERSATIONS_DB
from src import learner_store, workspace

# Can be overridden (CONVERSATIONS_DB): the evaluation and the tests use their
# own database, so that they never pollute or read the real conversations.
DB_PATH = CONVERSATIONS_DB

# Number of turns (question/answer pairs) kept as context for the LLM. 3: the
# planner, which resolves the references before the search, only saw 3 already
# (query_planner.HISTORY_TURNS); 5 turns of long answers (p75) added ~1,900
# tokens to each generation, twice a median prompt, for a Groq limit of 8,000
# tokens/min.
MAX_TURNS_IN_CONTEXT = 3


# Database files whose tables were created or migrated by this process
_ready: set = set()


@contextmanager
def _connect():
    """The conversations of the current workspace (src/workspace.py); tables made on first use."""
    path = workspace.place(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        if str(path) not in _ready:
            _ready.add(str(path))
            _create(conn)
        yield conn
    finally:
        conn.close()


# One thread per conversation: each message carries its mode ("rag" or
# "direct"), and a RAG answer its sources and its indicators (refusal, answer
# without a citation), so that a reopened conversation is shown as it happened.
# The modes are only separated when READING (get_history(modes=...)).
_ADDED_COLUMNS = {
    "mode": "TEXT NOT NULL DEFAULT 'rag'",
    "sources_json": "TEXT",
    "refused": "INTEGER NOT NULL DEFAULT 0",
    "unsourced": "INTEGER NOT NULL DEFAULT 0",
    # Search scope used for an answer (None = all the documents)
    "scope_json": "TEXT",
    # Narrow refusal: the closest topics of the documents (llm_chain.near_topics)
    "suggestions_json": "TEXT",
    # Study tool (src/generation/study.py): quiz, number of passages read
    "study_json": "TEXT",
    # Tutor answer: its part taken from the course (cited), the only one Course
    # mode reads; NULL = nothing from the course (general explanation only)
    "course_text": "TEXT",
    # Tutor answer: its blocks [{"kind": "course" | "general", "text"}], the
    # verdict and the policy chosen by the code, the passages given to the model
    # (chunk_uid, drive_id, page) so that the next turn can use them again
    "segments_json": "TEXT",
    "verdict": "TEXT",
    "policy": "TEXT",
    "context_uids_json": "TEXT",
    # Tutor answer: language of the conversation and exercise in progress (rung of
    # the hint ladder, attempts, answer expected), src/generation/tutor.py
    "tutor_state_json": "TEXT",
}
# Old format: Direct mode messages stored under a "direct:<id>" thread
_LEGACY_DIRECT_PREFIX = "direct:"


def init_db():
    """Creates the table, or migrates an existing database (idempotent). To be called at startup."""
    _ready.discard(str(workspace.place(DB_PATH)))
    with _connect():
        pass


def _create(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('human', 'ai')),
            content TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(messages)")}
    for column, definition in _ADDED_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE messages ADD COLUMN {column} {definition}")
    # The ids are global and increasing: once merged, the RAG and Direct
    # messages of a conversation stay in chronological order.
    conn.execute(
        "UPDATE messages SET thread_id = substr(thread_id, ?), mode = 'direct' WHERE thread_id LIKE ?",
        (len(_LEGACY_DIRECT_PREFIX) + 1, _LEGACY_DIRECT_PREFIX + "%"),
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_thread_id ON messages(thread_id)")
    # Scope chosen for a conversation (src/retrieval/scope.py); no row = all the
    # documents
    conn.execute("""
        CREATE TABLE IF NOT EXISTS thread_scopes (
            thread_id TEXT PRIMARY KEY,
            items_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    # Feedback on an answer (thumb up / down, comment). The question, the answer
    # and its sources are copied: negative feedback stays a candidate question for
    # the test set even if the question is then edited (which deletes the answer)
    # or the conversation erased.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            message_id INTEGER PRIMARY KEY,
            thread_id TEXT NOT NULL,
            rating INTEGER NOT NULL CHECK(rating IN (-1, 1)),
            comment TEXT,
            question TEXT,
            answer TEXT NOT NULL,
            mode TEXT NOT NULL,
            refused INTEGER NOT NULL DEFAULT 0,
            sources_json TEXT,
            scope_json TEXT,
            history_json TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    # "Test me" of the tutor: the student's first answer to each question of a
    # quiz checked by the server (later answers to the same question are not
    # kept, so a replay never counts twice)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS quiz_answers (
            message_id INTEGER NOT NULL,
            question INTEGER NOT NULL,
            thread_id TEXT NOT NULL,
            choice INTEGER NOT NULL,
            correct INTEGER NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (message_id, question)
        )
    """)
    # Exam questions: every answer the student wrote, with its correction (the last one is shown)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS exam_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            question INTEGER NOT NULL,
            thread_id TEXT NOT NULL,
            answer TEXT NOT NULL,
            correction_json TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """)
    # The hints the student asked for, on a quiz or an exam question
    conn.execute("""
        CREATE TABLE IF NOT EXISTS study_hints (
            message_id INTEGER NOT NULL,
            question INTEGER NOT NULL,
            position INTEGER NOT NULL,
            thread_id TEXT NOT NULL,
            hint TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (message_id, question, position)
        )
    """)
    conn.commit()


def append_message(thread_id: str, role: str, content: str, *, mode: str = "rag",
                   sources: Optional[list] = None, refused: bool = False, unsourced: bool = False,
                   scope: Optional[dict] = None, suggestions: Optional[list] = None,
                   study: Optional[dict] = None, course_text: Optional[str] = None,
                   segments: Optional[list] = None, verdict: Optional[str] = None, policy: Optional[str] = None,
                   context: Optional[list] = None, tutor_state: Optional[dict] = None) -> int:
    """Adds a message to the thread of a conversation; returns its id."""
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO messages (thread_id, role, content, created_at, mode, sources_json, refused, unsourced, "
            "scope_json, suggestions_json, study_json, course_text, segments_json, verdict, policy, context_uids_json, "
            "tutor_state_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (thread_id, role, content, time.time(), mode,
             json.dumps(sources, ensure_ascii=False) if sources else None, int(refused), int(unsourced),
             json.dumps(scope, ensure_ascii=False) if scope else None,
             json.dumps(suggestions, ensure_ascii=False) if suggestions else None,
             json.dumps(study, ensure_ascii=False) if study else None, course_text,
             json.dumps(segments, ensure_ascii=False) if segments else None, verdict, policy,
             json.dumps(context, ensure_ascii=False) if context else None,
             json.dumps(tutor_state, ensure_ascii=False) if tutor_state else None),
        )
        conn.commit()
        return cursor.lastrowid


def get_messages(thread_id: str) -> List[Dict]:
    """The whole thread of a conversation, every mode, with ids, sources, indicators and feedback (display)."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT m.id, m.role, m.content, m.mode, m.sources_json, m.refused, m.unsourced, m.scope_json, "
            "m.suggestions_json, f.rating, f.comment, m.study_json, m.segments_json, m.verdict, m.policy, "
            "m.tutor_state_json "
            "FROM messages m LEFT JOIN feedback f ON f.message_id = m.id AND f.thread_id = m.thread_id "
            "WHERE m.thread_id = ? ORDER BY m.id",
            (thread_id,),
        ).fetchall()
        answers = _quiz_answers(conn, thread_id)
        hints, corrections = _hints(conn, thread_id), _corrections(conn, thread_id)
    marks = learner_store.flashcard_marks(thread_id)
    return [
        {"id": r[0], "role": r[1], "content": r[2], "mode": r[3],
         "sources": json.loads(r[4]) if r[4] else [], "refused": bool(r[5]), "unsourced": bool(r[6]),
         "scope": json.loads(r[7]) if r[7] else None, "suggestions": json.loads(r[8]) if r[8] else [],
         "feedback": {"rating": _RATING_NAMES[r[9]], "comment": r[10]} if r[9] is not None else None,
         "study": _with_marks(public_study(json.loads(r[11]), answers.get(r[0]), hints.get(r[0]), corrections.get(r[0])),
                              marks.get(r[0])) if r[11] else None,
         "segments": json.loads(r[12]) if r[12] else None, "verdict": r[13], "policy": r[14],
         "tutor_state": json.loads(r[15]) if r[15] else None}
        for r in rows
    ]


# What the student did on the quizzes and exam questions of a conversation: deleted with it
_PRACTICE_TABLES = ("quiz_answers", "exam_answers", "study_hints")


def answer_quiz(thread_id: str, message_id: int, question: int, choice: int) -> Optional[Dict]:
    """
    The student's answer to a question of a quiz checked by the server: the
    first answer is kept, a later one changes nothing (the same result is
    returned). None: not such a quiz of this conversation, or no such
    question or choice.
    """
    with _connect() as conn:
        row = conn.execute("SELECT study_json FROM messages WHERE id = ? AND thread_id = ? AND role = 'ai'",
                           (message_id, thread_id)).fetchone()
        study = json.loads(row[0]) if row and row[0] else None
        if not study or not study.get("graded") or study.get("kind") != "quiz":
            return None
        questions = study.get("questions") or []
        if not 0 <= question < len(questions) or not 0 <= choice < len(questions[question]["choices"]):
            return None
        expected = questions[question]["answer"]
        first = conn.execute("INSERT OR IGNORE INTO quiz_answers (message_id, question, thread_id, choice, correct, "
                             "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                             (message_id, question, thread_id, choice, int(choice == expected), time.time())).rowcount
        conn.commit()
        picked, correct = conn.execute("SELECT choice, correct FROM quiz_answers WHERE message_id = ? AND question = ?",
                                       (message_id, question)).fetchone()
    if first:       # the first answer only is an event of the student (src/learner_store.py)
        learner_store.record_event("quiz", thread_id=thread_id, message_id=message_id, item=question,
                                   source=questions[question].get("source"), correct=bool(correct),
                                   choices=HINTED if hints_of(thread_id, message_id, question) else len(questions[question]["choices"]))
    return {"question": question, "picked": picked, "correct": bool(correct), "answer": expected,
            "explanation": questions[question].get("explanation", "")}


# Found without knowing it, 1 time in...: an answer after a hint proves less, one written from nothing proves more
HINTED, WRITTEN = 2, 10


def practice_question(thread_id: str, message_id: int, question: int) -> Optional[tuple[str, dict]]:
    """("quiz" | "exam", the question as it was written) of a study of this conversation, or None."""
    with _connect() as conn:
        row = conn.execute("SELECT study_json FROM messages WHERE id = ? AND thread_id = ? AND role = 'ai'",
                           (message_id, thread_id)).fetchone()
    study = json.loads(row[0]) if row and row[0] else {}
    kind = study.get("kind")
    items = study.get({"quiz": "questions", "exam": "exam_questions"}.get(kind, "")) or []
    return (kind, items[question]) if 0 <= question < len(items) else None


def hints_of(thread_id: str, message_id: int, question: int) -> List[str]:
    with _connect() as conn:
        return _hints(conn, thread_id).get(message_id, {}).get(question, [])


def save_hint(thread_id: str, message_id: int, question: int, position: int, hint: str) -> List[str]:
    """Two clicks at once keep one hint; returns the hints of the question."""
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO study_hints (message_id, question, position, thread_id, hint, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (message_id, question, position, thread_id, hint, time.time()))
        conn.commit()
    return hints_of(thread_id, message_id, question)


def save_exam_answer(thread_id: str, message_id: int, question: int, source: Optional[dict], answer: str, correction: dict,
                     answer_seen: bool) -> dict:
    """
    Keeps an answer and its correction. The first one counts in the mastery of
    its notion when it is right or wrong; not when it is partly right, nor when
    the expected answer had been shown. Returns what is shown of it.
    """
    with _connect() as conn:
        first = not conn.execute("SELECT 1 FROM exam_answers WHERE message_id = ? AND question = ?", (message_id, question)).fetchone()
        correction = {**correction, "counted": first and not answer_seen and correction["verdict"] != "partial"}
        conn.execute("INSERT INTO exam_answers (message_id, question, thread_id, answer, correction_json, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (message_id, question, thread_id, answer, json.dumps(correction, ensure_ascii=False), time.time()))
        conn.commit()
    if first:
        learner_store.record_event("exam", thread_id=thread_id, message_id=message_id, item=question, source=source,
                                   correct=correction["verdict"] == "correct" if correction["counted"] else None,
                                   choices=HINTED if hints_of(thread_id, message_id, question) else WRITTEN)
    return {"answer": answer, **correction}


def _hints(conn, thread_id: str) -> Dict[int, Dict[int, List[str]]]:
    found: Dict[int, Dict[int, List[str]]] = {}
    for message_id, question, hint in conn.execute("SELECT message_id, question, hint FROM study_hints WHERE thread_id = ? "
                                                   "ORDER BY position", (thread_id,)):
        found.setdefault(message_id, {}).setdefault(question, []).append(hint)
    return found


def _corrections(conn, thread_id: str) -> Dict[int, Dict[int, dict]]:
    """The last answer written to each exam question, with its correction."""
    found: Dict[int, Dict[int, dict]] = {}
    for message_id, question, answer, correction in conn.execute(
            "SELECT message_id, question, answer, correction_json FROM exam_answers WHERE thread_id = ? ORDER BY id", (thread_id,)):
        found.setdefault(message_id, {})[question] = {"answer": answer, **json.loads(correction)}
    return found


def mark_flashcard(thread_id: str, message_id: int, card: int, mark: Optional[str]) -> bool:
    """
    "I knew it" / "To review" on a card of the conversation's flashcards
    (None: the mark removed), kept as an event of the student. False: no
    such card in this conversation.
    """
    with _connect() as conn:
        row = conn.execute("SELECT study_json FROM messages WHERE id = ? AND thread_id = ? AND role = 'ai'",
                           (message_id, thread_id)).fetchone()
    study = json.loads(row[0]) if row and row[0] else None
    cards = (study or {}).get("cards") or []
    if not study or study.get("kind") != "flashcards" or not 0 <= card < len(cards):
        return False
    learner_store.record_event("flashcard", thread_id=thread_id, message_id=message_id, item=card,
                               source=cards[card].get("source"), correct=None if mark is None else mark == "knew")
    return True


def _with_marks(study: dict, marks: Optional[dict]) -> dict:
    """Flashcards reopened with the student's marks ({card: "knew" | "review"})."""
    return {**study, "marks": {str(card): mark for card, mark in marks.items()}} if marks else study


def _quiz_answers(conn, thread_id: str) -> Dict[int, Dict[int, tuple]]:
    answers: Dict[int, Dict[int, tuple]] = {}
    for message_id, question, choice, correct in conn.execute(
            "SELECT message_id, question, choice, correct FROM quiz_answers WHERE thread_id = ?", (thread_id,)):
        answers.setdefault(message_id, {})[question] = (choice, bool(correct))
    return answers


def public_study(study: Optional[dict], answered: Optional[Dict[int, tuple]] = None, hints: Optional[Dict[int, List[str]]] = None,
                 corrections: Optional[Dict[int, dict]] = None) -> Optional[dict]:
    """
    A quiz checked by the server, as the student may see it: a question not
    answered yet has neither its answer nor its explanation; an answered one
    has them, with the student's first choice. A hint is there once asked.
    Exam questions: with the hints asked and the last answer corrected.
    """
    hints = hints or {}
    if study and study.get("exam_questions"):
        return {**study, "exam_questions": [
            {**q, "hints": hints.get(i, []), "attempt": (corrections or {}).get(i)} for i, q in enumerate(study["exam_questions"])]}
    if study and study.get("questions"):
        study = {**study, "questions": [{**{k: v for k, v in q.items() if k != "hint"}, "hints": hints.get(i, [])}
                                        for i, q in enumerate(study["questions"])]}
    if not study or not study.get("graded"):
        return study
    questions = []
    for i, q in enumerate(study.get("questions") or []):
        if i in (answered or {}):
            picked, correct = answered[i]
            questions.append({**q, "picked": picked, "correct": correct})
        else:
            questions.append({k: v for k, v in q.items() if k not in ("answer", "explanation")})
    return {**study, "questions": questions}


def last_tutor_turn(thread_id: str) -> Optional[Dict]:
    """
    The last answer of the conversation, if it is a tutor answer: its state
    (exercise in progress, language), the passages given to the model, the
    question it answered, and its segments (one may be a question put to the
    student). None when the last answer is from another mode (an exercise does
    not carry over a Course, Direct or study answer).
    """
    with _connect() as conn:
        answer = conn.execute(
            "SELECT id, mode, tutor_state_json, context_uids_json, segments_json FROM messages "
            "WHERE thread_id = ? AND role = 'ai' ORDER BY id DESC LIMIT 1", (thread_id,)).fetchone()
        if answer is None or answer[1] != "tutor":
            return None
        question = conn.execute(
            "SELECT content FROM messages WHERE thread_id = ? AND role = 'human' AND id < ? ORDER BY id DESC LIMIT 1",
            (thread_id, answer[0])).fetchone()
    return {"id": answer[0], "state": json.loads(answer[2]) if answer[2] else None,
            "context": json.loads(answer[3]) if answer[3] else [], "question": question[0] if question else None,
            "segments": json.loads(answer[4]) if answer[4] else []}


_RATINGS = {"up": 1, "down": -1}
_RATING_NAMES = {v: k for k, v in _RATINGS.items()}
# Previous turns copied with the feedback: enough to replay a follow-up question
FEEDBACK_HISTORY_TURNS = 3


def set_feedback(thread_id: str, message_id: int, rating: Optional[str],
                 comment: Optional[str] = None) -> Optional[Dict]:
    """
    Feedback on an answer ("up" / "down", None = removes it). The question, the
    previous turns, the answer, its sources and its scope are copied with the
    feedback. None if message_id is not an answer of this thread.
    """
    comment = (comment or "").strip() or None
    with _connect() as conn:
        answer = conn.execute(
            "SELECT content, mode, refused, sources_json, scope_json FROM messages "
            "WHERE id = ? AND thread_id = ? AND role = 'ai'", (message_id, thread_id)).fetchone()
        if answer is None:
            return None
        if rating is None:
            conn.execute("DELETE FROM feedback WHERE message_id = ?", (message_id,))
            conn.commit()
            return {"rating": None, "comment": None}
        earlier = conn.execute(
            "SELECT role, content FROM messages WHERE thread_id = ? AND id < ? AND mode = ? ORDER BY id DESC LIMIT ?",
            (thread_id, message_id, answer[1], FEEDBACK_HISTORY_TURNS * 2 + 1)).fetchall()[::-1]
        question = earlier.pop()[1] if earlier and earlier[-1][0] == "human" else None
        history = [{"role": "user" if role == "human" else "assistant", "content": content}
                   for role, content in earlier]
        while history and history[0]["role"] != "user":   # starts with a question
            history.pop(0)
        now = time.time()
        conn.execute(
            "INSERT INTO feedback (message_id, thread_id, rating, comment, question, answer, mode, refused, "
            "sources_json, scope_json, history_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(message_id) DO UPDATE SET rating = excluded.rating, comment = excluded.comment, "
            "updated_at = excluded.updated_at",
            (message_id, thread_id, _RATINGS[rating], comment, question, answer[0], answer[1], answer[2],
             answer[3], answer[4], json.dumps(history, ensure_ascii=False) if history else None, now, now))
        conn.commit()
    return {"rating": rating, "comment": comment}


def list_feedback(rating: Optional[str] = None) -> List[Dict]:
    """Saved feedback (oldest first), filtered by "up" / "down" on request."""
    where, params = ("WHERE rating = ?", (_RATINGS[rating],)) if rating else ("", ())
    with _connect() as conn:
        rows = conn.execute(
            "SELECT message_id, thread_id, rating, comment, question, answer, mode, refused, sources_json, "
            f"scope_json, history_json, created_at FROM feedback {where} ORDER BY created_at, message_id",
            params).fetchall()
    return [
        {"message_id": r[0], "thread_id": r[1], "rating": _RATING_NAMES[r[2]], "comment": r[3], "question": r[4],
         "answer": r[5], "mode": r[6], "refused": bool(r[7]), "sources": json.loads(r[8]) if r[8] else [],
         "scope": json.loads(r[9]) if r[9] else None, "history": json.loads(r[10]) if r[10] else [],
         "created_at": r[11]}
        for r in rows
    ]


def get_scope(thread_id: str) -> List[Dict]:
    """Items of a conversation's scope ([] = all the documents)."""
    with _connect() as conn:
        row = conn.execute("SELECT items_json FROM thread_scopes WHERE thread_id = ?", (thread_id,)).fetchone()
    return json.loads(row[0]) if row else []


def set_scope(thread_id: str, items: List[Dict]) -> None:
    """Saves the scope (already validated by src/retrieval/scope.py); [] = all the documents."""
    with _connect() as conn:
        if items:
            conn.execute("INSERT INTO thread_scopes (thread_id, items_json, updated_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(thread_id) DO UPDATE SET items_json = excluded.items_json, "
                         "updated_at = excluded.updated_at",
                         (thread_id, json.dumps(items, ensure_ascii=False), time.time()))
        else:
            conn.execute("DELETE FROM thread_scopes WHERE thread_id = ?", (thread_id,))
        conn.commit()


def delete_messages(thread_id: str, ids: List[int]) -> int:
    """
    Deletes messages of a conversation: they are no longer displayed nor sent to
    the LLM as history.
    An id of another thread is ignored. Returns the number deleted.
    """
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _connect() as conn:
        deleted = conn.execute(
            f"DELETE FROM messages WHERE thread_id = ? AND id IN ({placeholders})",
            (thread_id, *ids),
        ).rowcount
        for table in _PRACTICE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE thread_id = ? AND message_id IN ({placeholders})", (thread_id, *ids))
        conn.commit()
    learner_store.forget_conversation(thread_id, list(ids))
    return deleted


def delete_turn(thread_id: str, question_id: int) -> int:
    """A question of the student and the answer that follows it in the same conversation."""
    with _connect() as conn:
        asked = conn.execute("SELECT 1 FROM messages WHERE id = ? AND thread_id = ? AND role = 'human'",
                             (question_id, thread_id)).fetchone()
        answer = conn.execute("SELECT id, role FROM messages WHERE thread_id = ? AND id > ? ORDER BY id LIMIT 1",
                              (thread_id, question_id)).fetchone()
    if not asked:
        return 0
    return delete_messages(thread_id, [question_id, *([answer[0]] if answer and answer[1] == "ai" else [])])


def get_history(thread_id: str, max_turns: int = MAX_TURNS_IN_CONTEXT,
                modes: Optional[Iterable[str]] = None,
                course_text_of: Iterable[str] = ()) -> List[BaseMessage]:
    """
    Reads the history of a thread, converted to langchain objects
    (HumanMessage/AIMessage), limited to the last N turns. modes: the modes kept
    (None = all). course_text_of: modes whose answer is only read through its
    part taken from the course (course_text); a turn without any is skipped
    entirely (question included). Course mode can thus read the tutor's turns
    without ever reading a general explanation.

    Ordered by id (insertion order), not by created_at: on Windows, two
    consecutive time.time() (question, then answer) can be equal, and the order
    became arbitrary.

    Scoped by thread_id: two different threads can never mix.
    """
    limit = max_turns * 2  # one turn = 1 human message + 1 assistant message
    modes = list(modes) if modes is not None else None
    mode_filter = f"AND mode IN ({','.join('?' * len(modes))})" if modes else ""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT role, content, mode, course_text FROM (
                SELECT id, role, content, mode, course_text FROM messages
                WHERE thread_id = ? {mode_filter}
                ORDER BY id DESC
                LIMIT ?
            ) ORDER BY id ASC
            """,
            (thread_id, *(modes or []), limit),
        ).fetchall()

    partial = set(course_text_of)
    messages: List[BaseMessage] = []
    for role, content, mode, course_text in rows:
        if mode in partial and role == "ai":
            if course_text is None:
                if messages and isinstance(messages[-1], HumanMessage):
                    messages.pop()             # its question goes too
                continue
            content = course_text
        if role == "human":
            messages.append(HumanMessage(content=content))
        else:
            messages.append(AIMessage(content=content))
    return messages


def clear_thread(thread_id: str):
    """Erases the thread of ONE conversation (every mode), not the others."""
    with _connect() as conn:
        conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
        for table in _PRACTICE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))
        conn.execute("DELETE FROM thread_scopes WHERE thread_id = ?", (thread_id,))
        conn.commit()
    learner_store.forget_conversation(thread_id)


def list_threads() -> List[Dict]:
    """
    Existing conversations with a preview (first question, date), including those
    started in Direct mode.
    """
    # First human message of each thread = smallest id. (MIN(content) returned
    # the smallest message in ALPHABETICAL order.)
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT m.thread_id, m.content, m.created_at
            FROM messages m
            JOIN (
                SELECT thread_id, MIN(id) AS first_id
                FROM messages
                WHERE role = 'human'
                GROUP BY thread_id
            ) first ON m.id = first.first_id
            ORDER BY m.created_at DESC
            """
        ).fetchall()
    return [
        {"thread_id": r[0], "preview": r[1][:80], "started_at": r[2]}
        for r in rows
    ]
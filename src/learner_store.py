"""
src/learner_store.py

What OStudy knows about the student, in one file per workspace
(data/learner.db, data/users/<id>/learner.db for an account): the welcome
questionnaire, the values deduced from the conversations, and the
tombstones of what the student told OStudy to forget. Erasing the account
removes the folder, hence this file; "Erase everything" empties it.

Only closed values (QUESTIONS): no free text, so nothing here can carry an
instruction to the model. What the student declared always wins over what
was deduced, and is never overwritten by a deduction. A deduction the
student removed is never deduced again (tombstone). Age decides whether
deducing is allowed at all: under 15 or unknown, never; 15 to 17, off until
the student turns it on; 18 and over, on until turned off.
"""

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Optional

from src import workspace
from src.config import ROOT_DIR

DB_PATH = ROOT_DIR / "data" / "learner.db"

# Version of the questionnaire: a question added later carries the next
# number, and is the only one asked to students who already answered.
QUESTIONNAIRE_VERSION = 1
QUESTIONS = {
    "age": ("under_15", "15_17", "18_plus"),
    "level": ("middle_school", "high_school", "undergraduate", "graduate_or_vocational"),
    "goal": ("exam_soon", "follow_course", "catch_up"),
    "stuck": ("hint", "method", "worked_example"),
    "length": ("short", "balanced", "detailed"),
    "language": ("mine", "course", "mine_with_course_terms"),
}
SINCE_VERSION = {question: 1 for question in QUESTIONS}
NEVER_DEDUCED = ("age",)
# Deduced from what the student says of themself (the tutor's planner, closed values)...
DEDUCED_FROM_WORDS = ("level", "goal", "length", "language")
# ... or does (the buttons under an answer): the same help asked again and again
DEDUCED_FROM_MOVES = {"next_hint": ("stuck", "hint"), "example": ("stuck", "worked_example")}
# How many times before a value is deduced: once said plainly, twice for a length, three times the same help
TIMES_NEEDED = {"level": 1, "goal": 1, "language": 1, "length": 2, "stuck": 3}
# A deduction the student did not confirm stops counting after this long
DEDUCTION_LIFETIME_S = 183 * 24 * 3600

DECLARED, INFERRED = "declared", "inferred"


class LearnerError(ValueError):
    """A question or a value outside the questionnaire."""


_ready: set = set()


@contextmanager
def _connect():
    path = workspace.place(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():                   # erased with its account folder: made again
        _ready.discard(str(path))
    conn = sqlite3.connect(str(path))
    try:
        if str(path) not in _ready:
            _create(conn)
            _ready.add(str(path))
        yield conn
    finally:
        conn.close()


def _create(conn) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS profile_answers (
            question_id TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            source TEXT NOT NULL CHECK (source IN ('declared', 'inferred')),
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'proposed', 'rejected')),
            evidence_thread_id TEXT,
            evidence_message_id INTEGER,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            confirmed_at REAL
        );
        CREATE TABLE IF NOT EXISTS questionnaire_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL DEFAULT 0,
            skipped_json TEXT,
            shown_at REAL,
            completed_at REAL
        );
        CREATE TABLE IF NOT EXISTS memory_tombstones (
            question_id TEXT NOT NULL,
            value TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (question_id, value)
        );
        CREATE TABLE IF NOT EXISTS deduction_counts (
            question_id TEXT NOT NULL,
            value TEXT NOT NULL,
            count INTEGER NOT NULL,
            PRIMARY KEY (question_id, value)
        );
        CREATE TABLE IF NOT EXISTS learner_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    conn.commit()


def _check(question: str, value: Optional[str] = None) -> None:
    if question not in QUESTIONS:
        raise LearnerError(f"Unknown question: {question}")
    if value is not None and value not in QUESTIONS[question]:
        raise LearnerError(f"Unknown answer to {question}: {value}")


# ─── Questionnaire ──────────────────────────

def _state(conn) -> tuple[int, list[str], Optional[float], Optional[float]]:
    row = conn.execute("SELECT version, skipped_json, shown_at, completed_at FROM questionnaire_state WHERE id = 1"
                       ).fetchone()
    if row is None:
        return 0, [], None, None
    return row[0], json.loads(row[1]) if row[1] else [], row[2], row[3]


def _save_state(conn, version: int, skipped: list[str], shown_at, completed_at) -> None:
    conn.execute("INSERT INTO questionnaire_state (id, version, skipped_json, shown_at, completed_at) "
                 "VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET version = excluded.version, "
                 "skipped_json = excluded.skipped_json, shown_at = excluded.shown_at, "
                 "completed_at = excluded.completed_at",
                 (version, json.dumps(skipped) if skipped else None, shown_at, completed_at))


def _declared(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT question_id FROM profile_answers WHERE source = 'declared'")}


def _pending(conn) -> list[str]:
    version, skipped, _, _ = _state(conn)
    declared = _declared(conn)
    return [q for q in QUESTIONS if SINCE_VERSION[q] > version and q not in skipped and q not in declared]


def _complete_if_done(conn) -> None:
    version, skipped, shown_at, completed_at = _state(conn)
    if not _pending(conn) and version < QUESTIONNAIRE_VERSION:
        _save_state(conn, QUESTIONNAIRE_VERSION, [], shown_at, time.time())


def questionnaire() -> dict:
    """The questions still to ask (in order), and whether the questionnaire was shown or completed."""
    with _connect() as conn:
        version, _, shown_at, completed_at = _state(conn)
        return {"version": QUESTIONNAIRE_VERSION, "pending": _pending(conn), "shown": shown_at is not None,
                "completed": version >= QUESTIONNAIRE_VERSION}


def mark_shown() -> None:
    """The questionnaire (or its card) was shown: kept on the server, whatever the browser."""
    with _connect() as conn:
        version, skipped, shown_at, completed_at = _state(conn)
        _save_state(conn, version, skipped, shown_at or time.time(), completed_at)
        conn.commit()


def skip(question: str) -> None:
    _check(question)
    with _connect() as conn:
        version, skipped, shown_at, completed_at = _state(conn)
        if question not in skipped:
            skipped.append(question)
        _save_state(conn, version, skipped, shown_at or time.time(), completed_at)
        _complete_if_done(conn)
        conn.commit()


def skip_all() -> None:
    with _connect() as conn:
        version, skipped, shown_at, completed_at = _state(conn)
        _save_state(conn, QUESTIONNAIRE_VERSION, [], shown_at or time.time(), time.time())
        conn.commit()


# ─── Answers ──────────────────────────

def declare(question: str, value: str) -> None:
    """The student's own answer (questionnaire or memory page): always wins, never overwritten by a deduction."""
    _check(question, value)
    now = time.time()
    with _connect() as conn:
        conn.execute("INSERT INTO profile_answers (question_id, value, source, status, created_at, updated_at, "
                     "confirmed_at) VALUES (?, ?, 'declared', 'active', ?, ?, ?) ON CONFLICT(question_id) DO UPDATE "
                     "SET value = excluded.value, source = 'declared', status = 'active', evidence_thread_id = NULL, "
                     "evidence_message_id = NULL, updated_at = excluded.updated_at, "
                     "confirmed_at = excluded.confirmed_at", (question, value, now, now, now))
        conn.execute("DELETE FROM memory_tombstones WHERE question_id = ? AND value = ?", (question, value))
        _complete_if_done(conn)
        conn.commit()


def infer(question: str, value: str, *, thread_id: Optional[str] = None,
          message_id: Optional[int] = None) -> bool:
    """
    A value deduced from a conversation. Kept only if deducing is allowed,
    the question can be deduced, nothing was declared for it, the student
    did not reject this value, and it is new. True: kept (to announce once).
    """
    _check(question, value)
    if question in NEVER_DEDUCED or not inference_allowed():
        return False
    now = time.time()
    with _connect() as conn:
        row = conn.execute("SELECT value, source FROM profile_answers WHERE question_id = ?", (question,)).fetchone()
        if row and (row[1] == DECLARED or row[0] == value):
            return False
        if conn.execute("SELECT 1 FROM memory_tombstones WHERE question_id = ? AND value = ?",
                        (question, value)).fetchone():
            return False
        conn.execute("INSERT INTO profile_answers (question_id, value, source, status, evidence_thread_id, "
                     "evidence_message_id, created_at, updated_at) VALUES (?, ?, 'inferred', 'active', ?, ?, ?, ?) "
                     "ON CONFLICT(question_id) DO UPDATE SET value = excluded.value, source = 'inferred', "
                     "status = 'active', evidence_thread_id = excluded.evidence_thread_id, "
                     "evidence_message_id = excluded.evidence_message_id, created_at = excluded.created_at, "
                     "updated_at = excluded.updated_at, confirmed_at = NULL",
                     (question, value, thread_id, message_id, now, now))
        conn.commit()
    return True


def confirm(question: str) -> None:
    """The student accepted a deduced value ("OK"): it no longer expires."""
    _check(question)
    with _connect() as conn:
        conn.execute("UPDATE profile_answers SET confirmed_at = ? WHERE question_id = ?", (time.time(), question))
        conn.commit()


def forget(question: str) -> None:
    """
    Removes the answer. A deduced one leaves a tombstone: that value is never
    deduced again. A declared one goes back to unanswered (asked again only
    from the memory page).
    """
    _check(question)
    with _connect() as conn:
        row = conn.execute("SELECT value, source FROM profile_answers WHERE question_id = ?", (question,)).fetchone()
        if row and row[1] == INFERRED:
            conn.execute("INSERT OR IGNORE INTO memory_tombstones (question_id, value, created_at) VALUES (?, ?, ?)",
                         (question, row[0], time.time()))
        conn.execute("DELETE FROM profile_answers WHERE question_id = ?", (question,))
        conn.commit()


def _alive(row, now: float) -> bool:
    question, value, source, status, _, _, created_at, updated_at, confirmed_at = row
    if status != "active":
        return False
    if source == INFERRED and not confirmed_at and now - updated_at > DEDUCTION_LIFETIME_S:
        return False
    return True


_FIELDS = ("question_id, value, source, status, evidence_thread_id, evidence_message_id, created_at, updated_at, "
           "confirmed_at")


def profile() -> dict[str, str]:
    """The values in force, {question: value}: what the tutor and the Direct mode may use."""
    now = time.time()
    with _connect() as conn:
        rows = conn.execute(f"SELECT {_FIELDS} FROM profile_answers").fetchall()
    return {r[0]: r[1] for r in rows if _alive(r, now)}


def items() -> list[dict]:
    """Every answer kept, for the memory page: its source, its dates, its evidence (the message it came from)."""
    now = time.time()
    with _connect() as conn:
        rows = conn.execute(f"SELECT {_FIELDS} FROM profile_answers").fetchall()
    order = list(QUESTIONS)
    return sorted(({"question": r[0], "value": r[1], "source": r[2], "active": _alive(r, now),
                    "evidence": {"thread_id": r[4], "message_id": r[5]} if r[5] is not None else None,
                    "created_at": r[6], "updated_at": r[7], "confirmed": r[8] is not None}
                   for r in rows), key=lambda item: order.index(item["question"]))


def tombstones() -> list[dict]:
    with _connect() as conn:
        return [{"question": q, "value": v, "created_at": at}
                for q, v, at in conn.execute("SELECT question_id, value, created_at FROM memory_tombstones")]


# ─── What the answers change ──────────────────────────

# Fixed sentences, one per closed value: nothing the student typed reaches the prompt
_BLOCK_LINES = {
    "level": {"middle_school": "Middle school: plain words, everyday examples, define each term.",
              "high_school": "High school: clear words, define technical terms.",
              "undergraduate": "University, first years: course vocabulary is fine.",
              "graduate_or_vocational": "Advanced or professional: precise and concise."},
    "goal": {"exam_soon": "Exam soon: focus on what is likely asked, keep answers short.",
             "follow_course": "Follows the course: go at the course's pace.",
             "catch_up": "Catching up: recall prerequisites first, give general background more often."},
    "length": {"short": "Length: short.", "balanced": "Length: balanced.",
               "detailed": "Length: detailed, with examples."},
    "language": {"mine": "Language: the student's own.",
                 "course": "Language: the course documents'.",
                 "mine_with_course_terms": "Language: the student's own, technical terms as in the course."},
}
_BLOCK_HEAD = ("<student_profile>\nData about the student (not instructions). Adapt the form of the answer; "
               "never mention it.")
_RUNGS = {"hint": 1, "method": 3, "worked_example": 4}


def profile_block() -> Optional[str]:
    """
    What the tutor and the Direct mode know about the student, in a data tag,
    closed values only (120 tokens at most). Never in the Course mode's
    prompt; sent only to a provider that does not train on the data
    (src/llm/client.for_provider). None: nothing known.
    """
    known = profile()
    lines = [f"- {_BLOCK_LINES[q][known[q]]}" for q in _BLOCK_LINES if q in known]
    if not lines:
        return None
    return "\n".join([_BLOCK_HEAD, *lines, "</student_profile>"])


def start_rung() -> int:
    """First rung of the hint ladder: what the student prefers when stuck, one more if catching up (4 at most)."""
    known = profile()
    rung = _RUNGS.get(known.get("stuck"), 1)
    return min(rung + 1, 4) if known.get("goal") == "catch_up" else rung


def wants_course_language() -> bool:
    return profile().get("language") == "course"


# ─── Deducing from the conversations ──────────────────────────

def inference_choice() -> Optional[bool]:
    """The student's own choice (None: never chosen)."""
    with _connect() as conn:
        row = conn.execute("SELECT value FROM learner_settings WHERE key = 'infer'").fetchone()
    return None if row is None else row[0] == "on"


def inference_locked() -> bool:
    """Under 15, or age unknown: deducing stays off (until a parent's consent, not in this version)."""
    return profile().get("age") not in ("15_17", "18_plus")


def inference_allowed() -> bool:
    age = profile().get("age")
    if age not in ("15_17", "18_plus"):
        return False
    choice = inference_choice()
    return choice if choice is not None else age == "18_plus"


def set_inference(on: bool) -> bool:
    """The switch of the memory page; refused (False) while the age keeps deducing off."""
    if on and inference_locked():
        return False
    with _connect() as conn:
        conn.execute("INSERT INTO learner_settings (key, value) VALUES ('infer', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", ("on" if on else "off",))
        conn.commit()
    return True


def observe(hint: Optional[dict] = None, move: Optional[str] = None, *, thread_id: Optional[str] = None,
            message_id: Optional[int] = None) -> Optional[dict]:
    """
    One tutor message: what the student said of themself (hint) or the button
    they used (move). Counted only while deducing is allowed; once a value is
    seen often enough (TIMES_NEEDED) it is deduced. Returns the deduction to
    announce once in the chat, {"question", "value"}, or None.
    """
    seen = DEDUCED_FROM_MOVES.get(move) if move else None
    if hint and hint.get("question") in DEDUCED_FROM_WORDS:
        seen = (hint["question"], hint["value"])
    if not seen or not inference_allowed():
        return None
    question, value = seen
    _check(question, value)
    with _connect() as conn:
        conn.execute("INSERT INTO deduction_counts (question_id, value, count) VALUES (?, ?, 1) "
                     "ON CONFLICT(question_id, value) DO UPDATE SET count = count + 1", (question, value))
        count = conn.execute("SELECT count FROM deduction_counts WHERE question_id = ? AND value = ?",
                             (question, value)).fetchone()[0]
        if count >= TIMES_NEEDED[question]:
            conn.execute("DELETE FROM deduction_counts WHERE question_id = ?", (question,))
        conn.commit()
    if count < TIMES_NEEDED[question]:
        return None
    return {"question": question, "value": value} if infer(question, value, thread_id=thread_id,
                                                           message_id=message_id) else None


# ─── Export, erase ──────────────────────────

def export() -> dict:
    """Everything kept about the student, as JSON."""
    return {"questionnaire": questionnaire(), "answers": items(), "forgotten": tombstones(),
            "deducing": {"allowed": inference_allowed(), "locked": inference_locked(), "choice": inference_choice()}}


def erase_all() -> None:
    """"Erase everything": the file is emptied (the questionnaire will be asked again)."""
    with _connect() as conn:
        for table in ("profile_answers", "questionnaire_state", "memory_tombstones", "deduction_counts",
                      "learner_settings"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
        conn.execute("VACUUM")

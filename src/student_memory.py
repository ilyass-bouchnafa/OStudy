"""
src/student_memory.py

What OStudy remembers of the student's work, beyond the questionnaire and the
quizzes (src/learner_store.py), in the student's own learner.db.

Traces (L1): what happened, written by the code after each answer: a question
and its verdict, an exercise, a hint, an answer checked, "simpler", a study
tool. A trace holds no text: it points to the message, so deleting the message
deletes it. No model call, and nothing in the evaluation (it calls the answer
functions directly).

Notes (L2): short sentences a model writes from the traces (src/observer.py),
in four closed categories, each with the traces it rests on. The student can
confirm one, write it again (it is then locked: the model no longer changes it),
forget it (kept as forgotten, so that it is not written again), or add their own.
The tutor reads the notes the student added, wrote again or confirmed
(learner_store.profile_block), never a deduction they have not seen.
"""

import json
import time
from collections import Counter
from typing import Optional

from src import learner_store
from src.learner_store import DEDUCTION_LIFETIME_S, LearnerError

CATEGORIES = ("level", "difficulty", "explanation", "format", "about")      # about: written by the student only
MAX_NOTES = 20
MAX_NOTE_CHARS = 200

# The tutor's policies (src/generation/tutor.py) as kinds of traces
_POLICY_KINDS = {"hint": "hint", "check": "check", "rephrase": "simpler", "lookup": "lookup", "quiz": "study"}
_NO_TRACE = ("identity", "memory")


# ─── Traces (L1) ──────────────────────────

def record_trace(kind: str, *, thread_id: str, message_id: int, source: Optional[dict] = None,
                 detail: Optional[dict] = None) -> None:
    """source: the main passage of the answer (its notion is the one of its passage or page)."""
    with learner_store._connect() as conn:
        notion = learner_store._notion(conn, source) if source and source.get("drive_id") else None
        conn.execute("INSERT INTO learner_traces (kind, thread_id, message_id, drive_id, page, notion, detail_json, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (kind, thread_id, message_id, (source or {}).get("drive_id"), (source or {}).get("page"), notion,
                      json.dumps(detail, ensure_ascii=False) if detail else None, time.time()))
        conn.commit()


def record_answer(thread_id: str, mode: str, result: dict, button: Optional[str] = None) -> None:
    """The trace of one answer of the chat, whatever its mode. button: the quick reply pressed, if any."""
    ids, policy = result.get("message_ids") or [], result.get("policy")
    if not ids or policy in _NO_TRACE:
        return
    state = result.get("tutor_state") or {}
    kind = _POLICY_KINDS.get(policy, "question")
    if kind == "hint" and state.get("rung") == 1 and not state.get("attempts"):
        kind = "exercise"
    detail = {"mode": mode, "verdict": result.get("verdict"), "refused": bool(result.get("refused")) or None,
              "button": button, "rung": state.get("rung") if kind in ("exercise", "hint") else None,
              "correct": bool(state.get("solved")) if kind == "check" else None}
    record_trace(kind, thread_id=thread_id, message_id=ids[0], source=(result.get("sources") or [None])[0],
                 detail={k: v for k, v in detail.items() if v is not None})


def recent(limit: int, *, after_trace: int = 0, after_event: int = 0) -> list[dict]:
    """
    The newest traces, the answers to the quizzes and the flashcard marks
    included; "ref" names each one ("T12" a trace, "E5" an event). An exam
    answer is a trace (with what was missing): its event is only for the mastery.
    """
    with learner_store._connect() as conn:
        traces = [{"ref": f"T{r[0]}", "kind": r[1], "correct": (json.loads(r[7]) if r[7] else {}).get("correct"),
                   "notion": r[2], "drive_id": r[3], "page": r[4], "thread_id": r[5], "message_id": r[6],
                   "detail": json.loads(r[7]) if r[7] else {}, "created_at": r[8]}
                  for r in conn.execute("SELECT id, kind, notion, drive_id, page, thread_id, message_id, detail_json, "
                                        "created_at FROM learner_traces WHERE id > ? ORDER BY id DESC LIMIT ?",
                                        (after_trace, limit))]
        events = [{"ref": f"E{r[0]}", "kind": r[1], "correct": None if r[2] is None else bool(r[2]), "notion": r[3],
                   "drive_id": r[4], "page": r[5], "thread_id": r[6], "message_id": r[7], "detail": {}, "created_at": r[8]}
                  for r in conn.execute("SELECT id, kind, correct, notion, drive_id, page, thread_id, message_id, created_at "
                                        "FROM learner_events WHERE id > ? AND kind != 'exam' ORDER BY id DESC LIMIT ?", (after_event, limit))]
    return sorted([*traces, *events], key=lambda t: -t["created_at"])[:limit]


def count() -> int:
    with learner_store._connect() as conn:
        return sum(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                   for table in ("learner_traces", "learner_events WHERE kind != 'exam'"))


# ─── Notes of the observer (L2) ──────────────────────────

def notes() -> list[dict]:
    """The notes kept, the newest first, each with its evidence; one not confirmed for six months has expired."""
    limit = time.time() - DEDUCTION_LIFETIME_S
    with learner_store._connect() as conn:
        evidence: dict = {}
        for note_id, ref, thread_id, message_id in conn.execute("SELECT note_id, ref, thread_id, message_id "
                                                                "FROM note_evidence ORDER BY rowid"):
            evidence.setdefault(note_id, []).append({"ref": ref, "thread_id": thread_id, "message_id": message_id})
        rows = conn.execute("SELECT id, category, text, locked, confirmed_at, created_at, updated_at FROM learner_notes "
                            "WHERE status = 'active' AND (locked = 1 OR confirmed_at IS NOT NULL OR updated_at > ?) "
                            "ORDER BY updated_at DESC, id DESC", (limit,)).fetchall()
    return [{"id": r[0], "category": r[1], "text": r[2], "edited": bool(r[3]), "confirmed": r[4] is not None,
             "created_at": r[5], "updated_at": r[6], "evidence": evidence.get(r[0], [])} for r in rows]


def forgotten() -> list[str]:
    """The notes the student removed: never written again."""
    with learner_store._connect() as conn:
        return [r[0] for r in conn.execute("SELECT text FROM learner_notes WHERE status = 'forgotten' ORDER BY id DESC")]


def _plain(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def add_note(category: str, text: str, evidence: list[dict]) -> bool:
    """False: already there, forgotten by the student, or too many notes."""
    if category not in CATEGORIES:
        raise LearnerError(f"Unknown category: {category}")
    known = {_plain(n["text"]) for n in notes()}
    if _plain(text) in known | {_plain(t) for t in forgotten()} or len(known) >= MAX_NOTES:
        return False
    now = time.time()
    with learner_store._connect() as conn:
        note_id = conn.execute("INSERT INTO learner_notes (category, text, created_at, updated_at) VALUES (?, ?, ?, ?)",
                               (category, text, now, now)).lastrowid
        _link(conn, note_id, evidence)
        conn.commit()
    return True


def _link(conn, note_id: int, evidence: list[dict]) -> None:
    conn.executemany("INSERT OR IGNORE INTO note_evidence (note_id, ref, thread_id, message_id) VALUES (?, ?, ?, ?)",
                     [(note_id, e["ref"], e["thread_id"], e["message_id"]) for e in evidence])


def rewrite_note(note_id: int, text: str, evidence: list[dict]) -> bool:
    """By the observer: refused on a note the student wrote again or confirmed."""
    if _plain(text) in {_plain(t) for t in forgotten()}:
        return False
    with learner_store._connect() as conn:
        done = conn.execute("UPDATE learner_notes SET text = ?, updated_at = ? WHERE id = ? AND status = 'active' "
                            "AND locked = 0 AND confirmed_at IS NULL", (text, time.time(), note_id)).rowcount
        if done:
            _link(conn, note_id, evidence)
        conn.commit()
    return bool(done)


def drop_note(note_id: int) -> bool:
    """By the observer: a note the new traces contradict; refused on one the student confirmed or wrote again."""
    with learner_store._connect() as conn:
        done = conn.execute("DELETE FROM learner_notes WHERE id = ? AND status = 'active' AND locked = 0 "
                            "AND confirmed_at IS NULL", (note_id,)).rowcount
        if done:
            conn.execute("DELETE FROM note_evidence WHERE note_id = ?", (note_id,))
        conn.commit()
    return bool(done)


OVERCOME_AFTER = 3


def drop_overcome() -> int:
    """
    A difficulty the student has got over leaves: on its notions, the last
    OVERCOME_AFTER checked answers are right. Decided by the code: the model
    kept "you mix up…" after seven right answers. A note the student confirmed
    or wrote again stays.
    """
    checked = [t for t in recent(1000) if t["correct"] is not None and t["notion"]]      # the newest first
    notion_of, dropped = {t["ref"]: t["notion"] for t in checked}, 0
    for note in notes():
        notions = {notion_of[e["ref"]] for e in note["evidence"] if e["ref"] in notion_of}
        last = [t["correct"] for t in checked if t["notion"] in notions][:OVERCOME_AFTER]
        if note["category"] == "difficulty" and len(last) == OVERCOME_AFTER and all(last):
            dropped += drop_note(note["id"])
    return dropped


def _by_student(note_id: int, change: str, values: tuple) -> None:
    with learner_store._connect() as conn:
        done = conn.execute(f"UPDATE learner_notes SET {change} WHERE id = ? AND status = 'active'", (*values, note_id)).rowcount
        conn.commit()
    if not done:
        raise LearnerError("This note no longer exists.")


def confirm_note(note_id: int) -> None:
    _by_student(note_id, "confirmed_at = ?", (time.time(),))


def edit_note(note_id: int, text: str) -> None:
    """The student's words: locked, the observer no longer changes it."""
    text = " ".join(text.split())[:MAX_NOTE_CHARS]
    if not text:
        raise LearnerError("A note cannot be empty.")
    now = time.time()
    _by_student(note_id, "text = ?, locked = 1, confirmed_at = ?, updated_at = ?", (text, now, now))


def write_note(category: str, text: str) -> None:
    """A sentence the student adds about themself: theirs, without evidence, never changed by the model."""
    text = " ".join(text.split())[:MAX_NOTE_CHARS]
    if category not in CATEGORIES or not text:
        raise LearnerError("A note cannot be empty.")
    written = notes()
    if _plain(text) in {_plain(n["text"]) for n in written}:
        raise LearnerError("This is already noted.")
    if sum(n["edited"] for n in written) >= MAX_NOTES:
        raise LearnerError(f"{MAX_NOTES} notes of your own at most: remove one first.")
    now = time.time()
    with learner_store._connect() as conn:
        conn.execute("INSERT INTO learner_notes (category, text, locked, confirmed_at, created_at, updated_at) VALUES (?, ?, 1, ?, ?, ?)",
                     (category, text, now, now, now))
        conn.commit()


def forget_note(note_id: int) -> None:
    _by_student(note_id, "status = 'forgotten', updated_at = ?", (time.time(),))
    with learner_store._connect() as conn:
        conn.execute("DELETE FROM note_evidence WHERE note_id = ?", (note_id,))
        conn.commit()


# ─── The three layers together ──────────────────────────

TRACES_SHOWN = 50
RECENT_DAYS, WEEK_DAYS = 28, 7
NOTIONS_SHOWN = 6
_DAY_S = 24 * 3600


def _period(traces: list[dict], name: str) -> dict:
    """What a stretch of days was about: how much, on how many days, which work, which notions."""
    kinds, notions = Counter(t["kind"] for t in traces), Counter()
    for trace in traces:
        if trace["notion"]:
            notions[(trace["drive_id"], trace["notion"])] += 1
    return {"period": name, "traces": len(traces), "kinds": dict(kinds.most_common()),
            "days": len({time.strftime("%Y-%m-%d", time.localtime(t["created_at"])) for t in traces}),
            "notions": [{"notion": n, "drive_id": d, "traces": k} for (d, n), k in notions.most_common(NOTIONS_SHOWN)]}


def recent_sheet(now: Optional[float] = None) -> list[dict]:
    """The last seven days, then the three weeks before them; a period without any work is left out."""
    now = now or time.time()
    traces = [t for t in recent(100_000) if t["created_at"] > now - RECENT_DAYS * _DAY_S]
    week = [t for t in traces if t["created_at"] > now - WEEK_DAYS * _DAY_S]
    earlier = [t for t in traces if t["created_at"] <= now - WEEK_DAYS * _DAY_S]
    return [_period(part, name) for part, name in ((week, "week"), (earlier, "earlier")) if part]


def knowledge_sheet() -> dict[str, list[dict]]:
    """
    The notions by how well they are known: familiar, practicing, unsure (the
    answers to the quizzes decide, learner_store.facts), met: worked on, never
    tested enough to say.
    """
    sheet: dict[str, list[dict]] = {"familiar": [], "practicing": [], "unsure": [], "met": []}
    names = {"mastered": "familiar", "working": "practicing", "weak": "unsure"}
    known = set()
    for fact in learner_store.facts():
        known.add((fact["drive_id"], fact["notion"]))
        sheet[names[fact["state"]]].append({k: fact[k] for k in ("notion", "drive_id", "answers", "correct", "traces")})
    met = Counter((t["drive_id"], t["notion"]) for t in recent(100_000) if t["notion"])
    sheet["met"] = [{"notion": n, "drive_id": d, "answers": 0, "correct": 0, "traces": k}
                    for (d, n), k in met.most_common() if (d, n) not in known]
    return sheet


def layers(limit: int = TRACES_SHOWN) -> dict:
    """
    What is kept about the student: the traces (L1), what is concluded from
    them (L2: the facts computed per notion, the notes the model wrote), the
    synthesis (L3) in four sheets: recent and knowledge, computed here; profile
    (the notes on the level and the difficulties) and preferences (the answers
    kept, the notes on the form), which are the lists below sorted by category:
    nothing is said in a sheet that has no evidence in the layer before.
    """
    traces, facts, written = recent(limit), learner_store.facts(), notes()
    profile = [item for item in learner_store.items() if item.get("active", True)]
    recently, knowledge = recent_sheet(), knowledge_sheet()
    about = [n for n in written if n["category"] in ("level", "difficulty", "about")]
    sheets = (recently, any(knowledge.values()), about, profile or len(written) > len(about))
    return {"traces": traces, "facts": facts, "notes": written, "profile": profile,
            "recent": recently, "knowledge": knowledge,
            "counts": {"traces": count(), "facts": len(facts) + len(written), "profile": sum(map(bool, sheets))}}

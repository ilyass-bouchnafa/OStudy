"""
src/skills.py

Skills: saved instructions that work on the user's documents, called with
"@" or from "+" in a conversation (run by src/generation/study.py).

  - Built-in skills: written and checked here (quiz, revision sheet,
    summary...). Their output can be structured (a quiz is checked by the
    code), so their instructions are not editable. They can be removed from
    the active list ("Available" in the library), never deleted.
  - The user's skills: free instructions, output = Markdown text in which
    every sentence or bullet cites its page. Created, edited and deleted by
    the user only. Whatever they say, they cannot lift the rules of a
    grounded answer (study.py puts them under those rules).

Stored with the settings (data/settings.db), per owner ("local" for now).
"""

import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass, field
from typing import Optional

from src import workspace
from src import settings_store

INPUT_MODES = ("topic", "text")       # what is typed after the tag: a topic to search, or a text to work on
# (built-in "compare" takes "notions": "trigger vs procedure")
LENGTHS = ("short", "medium", "long")
NAME_MAX, DESCRIPTION_MAX, INSTRUCTIONS_MIN, INSTRUCTIONS_MAX = 40, 120, 10, 2000
MAX_CUSTOM = 50


GLOSSARY_INSTRUCTIONS = """A glossary of the terms a student must know in these excerpts.
- A Markdown table with two columns: Term | Definition. One row per term, in alphabetical order.
- Terms: the notions, technical words, commands and acronyms that the excerpts define or explain. Not ordinary words.
- Definition: one sentence, as the course puts it, ending with the excerpt id in brackets.
- Leave out a term that the excerpts name without explaining it."""

CORRECT_INSTRUCTIONS = """The user's text is the user's answer to an exam question, or what the user remembers of the course. Correct it against the excerpts, for a student revising.
### Correct
The statements of the text that the excerpts confirm as written, one bullet each, with the excerpt id. A statement that mixes something true and something false goes under Wrong, not here.
### Wrong
Each statement that the excerpts contradict: quote it briefly, then give the right version as the excerpts state it, with the excerpt id.
### Missing
The important points of the excerpts on the same subject that the text leaves out, one bullet each, with the excerpt id.
### Not checked
The statements that the excerpts neither confirm nor contradict, in plain words, without an id. Never put under Wrong a statement only because the excerpts do not mention it.
Leave out a heading that would be empty. End with one sentence: the overall verdict."""


class SkillError(ValueError):
    """Invalid or forbidden change (message shown as is)."""


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    handle: str                       # "@handle" in the box
    description: str
    renderer: str                     # quiz | sheet | summary | flashcards | compare | exam | text (how shown)
    builtin: bool
    instructions: Optional[str] = None   # the user's skills only
    input_mode: str = "topic"
    length: str = "medium"
    keywords: tuple = field(default_factory=tuple)   # other words that find it after "@" (French...)
    default_active: bool = True       # built-in skills off by default wait in "Available"

    def to_dict(self, active: bool) -> dict:
        data = asdict(self)
        data["keywords"] = list(self.keywords)
        data["active"] = active
        del data["default_active"]
        return data


BUILTINS = (
    Skill("quiz", "Quiz", "quiz", "Multiple-choice questions", "quiz", True, keywords=("qcm", "mcq")),
    Skill("sheet", "Revision sheet", "sheet", "What to know, point by point", "sheet", True,
          keywords=("revision", "fiche")),
    Skill("summary", "Summary", "summary", "The main ideas", "summary", True, keywords=("resume", "synthese")),
    Skill("flashcards", "Flashcards", "flashcards", "A question on the front, its answer on the back", "flashcards",
          True, keywords=("cartes", "cards", "flash")),
    Skill("compare", "Compare", "compare", "Two or three notions side by side, in a table", "compare", True,
          input_mode="notions", keywords=("comparer", "comparaison", "versus", "vs", "difference")),
    Skill("exam", "Exam questions", "exam", "Questions likely at the exam, from your past exams and the course", "exam",
          True, keywords=("examen", "annales", "partiel", "probable")),
    Skill("mindmap", "Mind map", "mindmap", "The notions and how they fit together, as a tree", "mindmap", True,
          keywords=("carte", "mentale", "mind", "map", "schema")),
    # Built-in skills written like a user's own (cited text), ready to add from the library
    Skill("glossary", "Glossary", "glossary", "The terms to know, each with its definition", "text", True,
          instructions=GLOSSARY_INSTRUCTIONS, length="long", keywords=("glossaire", "lexique", "termes"),
          default_active=False),
    Skill("correct", "Check my answer", "correct", "Paste your answer: what is right, wrong or missing", "text", True,
          instructions=CORRECT_INSTRUCTIONS, input_mode="text", length="medium",
          keywords=("corrige", "corriger", "correction", "verifie"), default_active=False),
)
_BUILTIN_BY_ID = {s.id: s for s in BUILTINS}
_INACTIVE_PREFERENCE = "skills.inactive"     # built-in skills on by default, removed by the user
_ENABLED_PREFERENCE = "skills.enabled"       # built-in skills off by default, added by the user


def _connect():
    settings_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings_store.DB_PATH)      # read at call time: tests point it elsewhere
    conn.execute("""CREATE TABLE IF NOT EXISTS skills (
        owner_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, handle TEXT NOT NULL,
        description TEXT NOT NULL, instructions TEXT NOT NULL, input_mode TEXT NOT NULL, length TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY (owner_id, id))""")
    return conn


def _row_to_skill(row) -> tuple[Skill, bool]:
    skill_id, name, handle, description, instructions, input_mode, length, active = row
    return Skill(skill_id, name, handle, description, "text", False, instructions, input_mode, length), bool(active)


def _inactive_builtins(owner_id: str) -> set:
    removed = set(settings_store.get_preference(_INACTIVE_PREFERENCE, owner_id) or [])
    added = set(settings_store.get_preference(_ENABLED_PREFERENCE, owner_id) or [])
    return {s.id for s in BUILTINS if (s.id in removed if s.default_active else s.id not in added)}


def list_skills(owner_id: Optional[str] = None) -> list[dict]:
    """Built-in skills, then the user's own (oldest first), each with "active"."""
    owner_id = owner_id or workspace.current()
    inactive = _inactive_builtins(owner_id)
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT id, name, handle, description, instructions, input_mode, length, active "
                            "FROM skills WHERE owner_id = ? ORDER BY created_at", (owner_id,)).fetchall()
    return ([s.to_dict(s.id not in inactive) for s in BUILTINS]
            + [skill.to_dict(active) for skill, active in map(_row_to_skill, rows)])


def get_skill(skill_id: str, owner_id: Optional[str] = None) -> Optional[Skill]:
    owner_id = owner_id or workspace.current()
    if skill_id in _BUILTIN_BY_ID:
        return _BUILTIN_BY_ID[skill_id]
    with closing(_connect()) as conn:
        row = conn.execute("SELECT id, name, handle, description, instructions, input_mode, length, active "
                           "FROM skills WHERE owner_id = ? AND id = ?", (owner_id, skill_id)).fetchone()
    return _row_to_skill(row)[0] if row else None


def handle_of(name: str) -> str:
    """"Résumé oral (2 min)" -> "resume-oral-2-min"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:30].strip("-")


def check_draft(name: str, description: str, instructions: str, input_mode: str, length: str) -> dict:
    """Cleaned fields of a user's skill; SkillError says what is wrong."""
    name, description, instructions = (name or "").strip(), (description or "").strip(), (instructions or "").strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise SkillError(f"The name must have 1 to {NAME_MAX} characters.")
    if not handle_of(name):
        raise SkillError("The name needs at least one letter or digit.")
    if len(description) > DESCRIPTION_MAX:
        raise SkillError(f"The description must have at most {DESCRIPTION_MAX} characters.")
    if not INSTRUCTIONS_MIN <= len(instructions) <= INSTRUCTIONS_MAX:
        raise SkillError(f"The instructions must have {INSTRUCTIONS_MIN} to {INSTRUCTIONS_MAX} characters.")
    if input_mode not in INPUT_MODES or length not in LENGTHS:
        raise SkillError("Unknown input or length.")
    return {"name": name, "description": description, "instructions": instructions,
            "input_mode": input_mode, "length": length}


def draft_skill(name: str, description: str, instructions: str, input_mode: str = "topic",
                length: str = "medium") -> Skill:
    """A skill that is not saved: "Try" in the editor."""
    fields = check_draft(name, description, instructions, input_mode, length)
    return Skill("draft", fields["name"], handle_of(fields["name"]), fields["description"], "text", False,
                 fields["instructions"], fields["input_mode"], fields["length"])


def _check_handle(conn, handle: str, owner_id: str, skill_id: Optional[str]) -> None:
    taken = {s.handle for s in BUILTINS} | {k for s in BUILTINS for k in s.keywords}
    taken |= {row[0] for row in conn.execute("SELECT handle FROM skills WHERE owner_id = ? AND id != ?",
                                             (owner_id, skill_id or ""))}
    if handle in taken:
        raise SkillError(f'A skill is already called "@{handle}". Choose another name.')


def create_skill(name: str, description: str, instructions: str, input_mode: str = "topic", length: str = "medium",
                 owner_id: Optional[str] = None) -> dict:
    owner_id = owner_id or workspace.current()
    fields = check_draft(name, description, instructions, input_mode, length)
    handle, now = handle_of(fields["name"]), time.time()
    skill_id = f"my-{uuid.uuid4().hex[:8]}"
    with closing(_connect()) as conn, conn:
        if conn.execute("SELECT COUNT(*) FROM skills WHERE owner_id = ?", (owner_id,)).fetchone()[0] >= MAX_CUSTOM:
            raise SkillError(f"{MAX_CUSTOM} skills at most: delete one first.")
        _check_handle(conn, handle, owner_id, None)
        conn.execute("INSERT INTO skills VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                     (owner_id, skill_id, fields["name"], handle, fields["description"], fields["instructions"],
                      fields["input_mode"], fields["length"], now, now))
    return get_skill(skill_id, owner_id).to_dict(True)


def _own(skill_id: str, action: str) -> None:
    if skill_id in _BUILTIN_BY_ID:
        raise SkillError(f"Built-in skills cannot be {action}; remove it from your active skills instead.")


def update_skill(skill_id: str, name: str, description: str, instructions: str, input_mode: str = "topic",
                 length: str = "medium", owner_id: Optional[str] = None) -> Optional[dict]:
    """None if the skill is not the user's."""
    owner_id = owner_id or workspace.current()
    _own(skill_id, "edited")
    fields = check_draft(name, description, instructions, input_mode, length)
    handle = handle_of(fields["name"])
    with closing(_connect()) as conn, conn:
        _check_handle(conn, handle, owner_id, skill_id)
        updated = conn.execute(
            "UPDATE skills SET name = ?, handle = ?, description = ?, instructions = ?, input_mode = ?, length = ?, "
            "updated_at = ? WHERE owner_id = ? AND id = ?",
            (fields["name"], handle, fields["description"], fields["instructions"], fields["input_mode"],
             fields["length"], time.time(), owner_id, skill_id)).rowcount
    return _with_state(skill_id, owner_id) if updated else None


def delete_skill(skill_id: str, owner_id: Optional[str] = None) -> bool:
    owner_id = owner_id or workspace.current()
    _own(skill_id, "deleted")
    with closing(_connect()) as conn, conn:
        return conn.execute("DELETE FROM skills WHERE owner_id = ? AND id = ?", (owner_id, skill_id)).rowcount > 0


def set_active(skill_id: str, active: bool, owner_id: Optional[str] = None) -> Optional[dict]:
    """In the "@" list (active) or only in the library (available). None if unknown."""
    owner_id = owner_id or workspace.current()
    if skill_id in _BUILTIN_BY_ID:
        default_on = _BUILTIN_BY_ID[skill_id].default_active
        name = _INACTIVE_PREFERENCE if default_on else _ENABLED_PREFERENCE
        listed = set(settings_store.get_preference(name, owner_id) or []) - {skill_id}
        if active != default_on:
            listed.add(skill_id)
        settings_store.set_preference(name, sorted(listed) or None, owner_id)
    else:
        with closing(_connect()) as conn, conn:
            if not conn.execute("UPDATE skills SET active = ? WHERE owner_id = ? AND id = ?",
                                (int(active), owner_id, skill_id)).rowcount:
                return None
    return _with_state(skill_id, owner_id)


def _with_state(skill_id: str, owner_id: str) -> Optional[dict]:
    return next((s for s in list_skills(owner_id) if s["id"] == skill_id), None)

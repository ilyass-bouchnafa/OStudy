"""
src/generation/conversation_store.py

Corrige la fuite de memoire entre sessions.

Probleme initial dans llm_chain.py :
---------------------------------------
    _history = []   # variable globale au niveau du MODULE

Toutes les requetes, quel que soit le thread_id/conversation_id envoye
par le frontend, lisaient/ecrivaient dans CETTE MEME liste partagee.
Meme en mono-utilisateur (un seul etudiant), c'est un bug reel des qu'il
ouvre deux conversations en parallele (deux onglets, ou "nouvelle
conversation" sans recharger le serveur) : les messages de la
conversation A se retrouvent injectes comme historique dans la
conversation B. De plus, un redemarrage du serveur (tres frequent en
dev local) efface tout instantanement.

Pourquoi SQLite et pas juste un dict en memoire scope par thread_id ?
-------------------------------------------------------------------------
Un dict en memoire scope par thread_id aurait deja corrige le melange
entre conversations, mais pas la perte au redemarrage. Avec SQLite (un
fichier .db local), l'etudiant peut fermer son PC, rouvrir l'app le
lendemain, et retrouver ses conversations -- comportement attendu d'un
outil de travail academique sur plusieurs semaines (cf. NotebookLM, qui
garde l'historique des "notebooks").
"""

import json
import sqlite3
import time
from typing import Dict, Iterable, List, Optional
from contextlib import contextmanager

from langchain.schema import HumanMessage, AIMessage, BaseMessage

from src.config import CONVERSATIONS_DB
from src import learner_store, workspace

# Surchargeable (CONVERSATIONS_DB) : l'evaluation et les tests utilisent leur
# propre base pour ne jamais polluer ni lire les conversations reelles.
DB_PATH = CONVERSATIONS_DB

# Nombre de tours (paires question/reponse) gardes comme contexte envoye
# au LLM. 3 : le planificateur, qui resout les references avant
# la recherche, n'en voyait deja que 3 (query_planner.HISTORY_TURNS) ; 5 tours
# de reponses longues (p75) ajoutaient ~1 900 tokens a chaque generation,
# 2x un prompt median, pour une limite Groq de 8 000 tokens/min.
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


# Un seul fil par conversation : chaque message porte son mode ("rag" ou
# "direct"), et la reponse RAG ses sources et ses indicateurs (refus, reponse
# sans citation), pour reafficher une conversation rouverte telle qu'elle a eu
# lieu. Les modes ne se melangent qu'a la LECTURE (get_history(modes=...)).
_ADDED_COLUMNS = {
    "mode": "TEXT NOT NULL DEFAULT 'rag'",
    "sources_json": "TEXT",
    "refused": "INTEGER NOT NULL DEFAULT 0",
    "unsourced": "INTEGER NOT NULL DEFAULT 0",
    # Perimetre de recherche utilise pour une reponse (None = tous les documents)
    "scope_json": "TEXT",
    # Refus de justesse : sujets les plus proches des documents (llm_chain.near_topics)
    "suggestions_json": "TEXT",
    # Outil de revision (src/generation/study.py) : quiz, nombre de passages lus
    "study_json": "TEXT",
    # Reponse du Tuteur : sa partie tiree du cours (citee), seule lue par le mode
    # Cours ; NULL = rien du cours (explication generale seulement)
    "course_text": "TEXT",
    # Reponse du Tuteur : ses blocs [{"kind": "course" | "general", "text"}],
    # le verdict et la politique choisis par le code, les passages donnes au
    # modele (chunk_uid, drive_id, page) pour les reutiliser au tour suivant
    "segments_json": "TEXT",
    "verdict": "TEXT",
    "policy": "TEXT",
    "context_uids_json": "TEXT",
    # Reponse du Tuteur : langue de la conversation et exercice en cours (cran
    # de l'echelle d'indices, tentatives, reponse attendue), src/generation/tutor.py
    "tutor_state_json": "TEXT",
}
# Ancien format : messages du mode Direct ranges sous un thread "direct:<id>"
_LEGACY_DIRECT_PREFIX = "direct:"


def init_db():
    """Cree la table, ou migre une base existante (idempotent). A appeler au demarrage."""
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
    # Les ids sont globaux et croissants : une fois fusionnes, les messages
    # RAG et Direct d'une conversation restent dans l'ordre chronologique.
    conn.execute(
        "UPDATE messages SET thread_id = substr(thread_id, ?), mode = 'direct' WHERE thread_id LIKE ?",
        (len(_LEGACY_DIRECT_PREFIX) + 1, _LEGACY_DIRECT_PREFIX + "%"),
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_thread_id ON messages(thread_id)")
    # Perimetre choisi pour une conversation (src/retrieval/scope.py) ;
    # pas de ligne = tous les documents
    conn.execute("""
        CREATE TABLE IF NOT EXISTS thread_scopes (
            thread_id TEXT PRIMARY KEY,
            items_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    # Avis sur une reponse (pouce haut / bas, commentaire). La question, la
    # reponse et ses sources sont copiees : un avis negatif reste une
    # question candidate au jeu de test meme si la question est ensuite
    # modifiee (ce qui supprime la reponse) ou la conversation effacee.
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
    conn.commit()


def append_message(thread_id: str, role: str, content: str, *, mode: str = "rag",
                   sources: Optional[list] = None, refused: bool = False, unsourced: bool = False,
                   scope: Optional[dict] = None, suggestions: Optional[list] = None,
                   study: Optional[dict] = None, course_text: Optional[str] = None,
                   segments: Optional[list] = None, verdict: Optional[str] = None, policy: Optional[str] = None,
                   context: Optional[list] = None, tutor_state: Optional[dict] = None) -> int:
    """Ajoute un message au fil d'une conversation ; retourne son id."""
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
    """Tout le fil d'une conversation, les deux modes, avec ids, sources, indicateurs et avis (affichage)."""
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
    marks = learner_store.flashcard_marks(thread_id)
    return [
        {"id": r[0], "role": r[1], "content": r[2], "mode": r[3],
         "sources": json.loads(r[4]) if r[4] else [], "refused": bool(r[5]), "unsourced": bool(r[6]),
         "scope": json.loads(r[7]) if r[7] else None, "suggestions": json.loads(r[8]) if r[8] else [],
         "feedback": {"rating": _RATING_NAMES[r[9]], "comment": r[10]} if r[9] is not None else None,
         "study": _with_marks(public_study(json.loads(r[11]), answers.get(r[0])), marks.get(r[0])) if r[11] else None,
         "segments": json.loads(r[12]) if r[12] else None, "verdict": r[13], "policy": r[14],
         "tutor_state": json.loads(r[15]) if r[15] else None}
        for r in rows
    ]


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
                                   choices=len(questions[question]["choices"]))
    return {"question": question, "picked": picked, "correct": bool(correct), "answer": expected,
            "explanation": questions[question].get("explanation", "")}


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


def public_study(study: Optional[dict], answered: Optional[Dict[int, tuple]] = None) -> Optional[dict]:
    """
    A quiz checked by the server, as the student may see it: a question not
    answered yet has neither its answer nor its explanation; an answered one
    has them, with the student's first choice. Other studies: unchanged.
    """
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
    (exercise in progress, language), the passages given to the model, and
    the question it answered. None when the last answer is from another mode
    (an exercise does not carry over a Course, Direct or study answer).
    """
    with _connect() as conn:
        answer = conn.execute(
            "SELECT id, mode, tutor_state_json, context_uids_json FROM messages "
            "WHERE thread_id = ? AND role = 'ai' ORDER BY id DESC LIMIT 1", (thread_id,)).fetchone()
        if answer is None or answer[1] != "tutor":
            return None
        question = conn.execute(
            "SELECT content FROM messages WHERE thread_id = ? AND role = 'human' AND id < ? ORDER BY id DESC LIMIT 1",
            (thread_id, answer[0])).fetchone()
    return {"id": answer[0], "state": json.loads(answer[2]) if answer[2] else None,
            "context": json.loads(answer[3]) if answer[3] else [], "question": question[0] if question else None}


_RATINGS = {"up": 1, "down": -1}
_RATING_NAMES = {v: k for k, v in _RATINGS.items()}
# Tours precedents copies avec un avis : de quoi rejouer une question de suivi
FEEDBACK_HISTORY_TURNS = 3


def set_feedback(thread_id: str, message_id: int, rating: Optional[str],
                 comment: Optional[str] = None) -> Optional[Dict]:
    """
    Avis sur une reponse ("up" / "down", None = retire l'avis). La question,
    les tours precedents, la reponse, ses sources et son perimetre sont
    copies avec l'avis. None si message_id n'est pas une reponse de ce fil.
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
        while history and history[0]["role"] != "user":   # commence par une question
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
    """Avis enregistres (les plus anciens d'abord), filtres par "up" / "down" si demande."""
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
    """Elements du perimetre d'une conversation ([] = tous les documents)."""
    with _connect() as conn:
        row = conn.execute("SELECT items_json FROM thread_scopes WHERE thread_id = ?", (thread_id,)).fetchone()
    return json.loads(row[0]) if row else []


def set_scope(thread_id: str, items: List[Dict]) -> None:
    """Enregistre le perimetre (deja valide par src/retrieval/scope.py) ; [] = tous les documents."""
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
    Supprime des messages d'une conversation : ils ne sont plus affiches
    ni renvoyes au LLM comme historique.
    Un id d'un autre thread est ignore. Retourne le nombre supprime.
    """
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _connect() as conn:
        deleted = conn.execute(
            f"DELETE FROM messages WHERE thread_id = ? AND id IN ({placeholders})",
            (thread_id, *ids),
        ).rowcount
        conn.execute(f"DELETE FROM quiz_answers WHERE thread_id = ? AND message_id IN ({placeholders})",
                     (thread_id, *ids))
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
    Recupere l'historique d'un thread, converti en objets langchain
    (HumanMessage/AIMessage), limite aux N derniers tours. modes : modes
    gardes (None = tous). course_text_of : modes dont la reponse n'est lue
    que par sa partie tiree du cours (course_text) ; un tour sans partie du
    cours est saute en entier (question comprise). Le mode Cours lit ainsi
    les tours du Tuteur sans jamais lire une explication generale.

    Ordre par id (ordre d'insertion), pas par created_at : sous Windows,
    deux time.time() consecutifs (question puis reponse) peuvent etre egaux
    et l'ordre devenait alors arbitraire.

    Le scoping par thread_id est la correction principale : deux threads
    differents ne peuvent jamais se melanger, contrairement a l'ancienne
    liste globale.
    """
    limit = max_turns * 2  # un tour = 1 message humain + 1 message IA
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
    """Efface le fil d'UNE conversation (les deux modes), pas les autres."""
    with _connect() as conn:
        conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
        conn.execute("DELETE FROM quiz_answers WHERE thread_id = ?", (thread_id,))
        conn.execute("DELETE FROM thread_scopes WHERE thread_id = ?", (thread_id,))
        conn.commit()
    learner_store.forget_conversation(thread_id)


def list_threads() -> List[Dict]:
    """
    Conversations existantes avec un apercu (premiere question, date), y
    compris celles commencees en mode Direct.
    """
    # Premier message humain de chaque thread = plus petit id. (MIN(content)
    # renvoyait le message le plus petit dans l'ordre ALPHABETIQUE.)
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
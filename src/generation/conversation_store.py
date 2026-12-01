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

import os
import sqlite3
import time
from pathlib import Path
from typing import List, Dict
from contextlib import contextmanager

from langchain.schema import HumanMessage, AIMessage, BaseMessage

# Surchargeable (CONVERSATIONS_DB) : l'evaluation utilise sa propre base pour
# ne jamais polluer ni lire les conversations reelles.
DB_PATH = Path(os.getenv("CONVERSATIONS_DB") or Path(__file__).parent.parent.parent / "data" / "conversations.db")

# Nombre de tours (paires question/reponse) gardes comme contexte envoye
# au LLM. 3 (TODO 3.12) : le planificateur, qui resout les references avant
# la recherche, n'en voyait deja que 3 (query_planner.HISTORY_TURNS) ; 5 tours
# de reponses longues (p75) ajoutaient ~1 900 tokens a chaque generation,
# 2x un prompt median, pour une limite Groq de 8 000 tokens/min.
MAX_TURNS_IN_CONTEXT = 3


@contextmanager
def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    """Cree les tables si elles n'existent pas. A appeler au demarrage de l'app."""
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('human', 'ai')),
                content TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_thread_id ON messages(thread_id)")
        conn.commit()


def append_message(thread_id: str, role: str, content: str) -> int:
    """Ajoute un message a l'historique d'un thread donne ; retourne son id."""
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO messages (thread_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (thread_id, role, content, time.time()),
        )
        conn.commit()
        return cursor.lastrowid


def get_messages(thread_id: str) -> List[Dict]:
    """Tout l'historique d'un thread avec les ids (affichage, suppression d'un message)."""
    with _connect() as conn:
        rows = conn.execute("SELECT id, role, content FROM messages WHERE thread_id = ? ORDER BY id",
                            (thread_id,)).fetchall()
    return [{"id": r[0], "role": r[1], "content": r[2]} for r in rows]


def delete_messages(thread_id: str, ids: List[int]) -> int:
    """
    Supprime des messages d'une conversation (mode RAG ou Direct de ce
    thread) : ils ne sont plus affiches ni renvoyes au LLM comme historique.
    Un id d'un autre thread est ignore. Retourne le nombre supprime.
    """
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _connect() as conn:
        deleted = conn.execute(
            f"DELETE FROM messages WHERE thread_id IN (?, ?) AND id IN ({placeholders})",
            (thread_id, f"direct:{thread_id}", *ids),
        ).rowcount
        conn.commit()
    return deleted


def get_history(thread_id: str, max_turns: int = MAX_TURNS_IN_CONTEXT) -> List[BaseMessage]:
    """
    Recupere l'historique d'un thread, converti en objets langchain
    (HumanMessage/AIMessage), limite aux N derniers tours.

    Ordre par id (ordre d'insertion), pas par created_at : sous Windows,
    deux time.time() consecutifs (question puis reponse) peuvent etre egaux
    et l'ordre devenait alors arbitraire.

    Le scoping par thread_id est la correction principale : deux threads
    differents ne peuvent jamais se melanger, contrairement a l'ancienne
    liste globale.
    """
    limit = max_turns * 2  # un tour = 1 message humain + 1 message IA
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM (
                SELECT id, role, content FROM messages
                WHERE thread_id = ?
                ORDER BY id DESC
                LIMIT ?
            ) ORDER BY id ASC
            """,
            (thread_id, limit),
        ).fetchall()

    messages: List[BaseMessage] = []
    for role, content in rows:
        if role == "human":
            messages.append(HumanMessage(content=content))
        else:
            messages.append(AIMessage(content=content))
    return messages


def clear_thread(thread_id: str):
    """Efface l'historique d'UN thread specifique (pas tous les threads), mode Direct compris."""
    with _connect() as conn:
        conn.execute("DELETE FROM messages WHERE thread_id IN (?, ?)", (thread_id, f"direct:{thread_id}"))
        conn.commit()


def list_threads() -> List[Dict]:
    """
    Liste les threads existants avec un apercu (premiere question, date),
    utile pour un futur historique de conversations dans l'UI (a la
    NotebookLM : liste des conversations passees).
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
"""
src/usage_store.py

Consommation des LLM, pour le tableau de la page Parametres : requetes et
tokens par jour, fournisseur, modele et role, et dernier etat des quotas
quand le fournisseur l'annonce dans ses en-tetes (Groq : x-ratelimit-*,
requetes restantes du jour et tokens restants de la minute).

Meme base que les reglages (settings_store.DB_PATH), rangee par owner_id.
Un echec d'ecriture ne fait jamais echouer l'appel au LLM.
"""

import json
import logging
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from src import workspace
from src import settings_store

logger = logging.getLogger(__name__)

_RATE_HEADERS = ("x-ratelimit-limit-requests", "x-ratelimit-remaining-requests", "x-ratelimit-reset-requests",
                 "x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens")


def _connect() -> sqlite3.Connection:
    conn = settings_store._connect()
    conn.execute("""CREATE TABLE IF NOT EXISTS llm_usage (
        owner_id TEXT NOT NULL, day TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
        role TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0, fallbacks INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (owner_id, day, provider, model, role))""")
    have = {row[1] for row in conn.execute("PRAGMA table_info(llm_usage)")}
    if "latency_ms" not in have:              # databases made before the response time was kept
        conn.execute("ALTER TABLE llm_usage ADD COLUMN latency_ms INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE llm_usage ADD COLUMN timed INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    conn.execute("""CREATE TABLE IF NOT EXISTS shared_key_use (
        owner_id TEXT NOT NULL, day TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (owner_id, day))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS rate_limits (
        owner_id TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, headers TEXT NOT NULL,
        observed_at TEXT NOT NULL, PRIMARY KEY (owner_id, provider, model))""")
    return conn


# The roles that answer a question of the user (the others prepare the search, judge, check passages)
ANSWER_ROLES = ("rag", "tutor", "direct")


def record(provider: str, model: str, role: str, usage: dict, headers=None, fallback: bool = False,
           owner_id: Optional[str] = None, latency_ms: Optional[int] = None) -> None:
    """One call: its tokens, whether it stood in for another provider, and how long it took (when measured)."""
    owner_id = owner_id or workspace.current()
    try:
        limits = {k: headers[k] for k in _RATE_HEADERS if headers is not None and headers.get(k) is not None}
        with closing(_connect()) as conn, conn:
            timed = latency_ms is not None and latency_ms >= 0
            conn.execute("""INSERT INTO llm_usage (owner_id, day, provider, model, role, requests, input_tokens,
                                                   output_tokens, fallbacks, latency_ms, timed)
                            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                            ON CONFLICT (owner_id, day, provider, model, role) DO UPDATE SET
                              requests = requests + 1, input_tokens = input_tokens + excluded.input_tokens,
                              output_tokens = output_tokens + excluded.output_tokens,
                              fallbacks = fallbacks + excluded.fallbacks,
                              latency_ms = latency_ms + excluded.latency_ms, timed = timed + excluded.timed""",
                         (owner_id, date.today().isoformat(), provider, model, role,
                          usage.get("input_tokens") or 0, usage.get("output_tokens") or 0, int(fallback),
                          int(latency_ms) if timed else 0, int(timed)))
            if limits:
                conn.execute("""INSERT INTO rate_limits (owner_id, provider, model, headers, observed_at)
                                VALUES (?, ?, ?, ?, ?)
                                ON CONFLICT (owner_id, provider, model) DO UPDATE SET
                                  headers = excluded.headers, observed_at = excluded.observed_at""",
                             (owner_id, provider, model, json.dumps(limits),
                              datetime.now(timezone.utc).isoformat(timespec="seconds")))
    except Exception:
        logger.exception("LLM usage could not be recorded")


def daily_usage(days: int = 7, owner_id: Optional[str] = None) -> list[dict]:
    """
    Totals per day, provider and model (roles added up), newest first. `answers`:
    the calls that answered a question; `answer_ms` / `answers_timed`: their
    summed duration and how many were measured (older rows were not).
    """
    owner_id = owner_id or workspace.current()
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    answer = "role IN ({})".format(", ".join("?" * len(ANSWER_ROLES)))
    with closing(_connect()) as conn:
        rows = conn.execute(f"""SELECT day, provider, model, SUM(requests), SUM(input_tokens), SUM(output_tokens),
                                       SUM(fallbacks), SUM(CASE WHEN {answer} THEN requests ELSE 0 END),
                                       SUM(CASE WHEN {answer} THEN latency_ms ELSE 0 END),
                                       SUM(CASE WHEN {answer} THEN timed ELSE 0 END)
                                FROM llm_usage WHERE owner_id = ? AND day >= ?
                                GROUP BY day, provider, model ORDER BY day DESC, provider, model""",
                            (*ANSWER_ROLES, *ANSWER_ROLES, *ANSWER_ROLES, owner_id, since)).fetchall()
    return [{"day": d, "provider": p, "model": m, "requests": r, "input_tokens": i, "output_tokens": o,
             "fallbacks": f, "answers": a, "answer_ms": ms, "answers_timed": n}
            for d, p, m, r, i, o, f, a, ms, n in rows]


def _int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def rate_limits(owner_id: Optional[str] = None) -> list[dict]:
    """Dernier etat connu des quotas, par modele (seulement chez les fournisseurs qui l'annoncent)."""
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT provider, model, headers, observed_at FROM rate_limits WHERE owner_id = ? "
                            "ORDER BY provider, model", (owner_id,)).fetchall()
    out = []
    for provider, model, headers, observed_at in rows:
        h = json.loads(headers)
        out.append({
            "provider": provider, "model": model, "observed_at": observed_at,
            "limit_requests": _int(h.get("x-ratelimit-limit-requests")),
            "remaining_requests": _int(h.get("x-ratelimit-remaining-requests")),
            "reset_requests": h.get("x-ratelimit-reset-requests"),
            "limit_tokens": _int(h.get("x-ratelimit-limit-tokens")),
            "remaining_tokens": _int(h.get("x-ratelimit-remaining-tokens")),
            "reset_tokens": h.get("x-ratelimit-reset-tokens"),
        })
    return out


# ─── The server's keys, shared by the accounts ───────────

def count_shared(owner_id: Optional[str] = None) -> None:
    """One call made with a key of the server (.env) for this account."""
    owner_id = owner_id or workspace.current()
    try:
        with closing(_connect()) as conn, conn:
            conn.execute("""INSERT INTO shared_key_use (owner_id, day, requests) VALUES (?, ?, 1)
                            ON CONFLICT (owner_id, day) DO UPDATE SET requests = requests + 1""",
                         (owner_id, date.today().isoformat()))
    except sqlite3.Error:
        logger.warning("Use of the server's keys not counted", exc_info=True)


def shared_today(owner_id: Optional[str] = None) -> int:
    """Calls made today with the server's keys by this account."""
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn:
        row = conn.execute("SELECT requests FROM shared_key_use WHERE owner_id = ? AND day = ?",
                           (owner_id, date.today().isoformat())).fetchone()
    return row[0] if row else 0

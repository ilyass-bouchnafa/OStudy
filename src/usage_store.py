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
    conn.execute("""CREATE TABLE IF NOT EXISTS rate_limits (
        owner_id TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, headers TEXT NOT NULL,
        observed_at TEXT NOT NULL, PRIMARY KEY (owner_id, provider, model))""")
    return conn


def record(provider: str, model: str, role: str, usage: dict, headers=None, fallback: bool = False,
           owner_id: Optional[str] = None) -> None:
    owner_id = owner_id or workspace.current()
    try:
        limits = {k: headers[k] for k in _RATE_HEADERS if headers is not None and headers.get(k) is not None}
        with closing(_connect()) as conn, conn:
            conn.execute("""INSERT INTO llm_usage (owner_id, day, provider, model, role, requests, input_tokens,
                                                   output_tokens, fallbacks)
                            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                            ON CONFLICT (owner_id, day, provider, model, role) DO UPDATE SET
                              requests = requests + 1, input_tokens = input_tokens + excluded.input_tokens,
                              output_tokens = output_tokens + excluded.output_tokens,
                              fallbacks = fallbacks + excluded.fallbacks""",
                         (owner_id, date.today().isoformat(), provider, model, role,
                          usage.get("input_tokens") or 0, usage.get("output_tokens") or 0, int(fallback)))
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
    """Totaux par jour, fournisseur et modele (roles additionnes), du plus recent au plus ancien."""
    owner_id = owner_id or workspace.current()
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    with closing(_connect()) as conn:
        rows = conn.execute("""SELECT day, provider, model, SUM(requests), SUM(input_tokens), SUM(output_tokens),
                                      SUM(fallbacks)
                               FROM llm_usage WHERE owner_id = ? AND day >= ?
                               GROUP BY day, provider, model ORDER BY day DESC, provider, model""",
                            (owner_id, since)).fetchall()
    return [{"day": d, "provider": p, "model": m, "requests": r, "input_tokens": i, "output_tokens": o,
             "fallbacks": f} for d, p, m, r, i, o, f in rows]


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

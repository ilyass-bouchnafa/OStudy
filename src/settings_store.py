"""
src/settings_store.py

Reglages saisis dans l'interface (page Parametres), ranges par owner_id
("local" tant qu'il n'y a qu'un utilisateur) :
  - cles API des fournisseurs de LLM, CHIFFREES (Fernet : AES-128-CBC +
    HMAC-SHA256) avec une cle locale hors depot, creee au premier usage
    (SECRET_KEY_FILE, data/secret.key par defaut). Une cle n'est jamais
    renvoyee en clair par l'API ni ecrite dans les logs ; seule une empreinte
    masquee ("gsk_…a1B2") sert a la reconnaitre ;
  - preferences : modele de chaque role ("fournisseur:modele"), ordre de
    bascule entre fournisseurs.
Ce qui n'est pas enregistre ici prend sa valeur de src/config.py (.env) :
le .env reste le repli.
"""

import json
import logging
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from src import workspace
from src.config import SECRET_KEY_FILE, SETTINGS_DB

logger = logging.getLogger(__name__)

DB_PATH: Path = SETTINGS_DB
KEY_PATH: Path = SECRET_KEY_FILE
LOCAL_OWNER = "local"

_lock = threading.Lock()
_fernet: Optional[Fernet] = None
_fernet_path: Optional[Path] = None


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS api_keys (
        owner_id TEXT NOT NULL, provider TEXT NOT NULL, ciphertext BLOB NOT NULL,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (owner_id, provider))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS preferences (
        owner_id TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (owner_id, name))""")
    return conn


def _cipher() -> Fernet:
    """Cle de chiffrement locale, creee au premier usage (lisible par le seul proprietaire)."""
    global _fernet, _fernet_path
    with _lock:
        if _fernet is None or _fernet_path != KEY_PATH:
            if not KEY_PATH.exists():
                KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(Fernet.generate_key())
                logger.info("New settings encryption key created (%s)", KEY_PATH)
            _fernet, _fernet_path = Fernet(KEY_PATH.read_bytes().strip()), KEY_PATH
        return _fernet


def mask(secret: str) -> str:
    """Empreinte affichable : debut (prefixe du fournisseur) et 4 derniers caracteres."""
    if len(secret) <= 12:
        return "…" + secret[-2:]
    return f"{secret[:4]}…{secret[-4:]}"


# ─── Cles API ────────────────────────────────────────────

def set_api_key(provider: str, api_key: str, owner_id: Optional[str] = None) -> None:
    owner_id = owner_id or workspace.current()
    token = _cipher().encrypt(api_key.encode("utf-8"))
    with closing(_connect()) as conn, conn:
        conn.execute("""INSERT INTO api_keys (owner_id, provider, ciphertext) VALUES (?, ?, ?)
                        ON CONFLICT (owner_id, provider) DO UPDATE
                        SET ciphertext = excluded.ciphertext, updated_at = CURRENT_TIMESTAMP""",
                     (owner_id, provider, token))


def get_api_key(provider: str, owner_id: Optional[str] = None) -> Optional[str]:
    """Cle en clair, pour l'appel au fournisseur uniquement ; None si absente ou illisible."""
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn:
        row = conn.execute("SELECT ciphertext FROM api_keys WHERE owner_id = ? AND provider = ?",
                           (owner_id, provider)).fetchone()
    if row is None:
        return None
    try:
        return _cipher().decrypt(row[0]).decode("utf-8")
    except InvalidToken:
        logger.warning("Stored API key for %s cannot be decrypted (encryption key changed): enter it again",
                       provider)
        return None


def delete_api_key(provider: str, owner_id: Optional[str] = None) -> bool:
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn, conn:
        return conn.execute("DELETE FROM api_keys WHERE owner_id = ? AND provider = ?",
                            (owner_id, provider)).rowcount > 0


# ─── Preferences ─────────────────────────────────────────

def get_preference(name: str, owner_id: Optional[str] = None):
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn:
        row = conn.execute("SELECT value FROM preferences WHERE owner_id = ? AND name = ?",
                           (owner_id, name)).fetchone()
    return json.loads(row[0]) if row else None


def set_preference(name: str, value, owner_id: Optional[str] = None) -> None:
    """value = None supprime la preference (retour a la valeur du .env)."""
    owner_id = owner_id or workspace.current()
    with closing(_connect()) as conn, conn:
        if value is None:
            conn.execute("DELETE FROM preferences WHERE owner_id = ? AND name = ?", (owner_id, name))
        else:
            conn.execute("""INSERT INTO preferences (owner_id, name, value) VALUES (?, ?, ?)
                            ON CONFLICT (owner_id, name) DO UPDATE
                            SET value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
                         (owner_id, name, json.dumps(value)))

"""
src/retrieval/embedder.py

Embeddings denses (sentence-transformers), modele charge une seule fois par
process (singleton thread-safe).

Le modele est configurable (EMBEDDING_MODEL) pour les experiences de la
phase 3. Deux pieges geres ici plutot que laisses a l'appelant :
  - certaines familles exigent des PREFIXES differents pour la requete et
    pour le document (e5 : "query: " / "passage: ") ; sans eux, la qualite
    chute sans aucune erreur ;
  - la dimension des vecteurs depend du modele : elle est lue sur le modele
    (embedding_dimension) au lieu d'une constante a tenir a jour a la main.
"""

import logging
import threading

from sentence_transformers import SentenceTransformer

from src.config import EMBEDDING_MODEL

logger = logging.getLogger(__name__)

# (prefixe requete, prefixe document) par famille de modele
_PREFIXES = {
    "intfloat/multilingual-e5": ("query: ", "passage: "),
    "intfloat/e5": ("query: ", "passage: "),
}

_model = None
_lock = threading.Lock()


def _prefixes(model_name: str) -> tuple[str, str]:
    for family, prefixes in _PREFIXES.items():
        if model_name.startswith(family):
            return prefixes
    return "", ""


QUERY_PREFIX, DOCUMENT_PREFIX = _prefixes(EMBEDDING_MODEL)


def get_embedder() -> SentenceTransformer:
    """Modele charge une seule fois (plusieurs centaines de Mo)."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                logger.info(f"Loading embedder: {EMBEDDING_MODEL}")
                _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


def embedding_dimension() -> int:
    model = get_embedder()
    # Renommee dans les versions recentes de sentence-transformers
    getter = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    return getter()


def max_tokens() -> int:
    """Fenetre du modele : au-dela, le texte est tronque silencieusement."""
    return get_embedder().max_seq_length


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Encode des documents (chunks) par lots de 32 (equilibre vitesse / memoire sur CPU)."""
    return get_embedder().encode([DOCUMENT_PREFIX + t for t in texts],
                                 show_progress_bar=False, batch_size=32).tolist()


def embed_query(query: str) -> list[float]:
    """Encode une requete dans le meme espace que les documents."""
    return get_embedder().encode(QUERY_PREFIX + query).tolist()

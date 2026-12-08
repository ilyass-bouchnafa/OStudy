"""
src/retrieval/reranker.py

Probleme de l'ancien seuil `rerank_score > -5.0` :
------------------------------------------------------
Ce seuil est une constante absolue choisie "a vue de nez", jamais
calibree sur des donnees reelles. Or l'echelle de score d'un CrossEncoder
depend ENTIEREMENT du modele utilise : -5.0 peut etre "tres mauvais" pour
un modele et "moyen" pour un autre. Deux consequences observees :
  - Si TOUS les chunks retrieves sont moyennement pertinents (score autour
    de -6 a -8), le seuil rejette tout -> fallback brutal vers le top_k
    brut, donc le filtre ne sert a rien dans ce cas.
  - Si un seul chunk est tres pertinent (-1) et les autres mediocres
    (-4.9), le seuil absolu garde des chunks limites qui n'auraient pas
    du passer.

Fix : seuil RELATIF au meilleur score de CETTE requete.
-----------------------------------------------------------
On garde les chunks dont le score est au-dessus de :
    best_score - RELATIVE_MARGIN
plutot qu'au-dessus d'une constante absolue. Ca s'adapte automatiquement
a l'echelle du modele ET au niveau de difficulte de chaque question
(si la meilleure correspondance est deja faible, on ne garde que ce qui
est proche d'elle ; si elle est tres bonne, on garde plus de marge).

Plancher absolu (FLOOR_SCORE) : si MEME le meilleur chunk est sous ce
seuil (toute la liste est hors sujet), le seuil relatif n'a plus de sens.
Comportement ACTUEL : on renvoie quand meme les top_k chunks et c'est le
prompt qui demande au LLM de repondre "information non trouvee".
Limite connue : le refus depend alors du LLM. La cible (TODO 3.6) est un
refus decide par le code -- pas d'appel LLM, message localise -- avec un
seuil calibre sur des questions sans reponse (le -8.0 actuel ne l'a
jamais ete).
"""

import logging
import threading
from sentence_transformers import CrossEncoder
from src.config import RERANK_MARGIN, RERANKER_MODEL, TOP_K_RERANKED
from src.retrieval.document_text import retrieval_text

logger = logging.getLogger(__name__)

_reranker = None
_lock = threading.Lock()

# Marge relative : on garde tout chunk dont le score est a moins de
# RELATIVE_MARGIN points du meilleur score de la requete courante
# (src/config.py, RERANK_MARGIN).
RELATIVE_MARGIN = RERANK_MARGIN

# Plancher absolu : si MEME le meilleur chunk est sous ce seuil, la liste
# est consideree hors sujet (voir docstring du module). Valeur choisie a
# vue pour cross-encoder/mmarco-mMiniLMv2-L12-H384-v1, NON calibree :
# a mesurer sur les questions sans reponse du jeu d'evaluation (TODO 3.6),
# et a refaire a chaque changement de modele de reranking.
FLOOR_SCORE = -8.0


def get_reranker() -> CrossEncoder:
    global _reranker
    if _reranker is None:
        with _lock:
            if _reranker is None:
                logger.info(f"reranker: chargement du modele {RERANKER_MODEL}")
                _reranker = CrossEncoder(RERANKER_MODEL)
    return _reranker


def rerank(question: str, chunks: list[dict], top_k: int = TOP_K_RERANKED, relative: bool = True) -> list[dict]:
    """
    Reordonne les chunks par pertinence (question, chunk) avec un
    CrossEncoder, puis filtre par seuil RELATIF au meilleur score de
    cette requete (voir docstring du module pour le raisonnement).
    relative=False : pas de filtre relatif (tout un sujet pour les fiches,
    quiz... ; le seuil absolu est applique par l'appelant).
    """
    if not chunks:
        return []

    reranker = get_reranker()
    pairs = [(question, retrieval_text(chunk)) for chunk in chunks]
    scores = reranker.predict(pairs)

    for chunk, score in zip(chunks, scores, strict=True):
        chunk["rerank_score"] = float(score)

    sorted_chunks = sorted(chunks, key=lambda x: x["rerank_score"], reverse=True)
    best_score = sorted_chunks[0]["rerank_score"]

    if not relative or best_score < FLOOR_SCORE:
        # Toute la liste est hors sujet : pas de filtre relatif, on renvoie
        # les top_k et le prompt fait refuser le LLM (refus par le code :
        # TODO 3.6).
        return sorted_chunks[:top_k]

    # Jamais vide : le meilleur chunk passe toujours son propre seuil
    relative_threshold = best_score - RELATIVE_MARGIN
    good_chunks = [c for c in sorted_chunks if c["rerank_score"] >= relative_threshold]
    return good_chunks[:top_k]
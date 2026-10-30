"""
src/retrieval/document_text.py

Texte d'un chunk tel que le VOIENT les modeles de recherche (embedding
dense, BM25, cross-encoder) -- a distinguer du texte affiche et envoye au
LLM, qui reste le texte brut du chunk.

Avec CONTEXTUAL_HEADER actif, on prefixe l'en-tete contextuel produit par le
chunker ("SE_OUATIK/Chap2_SGF_Pr_Ouatik — 3. Allocation") : un chunk court
ou ambigu ("Il contient 13 adresses...") devient rattachable a son document
et a sa section. Version gratuite de la "Contextual Retrieval"
(qui genere ce contexte par LLM). Activable par variable d'environnement
pour mesurer son effet isolement (TODO 3.1).

Un meme flag doit valoir a l'indexation ET a la requete (reranker) :
changer CONTEXTUAL_HEADER impose une reindexation.
"""

from src.config import CONTEXTUAL_HEADER


def retrieval_text(chunk: dict) -> str:
    header = chunk["metadata"].get("context_header")
    if CONTEXTUAL_HEADER and header:
        return f"{header}\n{chunk['text']}"
    return chunk["text"]

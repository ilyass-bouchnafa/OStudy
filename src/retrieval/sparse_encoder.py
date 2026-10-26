"""
src/retrieval/sparse_encoder.py

BM25 -> sparse vector, compatible avec Qdrant SparseVector.

Pourquoi pas fastembed/BM25 tout fait ?
----------------------------------------
On garde le controle total sur la tokenization : le stemmer de fastembed
est propre a une langue, alors que ce tokenizer reste agnostique a la
langue (FR/EN/AR melanges dans un meme corpus).

Principe (sans etat a synchroniser) :
--------------------------------------
1. Index d'un token = hachage stable du token (crc32). Un meme token donne
   toujours le meme index, quel que soit l'ordre d'indexation, le process
   ou le sync -- il n'y a plus de vocabulaire a construire, persister ou
   reconstruire.
2. Chaque chunk est encode avec la partie TF saturee de BM25 (normalisee
   par la longueur du document). L'IDF n'est PAS stocke dans le vecteur.
3. La collection Qdrant est creee avec Modifier.IDF : Qdrant applique l'IDF
   cote serveur, calcule sur le corpus courant, donc toujours a jour sans
   aucun recalcul de notre cote.
4. La requete est encodee avec un poids 1 par token distinct ; le score
   final est sum(idf(t) * tf_sature(t, d)), soit BM25.

Historique : l'ancienne version attribuait les index via un vocabulaire
reconstruit dans l'ordre du scroll Qdrant apres chaque sync, alors que les
documents avaient ete encodes avec un autre ordre. Les index de la requete
ne correspondaient plus a ceux des documents (5,6 % de concordance mesuree
sur la base reelle). Voir tests/test_sparse_search.py.
"""

import re
import zlib
from collections import Counter

from src.config import BM25_AVGDL

# BM25 standard (Robertson/Sparck Jones), parametres usuels
K1 = 1.5
B = 0.75

# Tokenizer simple mais multilingue : on garde lettres unicode (accents FR,
# arabe, etc.) et chiffres, on ignore la ponctuation. Pas de stemming pour
# rester language-agnostic (le stemming FR casserait l'EN et inversement).
_TOKEN_RE = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    """Tokenize un texte en minuscules, multilingue (FR/EN/AR/...)."""
    return _TOKEN_RE.findall(text.lower())


def token_index(token: str) -> int:
    """
    Index sparse stable d'un token : crc32 (32 bits non signes, comme les
    index Qdrant). Surtout pas hash() : il est sale aleatoirement a chaque
    lancement de Python.
    """
    return zlib.crc32(token.encode("utf-8"))


def encode_document_sparse(text: str, avgdl: float = BM25_AVGDL) -> tuple[list[int], list[float]]:
    """
    Encode un document en sparse vector : partie TF saturee de BM25,
        tf(t,d) * (k1+1) / ( tf(t,d) + k1*(1 - b + b*|d|/avgdl) )
    L'IDF est applique par Qdrant (Modifier.IDF), pas ici.
    """
    tokens = tokenize(text)
    if not tokens:
        return [], []

    doc_len = len(tokens)
    norm = K1 * (1 - B + B * doc_len / avgdl)
    weights: dict[int, float] = {}
    for token, freq in Counter(tokens).items():
        # En cas (rarissime) de collision crc32, les poids s'additionnent
        idx = token_index(token)
        weights[idx] = weights.get(idx, 0.0) + freq * (K1 + 1) / (freq + norm)

    return list(weights), list(weights.values())


def encode_query_sparse(query: str) -> tuple[list[int], list[float]]:
    """
    Encode la requete : poids 1 par token distinct (l'IDF vient de Qdrant).
    Un token absent du corpus ne matche simplement aucun document.
    """
    indices = list(dict.fromkeys(token_index(t) for t in tokenize(query)))
    return indices, [1.0] * len(indices)

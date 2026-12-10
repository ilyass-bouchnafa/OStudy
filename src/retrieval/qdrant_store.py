"""
src/retrieval/qdrant_store.py

Remplace l'ancien store ChromaDB et l'ancienne recherche hybride
(BM25Okapi + somme ponderee alpha), supprimes depuis.

Pourquoi cette migration ?
----------------------------
L'ancienne architecture (Chroma pour le dense + rank_bm25 reconstruit en
Python a chaque requete) a deux limites qui deviennent bloquantes au-dela
de quelques milliers de chunks :

  1. hybrid_search() relisait TOUT le corpus et retokenizait TOUT pour
     reconstruire un BM25Okapi() a CHAQUE appel -> O(corpus) par requete.
  2. La fusion sparse/dense se faisait via un score alpha calcule cote
     Python, sur deux echelles de score non comparables.

Qdrant resout les deux :
  - Les sparse vectors BM25 sont indexes UNE FOIS au moment du sync (pas
    a chaque requete), Qdrant fait le produit scalaire sparse cote
    serveur avec un index inverse -> O(log n) au lieu de O(corpus), et
    applique lui-meme l'IDF (Modifier.IDF), toujours a jour.
  - Fusion sparse+dense par RRF sur les rangs, plus de score alpha a
    regler a la main (fusion faite cote client : voir hybrid_search).

Une seule collection Qdrant par etudiant/corpus (mono-utilisateur local :
voir QDRANT_COLLECTION dans la config, scope par dossier Drive racine).
"""

import logging
from typing import Collection, List, Optional

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    SparseVectorParams,
    SparseVector,
    Modifier,
    PointStruct,
    FieldCondition,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    Filter,
    QueryRequest,
)

from src import workspace
from src.config import (
    EMBEDDING_MODEL,
    QDRANT_URL,
    QDRANT_TIMEOUT,
    QDRANT_COLLECTION,
)
from src.retrieval.sparse_encoder import encode_document_sparse, encode_query_sparse
from src.retrieval.document_text import retrieval_text
from src.retrieval.embedder import embed_query, embed_texts, embedding_dimension
from src.retrieval.rrf import reciprocal_rank_fusion

logger = logging.getLogger(__name__)

DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "bm25"

_client: Optional[QdrantClient] = None
# Collection verifiee (format + index de payload) dans ce process : evite
# deux appels reseau a chaque index_chunks / scroll. _collection_ready : celle
# de l'espace "local" ; _ready_others : celles des autres comptes.
_collection_ready = False
_ready_others: set = set()


def _collection() -> str:
    """The collection of the current workspace (src/workspace.py): one per account."""
    return QDRANT_COLLECTION if workspace.is_local() else f"{QDRANT_COLLECTION}__{workspace.current()}"


def _is_ready(name: str) -> bool:
    return _collection_ready if name == QDRANT_COLLECTION else name in _ready_others


def _set_ready(name: str, ready: bool) -> None:
    global _collection_ready
    if name == QDRANT_COLLECTION:
        _collection_ready = ready
    elif ready:
        _ready_others.add(name)
    else:
        _ready_others.discard(name)


def get_client() -> QdrantClient:
    """Singleton client Qdrant (evite de rouvrir une connexion par appel)."""
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL, timeout=QDRANT_TIMEOUT)
    return _client


def ensure_collection():
    """
    Cree la collection Qdrant si elle n'existe pas, avec deux espaces
    vectoriels nommes : un dense (embeddings semantiques) et un sparse
    (BM25, IDF applique cote serveur). Idempotent : ne fait rien si la
    collection existe deja au bon format.

    Une collection incompatible est refusee explicitement, car la rechercher
    donnerait des resultats faux (ou une erreur obscure) :
      - ancien format BM25 (sparse sans Modifier.IDF) ;
      - vecteurs denses d'une autre dimension que le modele d'embedding
        configure (EMBEDDING_MODEL change sans reindexation).
    """
    name = _collection()
    if _is_ready(name):
        return
    client = get_client()
    if client.collection_exists(name):
        info = client.get_collection(name)
        params = (info.config.params.sparse_vectors or {}).get(SPARSE_VECTOR_NAME)
        if params is None or params.modifier != Modifier.IDF:
            raise RuntimeError(
                f"La collection Qdrant '{name}' utilise l'ancien format BM25 "
                "(sans Modifier.IDF). Reindexer : python -m src.ingestion.reindex"
            )
        stored_dim = info.config.params.vectors[DENSE_VECTOR_NAME].size
        if stored_dim != embedding_dimension():
            raise RuntimeError(
                f"La collection Qdrant '{name}' contient des vecteurs de dimension {stored_dim}, "
                f"mais le modele {EMBEDDING_MODEL} produit {embedding_dimension()} dimensions. "
                "Reindexer (python -m src.ingestion.reindex) ou utiliser une autre collection (QDRANT_COLLECTION)."
            )
        indexed_fields = set(info.payload_schema or {})
    else:
        client.create_collection(
            collection_name=name,
            vectors_config={
                DENSE_VECTOR_NAME: VectorParams(size=embedding_dimension(), distance=Distance.COSINE),
            },
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: SparseVectorParams(modifier=Modifier.IDF),
            },
        )
        logger.info(f"qdrant: collection '{name}' creee")
        indexed_fields = set()

    # Index de payload : les suppressions filtrees par drive_id / chunk_uid
    # (sync, delete_stale_chunks) evitent un scan de toute la collection.
    # Simple optimisation : construit en arriere-plan par Qdrant (wait=False)
    # et jamais bloquant pour l'ingestion (sa creation sur une grosse
    # collection depassait le timeout client et faisait echouer un fichier).
    for field in ("drive_id", "chunk_uid"):
        if field not in indexed_fields:
            try:
                client.create_payload_index(
                    name, field_name=field, field_schema=PayloadSchemaType.KEYWORD, wait=False
                )
            except Exception as e:
                logger.warning(f"qdrant: index de payload '{field}' non cree ({e})")
    _set_ready(name, True)


def drop_collection():
    """Supprime la collection (utilise par la reindexation complete)."""
    name = _collection()
    get_client().delete_collection(name)
    _set_ready(name, False)
    logger.info(f"qdrant: collection '{name}' supprimee")


def count_points() -> int:
    """Nombre exact de chunks indexes (0 si la collection n'existe pas)."""
    client = get_client()
    if not client.collection_exists(_collection()):
        return 0
    return client.count(_collection(), exact=True).count


def scan_file_states() -> dict:
    """
    {drive_id: {name, path, format, modifiedTime, source_id, n_chunks}} reconstruit
    depuis les payloads, SANS le texte des chunks. Sert uniquement a
    reconstruire le registre de fichiers quand il est vide.
    """
    ensure_collection()
    client = get_client()
    fields = ["drive_id", "source", "drive_path", "file_format", "drive_modified_time", "source_id"]
    files, offset = {}, None
    while True:
        records, offset = client.scroll(_collection(), limit=1024, offset=offset, with_payload=fields)
        for record in records:
            p = record.payload
            entry = files.setdefault(p["drive_id"], {
                "id": p["drive_id"], "name": p["source"], "path": p.get("drive_path", p["source"]),
                "format": p.get("file_format", "?"), "modifiedTime": p.get("drive_modified_time", ""),
                "source_id": p.get("source_id"), "n_chunks": 0,
            })
            entry["n_chunks"] += 1
        if offset is None:
            return files


def _stable_point_id(chunk_uid: str) -> str:
    """
    Qdrant exige soit un int, soit un UUID comme point id. On derive un
    UUID deterministe depuis le chunk_uid (meme chunk_uid -> meme UUID,
    donc un re-sync remplace le point au lieu de le dupliquer).
    """
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_uid))


def index_chunks(chunks: List[dict]):
    """
    Indexe une liste de chunks dans Qdrant (dense + sparse) en un seul
    batch upsert. A appeler depuis le pipeline de sync, PAS a la requete.

    Aucune statistique de corpus n'est necessaire : les index sparse sont
    des hachages stables et l'IDF est calcule par Qdrant (voir
    sparse_encoder.py).
    """
    ensure_collection()
    client = get_client()

    texts = [retrieval_text(c) for c in chunks]
    dense_vectors = embed_texts(texts)  # batch, plus rapide qu'un par un

    points = []
    for chunk, dense_vec in zip(chunks, dense_vectors, strict=True):
        sp_indices, sp_values = encode_document_sparse(retrieval_text(chunk))

        points.append(PointStruct(
            id=_stable_point_id(chunk["metadata"]["chunk_uid"]),
            vector={
                DENSE_VECTOR_NAME: dense_vec,
                SPARSE_VECTOR_NAME: SparseVector(indices=sp_indices, values=sp_values),
            },
            payload={
                "text": chunk["text"],
                **chunk["metadata"],
            },
        ))

    if points:
        client.upsert(collection_name=_collection(), points=points)
    logger.info(f"qdrant: {len(points)} chunks indexes")


def hybrid_search(query: str, k: int = 30, use_sparse: bool = True,
                  drive_ids: Optional[Collection[str]] = None) -> List[dict]:
    """
    Recherche hybride : sparse (BM25) + dense, interrogees en un seul aller-
    retour Qdrant (query_batch_points), puis fusionnees par RRF.

    Pourquoi la fusion cote client plutot que FusionQuery(RRF) de Qdrant ?
    Les egalites de score sont frequentes en RRF, et Qdrant les ordonne de
    facon instable : la meme requete renvoyait les positions 4 et 5
    inversees d'un appel a l'autre (mesure du 27/10/2026), ce qui rendait
    l'evaluation non reproductible et les contextes du LLM variables. La
    fusion locale applique la MEME formule que Qdrant (1 / (2 + rang a
    partir de 0), soit k=1 avec des rangs a partir de 1) et departage les
    egalites de facon stable.

    drive_ids : perimetre de la conversation (src/retrieval/scope.py) ; None =
        tous les documents. Le filtre est applique PAR Qdrant, avant le
        classement : les k resultats viennent tous du perimetre.

    Returns
    -------
    list[dict] : chunks au format {"text", "metadata", "score"}
        (meme format que l'ancien pipeline, pour ne rien casser en aval)
    """
    if drive_ids is not None and not drive_ids:
        return []
    ensure_collection()  # une fois par process : refuse une collection incompatible avec le modele
    client = get_client()

    scope = (Filter(must=[FieldCondition(key="drive_id", match=MatchAny(any=sorted(drive_ids)))])
             if drive_ids is not None else None)
    requests = [QueryRequest(query=embed_query(query), using=DENSE_VECTOR_NAME, limit=k * 2, with_payload=True,
                             filter=scope)]
    # use_sparse=False : texte invente (passage HyDE), sans valeur lexicale
    q_indices, q_values = encode_query_sparse(query) if use_sparse else ([], [])
    if q_indices:  # requete sans aucun mot (ponctuation seule) : dense uniquement
        requests.append(QueryRequest(
            query=SparseVector(indices=q_indices, values=q_values),
            using=SPARSE_VECTOR_NAME,
            limit=k * 2,
            with_payload=True,
            filter=scope,
        ))

    responses = client.query_batch_points(collection_name=_collection(), requests=requests)
    ranked_lists = [[_point_to_chunk(p) for p in response.points] for response in responses]
    return reciprocal_rank_fusion(ranked_lists, k=QDRANT_RRF_K, top_n=k)


# Constante RRF de Qdrant (1 / (2 + rang0)) exprimee pour reciprocal_rank_fusion
# qui compte les rangs a partir de 1 : 1 / (1 + rang1).
QDRANT_RRF_K = 1


def _point_to_chunk(point) -> dict:
    payload = dict(point.payload)
    text = payload.pop("text")
    return {"text": text, "metadata": payload, "score": float(point.score)}


def get_all_chunks() -> List[dict]:
    """
    Recupere tous les chunks indexes, texte compris (diagnostic, tests).
    Scan complet : ne jamais l'appeler depuis un chemin frequent -- l'etat
    des fichiers vient du registre (src/ingestion/file_registry.py).
    """
    client = get_client()
    ensure_collection()

    all_chunks = []
    next_offset = None
    while True:
        records, next_offset = client.scroll(
            collection_name=_collection(),
            limit=256,
            offset=next_offset,
            with_payload=True,
        )
        for record in records:
            payload = dict(record.payload)
            text = payload.pop("text")
            all_chunks.append({"text": text, "metadata": payload})
        if next_offset is None:
            break
    return all_chunks


def get_chunks_by_uid(chunk_uids: List[str], drive_ids: Optional[Collection[str]] = None) -> List[dict]:
    """
    Passages found again by their chunk_uid, in the order given: those that
    no longer exist (file removed, re-indexed differently) or are outside
    drive_ids (the conversation's current scope) are left out.
    """
    if not chunk_uids:
        return []
    client = get_client()
    ensure_collection()
    records = client.retrieve(_collection(), ids=[_stable_point_id(uid) for uid in chunk_uids], with_payload=True)
    found = {}
    for record in records:
        payload = dict(record.payload)
        if drive_ids is not None and payload.get("drive_id") not in drive_ids:
            continue
        found[payload.get("chunk_uid")] = {"text": payload.pop("text"), "metadata": payload}
    return [found[uid] for uid in chunk_uids if uid in found]


def get_file_chunks(drive_ids: Collection[str]) -> List[dict]:
    """
    Tous les passages de ces fichiers, texte compris, dans l'ordre de lecture
    (fichier, page, position dans la page) : outils de revision sur un
    document entier, sans requete.
    """
    client = get_client()
    ensure_collection()
    scope = Filter(must=[FieldCondition(key="drive_id", match=MatchAny(any=sorted(drive_ids)))])
    chunks, offset = [], None
    while True:
        records, offset = client.scroll(_collection(), scroll_filter=scope, limit=256, offset=offset,
                                        with_payload=True)
        for record in records:
            payload = dict(record.payload)
            chunks.append({"text": payload.pop("text"), "metadata": payload})
        if offset is None:
            break
    chunks.sort(key=lambda c: (c["metadata"].get("drive_path") or c["metadata"].get("source", ""),
                               c["metadata"].get("page") or 0, c["metadata"].get("chunk_index") or 0))
    return chunks


def delete_chunks_by_drive_id(drive_id: str):
    """
    Supprime tous les chunks d'un fichier, identifie par drive_id (PAS par
    nom de fichier -> corrige la collision quand deux fichiers Drive
    differents partagent le meme nom).
    """
    ensure_collection()
    client = get_client()
    client.delete(
        collection_name=_collection(),
        points_selector=Filter(
            must=[FieldCondition(key="drive_id", match=MatchValue(value=drive_id))]
        ),
    )
    logger.info(f"qdrant: chunks supprimes pour drive_id={drive_id}")


def delete_stale_chunks(drive_id: str, keep_uids: List[str]):
    """
    Apres la reindexation d'un fichier modifie : supprime ses anciens
    chunks qui n'existent plus dans la nouvelle version (ex : le fichier a
    raccourci). Les chunks reindexes ont ete ecrases en place (meme
    chunk_uid -> meme point), ils sont donc conserves.
    """
    if not keep_uids:
        delete_chunks_by_drive_id(drive_id)
        return
    ensure_collection()
    get_client().delete(
        collection_name=_collection(),
        points_selector=Filter(
            must=[FieldCondition(key="drive_id", match=MatchValue(value=drive_id))],
            must_not=[FieldCondition(key="chunk_uid", match=MatchAny(any=list(keep_uids)))],
        ),
    )
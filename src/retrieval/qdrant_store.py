"""
src/retrieval/qdrant_store.py

Vector store: dense embeddings and BM25 sparse vectors in one Qdrant
collection.

Why not a dense store plus a BM25 rebuilt in Python?
----------------------------------------------------
That first architecture had two limits that become blocking beyond a few
thousand chunks:

  1. every search read and tokenized the WHOLE corpus again to rebuild the
     BM25 index -> O(corpus) per query;
  2. sparse and dense scores were merged with an alpha weight, on two scales
     that cannot be compared.

Qdrant solves both:
  - the BM25 sparse vectors are indexed ONCE, at sync time; Qdrant computes
    the sparse product on the server with an inverted index, and applies the
    IDF itself (Modifier.IDF), always up to date;
  - sparse + dense merged by RRF on the ranks, no alpha to tune by hand (done
    on the client side: see hybrid_search).

One collection per library (QDRANT_COLLECTION in the configuration).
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
# Collection checked (format + payload index) in this process: saves two network
# calls at each index_chunks / scroll. _collection_ready: the one of the "local"
# workspace; _ready_others: those of the other accounts.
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
    """Singleton Qdrant client (no new connection per call)."""
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL, timeout=QDRANT_TIMEOUT)
    return _client


def ensure_collection():
    """
    Creates the Qdrant collection if it does not exist, with two named vector
    spaces: one dense (semantic embeddings) and one sparse (BM25, IDF applied
    by the server). Idempotent: does nothing if the collection already exists
    in the right format.

    An incompatible collection is refused explicitly, because searching it
    would give wrong results (or an obscure error):
      - old BM25 format (sparse without Modifier.IDF);
      - dense vectors of another dimension than the configured embedding model
        (EMBEDDING_MODEL changed without a reindexing).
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

    # Payload index: the deletions filtered by drive_id / chunk_uid (sync,
    # delete_stale_chunks) avoid a scan of the whole collection. A mere
    # optimization: built in the background by Qdrant (wait=False) and never
    # blocking for the ingestion (creating it on a large collection exceeded the
    # client's timeout and made a file fail).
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
    """Deletes the collection (used by the full reindexing)."""
    name = _collection()
    get_client().delete_collection(name)
    _set_ready(name, False)
    logger.info(f"qdrant: collection '{name}' supprimee")


def count_points() -> int:
    """Exact number of indexed chunks (0 if the collection does not exist)."""
    client = get_client()
    if not client.collection_exists(_collection()):
        return 0
    return client.count(_collection(), exact=True).count


def scan_file_states() -> dict:
    """
    {drive_id: {name, path, format, modifiedTime, source_id, n_chunks}} rebuilt
    from the payloads, WITHOUT the text of the chunks. Only used to rebuild the
    file registry when it is empty.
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
    Qdrant requires an int or a UUID as point id. A deterministic UUID is
    derived from the chunk_uid (same chunk_uid -> same UUID, so a new sync
    replaces the point instead of duplicating it).
    """
    import uuid
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_uid))


def index_chunks(chunks: List[dict]):
    """
    Indexes a list of chunks in Qdrant (dense + sparse) in a single batch
    upsert. To be called from the sync pipeline, NOT at query time.

    No corpus statistics are needed: the sparse indices are stable hashes and
    the IDF is computed by Qdrant (see sparse_encoder.py).
    """
    ensure_collection()
    client = get_client()

    texts = [retrieval_text(c) for c in chunks]
    dense_vectors = embed_texts(texts)  # in batches, faster than one by one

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
    Hybrid search: sparse (BM25) + dense, queried in a single Qdrant round trip
    (query_batch_points), then merged by RRF.

    Why merge on the client side rather than with Qdrant's FusionQuery(RRF)?
    Ties are frequent in RRF, and Qdrant orders them in an unstable way: the
    same query returned positions 4 and 5 swapped from one call to the next
    (measured on 2026-10-27), which made the evaluation non-reproducible and
    the LLM's contexts vary. The local merge applies the SAME formula as Qdrant
    (1 / (2 + rank from 0), i.e. k=1 with ranks from 1) and breaks the ties in
    a stable way.

    drive_ids: scope of the conversation (src/retrieval/scope.py); None = all
        the documents. The filter is applied BY Qdrant, before the ranking: the
        k results all come from the scope.

    Returns
    -------
    list[dict]: chunks in the format {"text", "metadata", "score"}
    """
    if drive_ids is not None and not drive_ids:
        return []
    ensure_collection()  # once per process: refuses a collection incompatible with the model
    client = get_client()

    scope = (Filter(must=[FieldCondition(key="drive_id", match=MatchAny(any=sorted(drive_ids)))])
             if drive_ids is not None else None)
    requests = [QueryRequest(query=embed_query(query), using=DENSE_VECTOR_NAME, limit=k * 2, with_payload=True,
                             filter=scope)]
    # use_sparse=False: invented text (HyDE passage), with no lexical value
    q_indices, q_values = encode_query_sparse(query) if use_sparse else ([], [])
    if q_indices:  # query without any word (punctuation only): dense only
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


# Qdrant's RRF constant (1 / (2 + rank0)) expressed for reciprocal_rank_fusion,
# which counts the ranks from 1: 1 / (1 + rank1).
QDRANT_RRF_K = 1


def _point_to_chunk(point) -> dict:
    payload = dict(point.payload)
    text = payload.pop("text")
    return {"text": text, "metadata": payload, "score": float(point.score)}


def get_all_chunks() -> List[dict]:
    """
    Reads all the indexed chunks, text included (diagnosis, tests). A full
    scan: never call it from a frequent path, the state of the files comes from
    the registry (src/ingestion/file_registry.py).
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
    All the passages of these files, text included, in reading order (file,
    page, position in the page): study tools on a whole document, without a
    query.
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
    Deletes all the chunks of a file, identified by drive_id (NOT by file name:
    two different Drive files can share the same name).
    """
    ensure_collection()
    client = get_client()
    client.delete(
        collection_name=_collection(),
        points_selector=Filter(
            must=[FieldCondition(key="drive_id", match=MatchValue(value=drive_id))]
        ),
    )
    logger.info(f"qdrant: chunks deleted for drive_id={drive_id}")


def delete_stale_chunks(drive_id: str, keep_uids: List[str]):
    """
    After the reindexing of a modified file: deletes its old chunks that no
    longer exist in the new version (e.g. the file got shorter). The reindexed
    chunks were overwritten in place (same chunk_uid -> same point), so they
    are kept.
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
"""
Non-regression du bug BM25 (TODO 1.1, audit §2.1) : apres plusieurs syncs,
la recherche sparse seule doit retrouver le document qui contient un terme
rare. Sur l'ancien code (vocabulaire reconstruit dans un autre ordre a chaque
sync), les indices de la requete ne correspondaient plus a ceux des documents.
"""

import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import SparseVector, SparseVectorParams, VectorParams

from src.retrieval import qdrant_store
from src.retrieval.sparse_encoder import encode_query_sparse
from tests.conftest import make_chunk

DIM = 384

FILE_1 = [
    make_chunk("f1_c0", "Le filtre median supprime le bruit impulsionnel poivre et sel.", drive_id="F1"),
    make_chunk("f1_c1", "Le filtre moyenneur lisse l'image en moyennant les voisins.", drive_id="F1"),
    make_chunk("f1_c2", "Le filtre gaussien pondere les voisins selon une gaussienne.", drive_id="F1"),
]
FILE_2 = [
    make_chunk("f2_c0", "La transformee de Fourier decompose un signal en frequences.", drive_id="F2"),
    make_chunk("f2_c1", "Un curseur PL/SQL parcourt les lignes retournees par une requete Oracle.", drive_id="F2"),
    make_chunk("f2_c2", "Le super bloc contient la taille des blocs et la table des i-noeuds.", drive_id="F2"),
]


@pytest.fixture
def memory_qdrant(monkeypatch):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(qdrant_store, "_client", client)
    monkeypatch.setattr(qdrant_store, "_collection_ready", False)
    monkeypatch.setattr(qdrant_store, "embedding_dimension", lambda: DIM)
    # Le test porte sur le sparse : vecteurs denses factices (pas de modele a charger)
    monkeypatch.setattr(
        qdrant_store, "embed_texts", lambda texts: [[1.0] + [0.0] * (DIM - 1)] * len(texts)
    )
    return client


def _sparse_top1(client, query):
    indices, values = encode_query_sparse(query)
    res = client.query_points(
        qdrant_store.QDRANT_COLLECTION,
        query=SparseVector(indices=indices, values=values),
        using=qdrant_store.SPARSE_VECTOR_NAME,
        limit=1,
        with_payload=True,
    )
    return res.points[0].payload["chunk_uid"] if res.points else None


def test_sparse_search_finds_rare_term_after_two_syncs(memory_qdrant):
    # Un fichier par sync, comme deux passages successifs de smart_sync()
    for batch in (FILE_1, FILE_2):
        qdrant_store.index_chunks(batch)

    expected = {"impulsionnel": "f1_c0", "fourier": "f2_c0", "curseur": "f2_c1", "gaussienne": "f1_c2"}
    found = {term: _sparse_top1(memory_qdrant, term) for term in expected}
    assert found == expected


def test_idf_favours_the_rare_term(memory_qdrant):
    # "filtre" est dans 3 documents, "fourier" dans 1 : Qdrant (Modifier.IDF)
    # doit faire gagner le document qui contient le terme rare.
    qdrant_store.index_chunks(FILE_1 + FILE_2)
    assert _sparse_top1(memory_qdrant, "filtre fourier") == "f2_c0"


def test_hybrid_search_without_any_word_falls_back_to_dense(memory_qdrant, monkeypatch):
    qdrant_store.index_chunks(FILE_1)
    monkeypatch.setattr(qdrant_store, "embed_query", lambda q: [1.0] + [0.0] * (DIM - 1))
    assert len(qdrant_store.hybrid_search("?!", k=2)) == 2


def test_collection_in_legacy_format_is_refused(memory_qdrant):
    memory_qdrant.create_collection(
        qdrant_store.QDRANT_COLLECTION,
        vectors_config={qdrant_store.DENSE_VECTOR_NAME: VectorParams(size=4, distance="Cosine")},
        sparse_vectors_config={qdrant_store.SPARSE_VECTOR_NAME: SparseVectorParams()},
    )
    with pytest.raises(RuntimeError, match="reindex"):
        qdrant_store.ensure_collection()


def test_delete_stale_chunks_keeps_reindexed_ones_and_other_files(memory_qdrant):
    qdrant_store.index_chunks(FILE_1 + FILE_2)

    qdrant_store.delete_stale_chunks("F1", keep_uids=["f1_c0"])

    remaining = {c["metadata"]["chunk_uid"] for c in qdrant_store.get_all_chunks()}
    assert remaining == {"f1_c0", "f2_c0", "f2_c1", "f2_c2"}


def test_delete_stale_chunks_with_nothing_to_keep_removes_the_file(memory_qdrant):
    qdrant_store.index_chunks(FILE_1 + FILE_2)

    qdrant_store.delete_stale_chunks("F1", keep_uids=[])

    assert {c["metadata"]["drive_id"] for c in qdrant_store.get_all_chunks()} == {"F2"}


def test_count_points_and_scan_file_states(memory_qdrant):
    assert qdrant_store.count_points() == 0  # pas encore de collection
    qdrant_store.index_chunks(FILE_1 + FILE_2)

    assert qdrant_store.count_points() == 6
    states = qdrant_store.scan_file_states()
    assert {drive_id: s["n_chunks"] for drive_id, s in states.items()} == {"F1": 3, "F2": 3}


def test_collection_with_another_embedding_dimension_is_refused(memory_qdrant):
    qdrant_store.index_chunks(FILE_1)               # collection creee en dimension 384
    qdrant_store._collection_ready = False          # nouveau process
    qdrant_store.embedding_dimension = lambda: 768  # EMBEDDING_MODEL change sans reindexation
    with pytest.raises(RuntimeError, match="dimension 384"):
        qdrant_store.ensure_collection()

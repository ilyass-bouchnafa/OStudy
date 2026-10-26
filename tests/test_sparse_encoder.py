from src.retrieval.sparse_encoder import encode_document_sparse, encode_query_sparse, token_index, tokenize


def test_tokenizer_keeps_accents_arabic_and_numbers():
    assert tokenize("Le Filtre médian, 3x3 — مرشح") == ["le", "filtre", "médian", "3", "x", "3", "مرشح"]


def test_token_index_is_stable_and_unsigned_32_bits():
    # Valeur figee : un changement de hachage invaliderait tout l'index Qdrant
    assert token_index("filtre") == 4187250252
    assert 0 <= token_index("مرشح") < 2**32


def test_document_and_query_share_indices():
    doc_indices, _ = encode_document_sparse("Le filtre median")
    query_indices, query_values = encode_query_sparse("filtre filtre")
    assert query_indices == [token_index("filtre")]
    assert query_values == [1.0]
    assert set(query_indices) <= set(doc_indices)


def test_longer_document_gets_lower_term_weight():
    _, short = encode_document_sparse("fourier signal")
    idx, long = encode_document_sparse("fourier " + "mot " * 200)
    assert long[idx.index(token_index("fourier"))] < short[0]


def test_empty_inputs():
    assert encode_document_sparse("...") == ([], [])
    assert encode_query_sparse("?!") == ([], [])

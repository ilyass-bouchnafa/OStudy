from src.retrieval.sparse_encoder import Vocabulary, encode_query_sparse, tokenize


def test_tokenizer_keeps_accents_arabic_and_numbers():
    assert tokenize("Le Filtre médian, 3x3 — مرشح") == ["le", "filtre", "médian", "3", "x", "3", "مرشح"]


def test_query_tokens_unknown_to_the_corpus_are_ignored():
    vocab = Vocabulary({"filtre": 0})
    indices, values = encode_query_sparse("filtre inconnu", vocab, {"filtre": 1}, n_docs=10)
    assert indices == [0]
    assert values[0] > 0

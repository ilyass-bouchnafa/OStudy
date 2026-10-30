from src.retrieval import embedder


def test_e5_models_get_query_and_passage_prefixes():
    assert embedder._prefixes("intfloat/multilingual-e5-base") == ("query: ", "passage: ")


def test_other_models_get_no_prefix():
    assert embedder._prefixes("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2") == ("", "")


def test_prefixes_are_applied_to_queries_and_documents(monkeypatch):
    seen = []

    class FakeModel:
        def encode(self, texts, **kwargs):
            seen.append(texts)

            class Vectors:
                def tolist(self):
                    return []
            return Vectors()

    monkeypatch.setattr(embedder, "_model", FakeModel())
    monkeypatch.setattr(embedder, "QUERY_PREFIX", "query: ")
    monkeypatch.setattr(embedder, "DOCUMENT_PREFIX", "passage: ")
    embedder.embed_query("filtre median")
    embedder.embed_texts(["Le filtre median..."])
    assert seen == ["query: filtre median", ["passage: Le filtre median..."]]

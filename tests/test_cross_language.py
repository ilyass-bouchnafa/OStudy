"""
A question in another language than the documents is also searched and
reranked in the documents' language (src/retrieval/translate.py).
"""

import asyncio
from types import SimpleNamespace

from src.retrieval import query_processor, reranker, translate
from tests.conftest import make_chunk


def _search_log(monkeypatch):
    searched = []
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, sparse=True, drive_ids=None: searched.append(query) or [make_chunk(query[:12])])
    return searched


def test_a_question_in_another_language_is_searched_in_both(monkeypatch, fake_llm):
    searched = _search_log(monkeypatch)
    monkeypatch.setattr(query_processor, "documents_language", lambda: "fr")
    fake_llm.reply({"translations": ["Qu'est-ce qu'une file ?"]})
    result = asyncio.run(query_processor.advanced_retrieve_async("¿Qué es una cola?", use_multi_query=False,
                                                                 use_hyde=False, use_decomposition=False))
    assert searched == ["¿Qué es una cola?", "Qu'est-ce qu'une file ?"]
    assert result.plan.course_query == "Qu'est-ce qu'une file ?"
    assert result.translated == {"¿Qué es una cola?": "Qu'est-ce qu'une file ?"}
    assert len(fake_llm.requests) == 1                                     # the translation only, no planning


def test_each_sub_question_is_translated_and_searched_with_its_translation(monkeypatch, fake_llm):
    searched = _search_log(monkeypatch)
    monkeypatch.setattr(query_processor, "documents_language", lambda: "fr")
    fake_llm.reply({"standalone_question": "ما هي شفرة قيصر، وما هو مبدأ كيركهوف؟", "language": "ar",
                    "sub_questions": ["ما هي شفرة قيصر؟", "ما هو مبدأ كيركهوف؟"]},
                   {"translations": ["Qu'est-ce que le chiffre de César ?", "Qu'est-ce que le principe de Kerckhoffs ?"]})
    result = asyncio.run(query_processor.advanced_retrieve_async("ما هي شفرة قيصر، وما هو مبدأ كيركهوف؟",
                                                                 use_multi_query=False, use_hyde=False))
    assert sorted(searched) == sorted(["ما هي شفرة قيصر؟", "Qu'est-ce que le chiffre de César ?",
                                       "ما هو مبدأ كيركهوف؟", "Qu'est-ce que le principe de Kerckhoffs ?"])
    assert result.translated["ما هو مبدأ كيركهوف؟"] == "Qu'est-ce que le principe de Kerckhoffs ?"


def test_a_question_in_the_documents_language_is_not_translated(monkeypatch, fake_llm):
    searched = _search_log(monkeypatch)
    monkeypatch.setattr(query_processor, "documents_language", lambda: "fr")
    asyncio.run(query_processor.advanced_retrieve_async("Qu'est-ce qu'une file de priorité ?", use_multi_query=False,
                                                        use_hyde=False, use_decomposition=False))
    assert searched == ["Qu'est-ce qu'une file de priorité ?"] and fake_llm.requests == []


def test_a_failed_translation_searches_as_before(monkeypatch, fake_llm):
    searched = _search_log(monkeypatch)
    monkeypatch.setattr(query_processor, "documents_language", lambda: "fr")
    fake_llm.reply("not json at all")
    result = asyncio.run(query_processor.advanced_retrieve_async("What is a queue?", use_multi_query=False,
                                                                 use_hyde=False, use_decomposition=False))
    assert searched == ["What is a queue?"] and result.translated == {}


def test_a_translation_equal_to_the_question_or_of_the_wrong_length_is_dropped(fake_llm):
    fake_llm.reply({"translations": ["What is a queue ?"]}, {"translations": ["a", "b"]})
    assert asyncio.run(translate.translate_for_search(["What is a queue?"], "en")) == {}
    assert asyncio.run(translate.translate_for_search(["What is a queue?"], "fr")) == {}


def test_each_passage_keeps_the_better_of_its_two_scores(monkeypatch):
    class Model:
        def predict(self, pairs):
            return [5.0 if ("file" in q and "file" in t) else -5.0 for q, t in pairs]

    monkeypatch.setattr(reranker, "get_reranker", lambda: Model())
    chunks = [make_chunk("a", "Une file est une structure FIFO."), make_chunk("b", "Autre chose.")]
    alone = reranker.rerank("¿Qué es una cola?", [dict(c) for c in chunks], 2, relative=False)
    both = reranker.rerank("¿Qué es una cola?", [dict(c) for c in chunks], 2, relative=False,
                           also="Qu'est-ce qu'une file ?")
    assert alone[0]["rerank_score"] == -5.0 and both[0]["rerank_score"] == 5.0
    assert both[0]["metadata"]["chunk_uid"] == "a"


def test_the_documents_language_comes_from_a_sample_and_is_kept(monkeypatch):
    calls = []

    class Client:
        def scroll(self, name, limit, with_payload):
            calls.append(name)
            texts = ["Le processus est une instance de programme dans la mémoire."] * 8 + ["The kernel and the shell."] * 2
            return [SimpleNamespace(payload={"text": t}) for t in texts], None

    monkeypatch.undo()                                           # the real function, with a fake client
    monkeypatch.setattr(query_processor.qdrant_store, "get_client", lambda: Client())
    monkeypatch.setattr(query_processor, "_documents_language", {})
    assert query_processor.documents_language() == "fr"
    assert query_processor.documents_language() == "fr" and len(calls) == 1


def test_an_unreachable_index_leaves_the_language_unknown(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(query_processor, "_documents_language", {})

    def down():
        raise ConnectionError("refused")

    monkeypatch.setattr(query_processor.qdrant_store, "get_client", down)
    assert query_processor.documents_language() is None

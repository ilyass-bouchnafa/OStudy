"""
Study tools (src/generation/study.py): passages used, quiz checks, citations,
and the /study route, with a fake LLM, retrieval and index.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.generation import conversation_store, study
from src.ingestion import file_registry
from src.retrieval.query_planner import QueryPlan
from src.retrieval.query_processor import RetrievalResult
from tests.conftest import make_chunk

SEQ = "Une sequence est un objet Oracle qui genere des numeros uniques, utilises comme cles primaires. " * 2
BLOB = "Un BLOB stocke des donnees binaires (images, PDF) jusqu'a 4 Go dans une colonne de la table. " * 2


def _chunks():
    return [make_chunk("u1", SEQ, source="Cours Final.pdf", drive_id="cf1", page=5, file_format="pdf"),
            make_chunk("u2", BLOB, source="Cours Final.pdf", drive_id="cf1", page=22, file_format="pdf")]


QUIZ = {"questions": [
    {"question": "A quoi sert une sequence ?", "choices": ["Generer des numeros uniques", "Stocker une image",
                                                          "Verrouiller une table", "Creer un index"],
     "answer": 0, "explanation": "Elle genere des numeros uniques.", "source": "C1"},
    {"question": "Que stocke un BLOB ?", "choices": ["Du texte court", "Des donnees binaires", "Des dates"],
     "answer": 1, "explanation": "", "source": "C2"},
    {"question": "Question sans source valide", "choices": ["a", "b", "c", "d"], "answer": 0, "source": "C9"},
    {"question": "Choix en double", "choices": ["a", "a", "b", "c"], "answer": 0, "source": "C1"},
    {"question": "Reponse hors des choix", "choices": ["a", "b", "c", "d"], "answer": 4, "source": "C1"},
    {"question": "a quoi sert une sequence ?", "choices": ["x", "y", "z"], "answer": 0, "source": "C1"},
]}


@pytest.fixture
def documents(monkeypatch):
    """A conversation limited to Cours Final, whose passages are read from a fake index."""
    file_registry.record({"id": "cf1", "name": "Cours Final.pdf", "path": "ORACLE/Cours Final.pdf", "format": "pdf",
                          "modifiedTime": "t"}, n_chunks=2)
    conversation_store.set_scope("t1", [{"type": "file", "id": "cf1", "name": "Cours Final.pdf"}])
    monkeypatch.setattr(study.qdrant_store, "get_file_chunks", lambda drive_ids: _chunks())


def test_a_quiz_keeps_only_the_questions_that_pass_the_checks(fake_llm, documents):
    fake_llm.reply(QUIZ)
    response = TestClient(main.app).post("/study", json={"thread_id": "t1", "kind": "quiz", "count": 5})
    assert response.status_code == 200
    body = response.json()
    questions = body["study"]["questions"]
    assert [q["question"] for q in questions] == ["A quoi sert une sequence ?", "Que stocke un BLOB ?"]
    assert questions[0]["answer"] is None and questions[0]["explanation"] == ""     # on the server until answered
    _, first = conversation_store.practice_question("t1", body["message_ids"][1], 0)
    assert first["choices"][first["answer"]] == "Generer des numeros uniques"       # still right once shuffled
    assert first["source"]["page"] == 5 and questions[1]["source"]["page"] == 22
    assert body["title"] == "Quiz · Cours Final.pdf"
    assert body["study"]["passages_used"] == body["study"]["passages_total"] == 2
    assert "[Cours Final.pdf, Page 5]" in body["answer"]                               # answers, with their pages
    # Stored in the conversation, never read back as RAG history
    history = TestClient(main.app).get("/history/t1").json()
    assert [m["mode"] for m in history] == ["study", "study"]
    assert history[1]["study"]["questions"][1]["question"] == "Que stocke un BLOB ?"
    assert conversation_store.get_history("t1", modes=("rag",)) == []
    assert fake_llm.requests[0]["response_format"] == {"type": "json_object"}
    assert fake_llm.requests[0]["max_tokens"] == study.STUDY_MAX_TOKENS     # OpenRouter reserves credit for it


def test_a_sheet_cites_its_pages_and_drops_invented_ids(fake_llm, documents):
    fake_llm.reply("## Oracle\n### Sequences\n- **Sequence** : numeros uniques [C1]\n- Inventé [C7]\n"
                   "### BLOB\n- Donnees binaires jusqu'a 4 Go [C2]")
    body = TestClient(main.app).post("/study", json={"thread_id": "t1", "kind": "sheet"}).json()
    assert "numeros uniques [Cours Final.pdf, Page 5]" in body["answer"] and "C7" not in body["answer"]
    assert [s["page"] for s in body["sources"]] == [5, 22]


def test_without_documents_or_topic_nothing_is_asked_to_the_model(fake_llm):
    response = TestClient(main.app).post("/study", json={"thread_id": "t2", "kind": "summary"})
    assert response.status_code == 422 and "topic" in response.json()["detail"]
    assert fake_llm.requests == []


def test_a_quiz_where_no_question_passes_is_an_error(fake_llm, documents):
    fake_llm.reply({"questions": [QUIZ["questions"][2]]})
    response = TestClient(main.app).post("/study", json={"thread_id": "t1", "kind": "quiz"})
    assert response.status_code == 422
    assert conversation_store.get_messages("t1") == []


def test_a_topic_is_searched_like_a_question_and_refused_when_far(fake_llm, monkeypatch):
    seen = {}

    async def fake_retrieve(question, k, **options):
        seen.update(options, question=question, k=k)
        return RetrievalResult(_chunks(), QueryPlan(question))

    scores = iter([[4.0, 2.0], [-9.0, -9.5]])

    def fake_rerank(question, chunks, top_k, relative=True):
        seen["relative"] = relative
        return [{**c, "rerank_score": s} for c, s in zip(chunks, next(scores), strict=True)]

    monkeypatch.setattr(study, "advanced_retrieve_async", fake_retrieve)
    monkeypatch.setattr(study, "rerank", fake_rerank)
    fake_llm.reply("Une sequence genere des numeros uniques [C1].")
    result = asyncio.run(study.make_study("summary", topic="les sequences"))
    # the whole topic, its lead words left out of the search: every page about it, not only the best one
    assert seen["question"] == "sequences" and seen["drive_ids"] is None and seen["history"] is None
    assert seen["k"] == study.TOPIC_CANDIDATES and seen["relative"] is False
    assert result.title == "Summary · les sequences" and result.sources[0]["page"] == 5
    assert "Focus on: les sequences" in fake_llm.prompts[0]
    with pytest.raises(study.StudyError, match="No passage"):
        asyncio.run(study.make_study("quiz", topic="la photosynthese"))


def test_long_documents_are_read_evenly_from_start_to_end():
    chunks = [make_chunk(f"u{i}", f"page {i} " + "x" * 400, page=i) for i in range(1, 101)]
    picked = study.spread(chunks, budget=4_000)
    pages = [c["metadata"]["page"] for c in picked]
    assert sum(len(c["text"]) for c in picked) <= 4_000
    assert pages == sorted(pages) and pages[0] <= 5 and pages[-1] >= 80


def test_slide_titles_are_left_out_when_there_is_enough_text():
    chunks = [make_chunk("t", "Chapitre 3"), *(make_chunk(f"u{i}", "y" * 300) for i in range(3))]
    assert all(len(c["text"]) >= study.MIN_PASSAGE_CHARS for c in study.spread(chunks))


def test_the_quiz_check_reads_each_verdict_and_counts_checkable_questions(fake_llm):
    from evaluation import study_check
    source = {"excerpt": SEQ, "page": 5}
    questions = [{"question": "q1", "choices": ["a", "b", "c"], "answer": 0, "source": source},
                 {"question": "q2", "choices": ["a", "b", "c"], "answer": 2, "source": source}]
    fake_llm.reply({"verdicts": [{"n": 1, "supported": True, "unique": True, "useful": True},
                                 {"n": 2, "supported": False, "unique": True, "useful": True, "reason": "not said"}]})
    verdicts = study_check.judge(questions)
    assert "Marked answer: C" in fake_llm.prompts[0] and SEQ in fake_llm.prompts[0]
    summary = study_check.summarize([{"asked": 2, "questions": verdicts}])
    assert summary["supported"] == 0.5 and summary["checkable"] == 0.5 and summary["useful"] == 1.0


def test_prompts_sent_in_json_mode_say_json():
    """Groq refuses response_format json_object (400) when no message contains the word."""
    from evaluation import study_check
    assert "json" in study_check.JUDGE_SYSTEM.lower() and "json" in study._QUIZ.lower()
    assert "json" in study_check.CARDS_JUDGE_SYSTEM.lower() and "json" in study._FLASHCARDS.lower()
    assert "json" in study_check.CELLS_JUDGE_SYSTEM.lower() and "json" in study._COMPARE.lower()
    assert "json" in study_check.EXAM_JUDGE_SYSTEM.lower() and "json" in study._EXAM.lower()
    assert "json" in study_check.NODES_JUDGE_SYSTEM.lower() and "json" in study._MINDMAP.lower()
    assert all(len(study.split_notions(pair)) == 2 for pair in study_check.COMPARE_PAIRS)


@pytest.mark.parametrize("choice", ["Toutes les réponses précédentes", "Aucune des propositions ci-dessus",
                                    "All of the above", "None of these answers", "Both A and C", "Les deux"])
def test_a_choice_about_the_other_choices_drops_the_question(choice):
    id_to_chunk = {"C1": _chunks()[0]}
    item = {"question": "Rôle de tar ?", "choices": ["Archiver", "Compresser", "Extraire", choice], "answer": 3,
            "source": "C1"}
    assert study.check_quiz({"questions": [item]}, id_to_chunk, 5) == []


def test_ordinary_choices_with_similar_words_are_kept():
    id_to_chunk = {"C1": _chunks()[0]}
    item = {"question": "Que fait COUNT(*) ?", "choices": ["Compte toutes les lignes", "Somme une colonne",
                                                          "Trie les lignes"], "answer": 0, "source": "C1"}
    assert len(study.check_quiz({"questions": [item]}, id_to_chunk, 5)) == 1


def _course(pages: int, size: int = 400) -> list[dict]:
    return [make_chunk(f"u{i}", f"page {i} " + "x" * size, page=i) for i in range(1, pages + 1)]


def test_a_long_course_is_read_part_by_part_until_every_page_is_read():
    chunks = _course(100)
    parts = study.parts_of(chunks, budget=4_000)
    assert len(parts) == 12 and all(sum(len(c["text"]) for c in p) <= 4_000 for p in parts)
    pages = [c["metadata"]["page"] for p in parts for c in p]
    assert pages == list(range(1, 101))                    # in order, each page once
    first, coverage = study.pick_part(chunks, 2, budget=4_000)
    assert [c["metadata"]["page"] for c in first][:2] == [10, 11]
    assert coverage == {"part": 2, "parts": 12, "pages_read": 9, "pages_total": 100, "spread": False}
    assert study.pick_part(chunks, 99, budget=4_000)[1]["part"] == 12      # past the end: the last part


def test_an_exam_part_is_spread_across_the_course():
    parts = study.parts_of(_course(100), budget=4_000, spread_out=True)
    pages = [[c["metadata"]["page"] for c in p] for p in parts]
    assert pages[0][0] == 1 and pages[0][-1] >= 85 and pages[1][0] == 2     # each part from start to end
    assert sorted(x for p in pages for x in p) == list(range(1, 101))
    assert study.pick_part(_course(3), 1, spread_out=True)[1]["spread"] is False   # one part: nothing to spread


def test_the_lead_words_of_a_topic_are_left_out_of_the_search():
    assert study.topic_query("sur le système d'exploitation") == "système d'exploitation"
    assert study.topic_query("à propos de l'inode") == "inode"
    assert study.topic_query("Legacy systems") == "Legacy systems" and study.topic_query("ondelettes") == "ondelettes"

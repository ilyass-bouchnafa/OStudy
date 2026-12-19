"""
The notions of a document: named by a model at indexing, from the cleaned
headings without one; each passage belongs to the notion its page falls in.
"""

import pytest

from src import learner_store, notions
from tests.conftest import make_chunk


def page(uid, number, text, source="SGF.pdf", drive_id="sgf", **meta):
    return make_chunk(uid, text, source=source, page=number, drive_id=drive_id, **meta)


@pytest.mark.parametrize("text, expected", [
    ("Page 1 sur 4 TP ÉLÉMENTS FINIS Phase 2\nla suite", "TP ÉLÉMENTS FINIS Phase"),
    ("Organisation logique du SGF 2019 - 2020\ntexte", "Organisation logique du SGF"),
    ("Le concept de fichier 12\ntexte", "Le concept de fichier"),
    ("Plan\n1. Intro", None), ("Merci de votre attention", None), ("Sommaire", None), ("CHAPITRE 2", None),
    ("ECOLE NATIONALE DES SCIENCES APPLIQUEES", None),
    ("le texte commence en minuscules", None),                    # not a title: the file's name, dropped
    ("Made with Goodnotes", None), ("Scanned with CamScanner", None), ("IMT Mines Alès", None),
    ("École des Mines d’Alès", None), ("③ascoque-estnumériqueasfoceVy=0Ratx=ofaceOUX=0Roty=0", None),
])
def test_a_heading_without_page_headers_years_or_empty_titles(text, expected):
    assert notions.heading(text, {"source": "SGF.pdf"}) == expected


def test_the_outline_keeps_each_heading_once_at_its_first_page():
    chunks = [page("a", 1, "Introduction\nx"), page("b", 2, "Le concept de fichier\nx"),
              page("c", 3, "Le concept de fichier\nsuite"), page("d", 5, "Les i-nœuds\nx")]
    assert notions.outline(chunks) == [(2, "Le concept de fichier"), (5, "Les i-nœuds")]


def test_without_a_model_at_most_the_headings_that_cover_the_most_passages():
    chunks = [page(f"p{i}", i, f"Section {i} du cours\nx") for i in range(1, 31)]
    chunks += [page(f"q{i}", 2, "suite de la section deux") for i in range(10)]
    found, method = notions.document_notions("Cours.pdf", chunks, use_model=False)
    assert method == "headings" and len(found) == notions.MAX_NOTIONS
    assert "Section 2 du cours" in [n["name"] for n in found]
    assert [n["page"] for n in found] == sorted(n["page"] for n in found)


def test_the_model_names_the_notions_and_each_passage_follows_its_page(fake_llm, monkeypatch):
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    fake_llm.reply({"notions": [{"name": "Concept de fichier", "page": 2}, {"name": "Les i-nœuds", "page": 5},
                                {"name": "Concept de fichier", "page": 7}, {"name": "x", "page": 3},
                                {"name": "Hors du document", "page": 99}]})
    chunks = [page("a", 1, "Introduction\nx"), page("b", 2, "Le concept de fichier\nx"),
              page("c", 4, "suite"), page("d", 5, "Les i-nœuds\nx"), page("e", 6, "suite")]
    found, method = notions.document_notions("SGF.pdf", chunks)
    assert method == "model"
    assert found == [{"name": "Concept de fichier", "page": 2}, {"name": "Les i-nœuds", "page": 5},
                     {"name": "Hors du document", "page": 6}]           # a page past the end is the last page
    request = fake_llm.requests[0]["messages"][-1]["content"]
    assert "p2: Le concept de fichier" in request and "Introduction" not in request
    assert notions.assign(chunks, found) == {"a": "Concept de fichier", "b": "Concept de fichier",
                                             "c": "Concept de fichier", "d": "Les i-nœuds", "e": "Hors du document"}


def test_a_model_that_fails_leaves_the_headings(fake_llm, monkeypatch):
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    fake_llm.reply("not json")
    found, method = notions.document_notions("SGF.pdf", [page("b", 2, "Le concept de fichier\nx")])
    assert method == "headings" and found == [{"name": "Le concept de fichier", "page": 2}]


def test_a_document_without_any_heading_is_one_notion_named_after_it():
    found, method = notions.document_notions("Notes.pdf", [page("a", 1, "du texte sans titre")], use_model=False)
    assert (found, method) == ([{"name": "Notes", "page": 1}], "empty")      # nothing to name: final, no model asked


def test_recorded_notions_keep_the_documents_order_and_move_the_students_answers():
    chunks = [page("a", 1, "Le concept de fichier\nx"), page("b", 3, "Les i-nœuds\nx")]
    learner_store.record_notions(chunks)
    assert learner_store.notions_of("sgf") == ["Le concept de fichier", "Les i-nœuds"]
    for item in (1, 2):
        learner_store.record_event("quiz", thread_id="t", message_id=1, item=item, correct=True, choices=4,
                                   source={"chunk_uid": "b", "drive_id": "sgf", "page": 3})
    assert learner_store.mastery_of("sgf", "Les i-nœuds") is not None
    renamed = [page("a", 1, "Le concept de fichier\nx"), page("b", 3, "Localisation d'un i-nœud\nx")]
    assert learner_store.record_notions(renamed) == {"sgf": "headings"}
    assert learner_store.notions_of("sgf") == ["Le concept de fichier", "Localisation d'un i-nœud"]
    assert learner_store.mastery_of("sgf", "Les i-nœuds") is None
    assert learner_store.mastery_of("sgf", "Localisation d'un i-nœud") is not None
    assert learner_store.documents_with_notions("headings") == {"sgf"}


def test_the_catch_up_names_the_documents_and_stops_when_the_model_cannot(monkeypatch, fake_llm):
    from src.ingestion import extract_notions, file_registry
    from src.retrieval import qdrant_store
    for drive_id in ("d1", "d2"):
        file_registry.record({"id": drive_id, "name": f"{drive_id}.pdf", "path": f"Cours/{drive_id}.pdf", "format": "pdf",
                              "modifiedTime": "t"}, n_chunks=1)
    monkeypatch.setattr(qdrant_store, "get_file_chunks",
                        lambda ids: [page(f"{ids[0]}_c", 1, "Le chiffre de César\nx", source=f"{ids[0]}.pdf", drive_id=ids[0])])
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    waited = []
    monkeypatch.setattr(extract_notions.time, "sleep", waited.append)
    fake_llm.reply({"notions": [{"name": "Chiffre de César", "page": 1}]}, "not json")
    assert extract_notions.extract() == (1, 1)                    # the second one stopped: run again later
    assert waited == [extract_notions.WAIT_SECONDS] * extract_notions.WAITS
    assert learner_store.notions_of("d1") == ["Chiffre de César"]
    fake_llm.reply({"notions": [{"name": "Chiffre de César", "page": 1}]})
    assert extract_notions.extract() == (1, 0)


def test_a_document_with_nothing_to_name_does_not_stop_the_catch_up(monkeypatch, fake_llm):
    """Seen on 2026-12-19: a handwritten correction ("Made with Goodnotes" on its only page) stopped it for good."""
    from src.ingestion import extract_notions, file_registry
    from src.retrieval import qdrant_store
    texts = {"corr": "Made with Goodnotes\nx", "exam": "Exercice 4. Pratique\nx", "cours": "Le chiffre de César\nx"}
    for drive_id in texts:
        file_registry.record({"id": drive_id, "name": f"{drive_id}.pdf", "path": f"Cours/{drive_id}.pdf", "format": "pdf",
                              "modifiedTime": "t"}, n_chunks=1)
    monkeypatch.setattr(qdrant_store, "get_file_chunks",
                        lambda ids: [page(f"{ids[0]}_c", 1, texts[ids[0]], source=f"{ids[0]}.pdf", drive_id=ids[0])])
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    fake_llm.reply({"notions": [{"name": "Chiffre de César", "page": 1}]},
                   {"notions": [{"name": "Exercice 4.Practice", "page": 1}, {"name": "2021-2022", "page": 1},
                                {"name": "IMT Mines Alès", "page": 1}, {"name": "Vy=0 Ratx=0", "page": 1}]})
    assert extract_notions.extract() == (3, 0)
    assert len(fake_llm.requests) == 2                            # the correction has no heading: no call
    assert learner_store.notions_of("corr") == ["corr"] and learner_store.notions_of("cours") == ["Chiffre de César"]
    assert learner_store.documents_with_notions("empty") == {"corr", "exam"}
    assert extract_notions.extract() == (0, 0)


def test_a_reply_in_words_where_json_was_asked_is_an_answer_not_an_outage(fake_llm, monkeypatch):
    """Groq's 400 json_validate_failed: the model said it could not name anything; asking again gives the same."""
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    fake_llm.reply(Exception("Error code: 400 - {'error': {'code': 'json_validate_failed'}}"))
    found, method = notions.document_notions("SGF.pdf", [page("b", 2, "Le concept de fichier\nx")])
    assert method == "empty" and found == [{"name": "SGF", "page": 2}]


def test_the_catch_up_waits_a_minute_when_the_model_is_busy(monkeypatch, fake_llm):
    from src.ingestion import extract_notions, file_registry
    from src.retrieval import qdrant_store
    file_registry.record({"id": "d1", "name": "d1.pdf", "path": "Cours/d1.pdf", "format": "pdf", "modifiedTime": "t"}, n_chunks=1)
    monkeypatch.setattr(qdrant_store, "get_file_chunks",
                        lambda ids: [page("d1_c", 1, "Le chiffre de César\nx", source="d1.pdf", drive_id="d1")])
    monkeypatch.setattr(notions, "WITH_MODEL", True)
    waited = []
    monkeypatch.setattr(extract_notions.time, "sleep", waited.append)
    fake_llm.reply("not json", {"notions": [{"name": "Chiffre de César", "page": 1}]})
    assert extract_notions.extract() == (1, 0) and waited == [extract_notions.WAIT_SECONDS]

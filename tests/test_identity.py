"""
"Who are you?", "who made you?", "are you ChatGPT?": the same answer in every
mode, written by the code; a question of the course is never taken for one.
"""

import asyncio

import pytest

from src.generation import conversation_store as store
from src.generation import llm_chain, llm_direct
from src.generation.identity import AUTHOR, asked_in, identity_answer
from tests.test_tutor_moves import _plan, course, say  # noqa: F401  (course: a fixture)


@pytest.mark.parametrize("message, language", [
    ("Qui es-tu ?", "fr"), ("qui etes vous", "fr"), ("t'es qui ?", "fr"), ("C'est qui toi ?", "fr"),
    ("Qui t'a créé ?", "fr"), ("qui ta construit", "fr"), ("qui etes vous ou qui ta construit", "fr"),
    ("Bonjour, qui es-tu et qui t'a développé ?", "fr"), ("Par qui as-tu été créé ?", "fr"),
    ("Comment tu t'appelles ?", "fr"), ("Quel est ton nom ?", "fr"), ("Qui est ton créateur ?", "fr"),
    ("Es-tu ChatGPT ?", "fr"), ("tu es chat gpt ?", "fr"), ("Tu es une IA ?", "fr"), ("Es-tu basé sur GPT-4 ?", "fr"),
    ("Quel modèle utilises-tu ?", "fr"), ("Qui a créé OStudy ?", "fr"), ("C'est quoi OStudy ?", "fr"),
    ("Who are you?", "en"), ("who made you", "en"), ("Hi! Who are you and who built you?", "en"),
    ("What's your name?", "en"), ("Are you ChatGPT?", "en"), ("Are you really a human?", "en"),
    ("Who is your creator?", "en"), ("Who created this app?", "en"), ("Which model are you?", "en"),
    ("¿Quién eres?", "es"), ("¿Quién te creó?", "es"), ("¿Eres ChatGPT?", "es"), ("¿Cómo te llamas?", "es"),
    ("من أنت؟", "ar"), ("من صنعك؟", "ar"), ("من أنت ومن أنشأك؟", "ar"), ("ما اسمك؟", "ar"), ("هل أنت ChatGPT؟", "ar"),
    ("شكون نتا", "ar"), ("chkoun nta", "ar"),
])
def test_a_question_about_the_assistant_is_recognised_in_its_language(message, language):
    assert asked_in(message) == language


@pytest.mark.parametrize("message", [
    "Qui a créé UNIX ?", "Who created Linux?", "Qui est Alan Turing ?", "C'est quoi un processus ?", "What is a thread?",
    "Qui es-tu dans le poème de Baudelaire ?", "Que veut dire « who are you » en français ?",
    "Qu'est-ce que ChatGPT ?", "Comment fonctionne GPT-4 ?", "Quel modèle relationnel choisir ?", "Quel modèle ?",
    "Que sais-tu de moi ?", "Qui a fait cet exercice ?", "Bonjour", "Et toi ?", "OStudy", "", "؟", "من هو أينشتاين؟",
    "¿Quién creó Linux?", "Tu es sûr ?", "Are you sure?", "What are you talking about in the second point?",
    "Qui es-tu ? Explique-moi aussi les interblocages.",
])
def test_a_question_of_the_course_is_not(message):
    assert asked_in(message) is None


@pytest.mark.parametrize("language", ["fr", "en", "es", "ar"])
def test_the_answer_names_the_author_and_the_model_that_writes(language):
    text = identity_answer(language, "rag")
    assert "OStudy" in text and AUTHOR in text
    assert "gpt-oss-20b (Groq)" in text and "{" not in text


@pytest.mark.parametrize("mode", ["rag", "tutor"])
def test_the_document_modes_answer_without_a_search_or_a_model(mode, fake_llm, monkeypatch):
    async def never(*args, **options):
        raise AssertionError("no search for this question")

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", never)
    result = asyncio.run(llm_chain.ask_async("Qui t'a créé ?", "t", mode=mode))
    assert AUTHOR in result["answer"] and not result["refused"] and not result["unsourced"]
    assert result["policy"] == ("identity" if mode == "tutor" else None)
    assert fake_llm.requests == []
    assert [m["content"] for m in store.get_messages("t")] == ["Qui t'a créé ?", result["answer"]]


def test_direct_mode_answers_the_same_way_and_is_told_who_it_is_for_the_rest(fake_llm):
    result = asyncio.run(llm_direct.ask_direct("Who are you?", "t"))
    assert AUTHOR in result["answer"] and fake_llm.requests == []
    fake_llm.reply("Paris.")
    asyncio.run(llm_direct.ask_direct("What is the capital of France?", "t"))
    system = str(fake_llm.requests[-1])
    assert AUTHOR in system and "I am not ChatGPT" in system


def test_an_exercise_in_progress_goes_on_after_it(course, fake_llm):  # noqa: F811
    say(fake_llm, _plan("exercise"), "<course>Pense aux blocs [C1].</course><ask>Que sais-tu déjà ?</ask>")
    before = asyncio.run(llm_chain.ask_async("Exercice : calcule la taille du fichier.", "t", mode="tutor"))
    context = store.last_tutor_turn("t")["context"]
    asyncio.run(llm_chain.ask_async("Tu es ChatGPT ?", "t", mode="tutor"))
    after = store.last_tutor_turn("t")
    assert before["tutor_state"]["exercise_id"] and after["state"] == before["tutor_state"]
    assert after["context"] == context


def test_the_api_returns_it(fake_llm):
    from fastapi.testclient import TestClient

    import backend.main as main
    for mode in ("rag", "tutor", "direct"):
        response = TestClient(main.app).post("/chat", json={"message": "Qui es-tu ?", "mode": mode})
        assert response.status_code == 200 and AUTHOR in response.json()["answer"]

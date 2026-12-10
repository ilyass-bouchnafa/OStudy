"""
What the answers of the questionnaire change: the profile block (tutor and
Direct only, never the Course mode, only to a provider that does not train
on the data), the first rung of the hint ladder, the language of the answer.
"""
import asyncio
import dataclasses

import pytest

from src import learner_store
from src.generation import llm_chain, llm_direct
from src.llm import client
from src.llm.providers import PROVIDERS, ModelRef
from tests.test_study import QUIZ, documents  # noqa: F401  (documents: a fixture)
from tests.test_tutor_moves import _plan, course, say  # noqa: F401  (course: a fixture)

MARK = "<student_profile>"


def _with_profile(requests):
    return [r for r in requests if any(MARK in m["content"] for m in r["messages"])]


def test_the_block_has_fixed_sentences_only_and_stays_short():
    assert learner_store.profile_block() is None
    learner_store.declare("stuck", "method")                 # a choice the code uses, not the model
    assert learner_store.profile_block() is None
    for question, value in [("age", "15_17"), ("level", "graduate_or_vocational"), ("goal", "catch_up"),
                            ("length", "detailed"), ("language", "mine_with_course_terms")]:
        learner_store.declare(question, value)
    block = learner_store.profile_block()
    assert block.startswith(MARK) and block.endswith("</student_profile>")
    assert "Length: detailed, with examples." in block and "15" not in block      # the age is not sent
    assert len(block) <= 120 * 4                              # 120 tokens at most (~4 characters a token)


def test_only_a_provider_that_does_not_train_on_the_data_receives_it():
    messages = [{"role": "system", "content": "Rules."},
                {"role": "system", "content": "PROFILE", client.NO_TRAINING_ONLY: True},
                {"role": "user", "content": "Q"}]
    sent = client.request_kwargs(ModelRef("groq", "openai/gpt-oss-120b"), messages)["messages"]
    assert sent == [{"role": "system", "content": "Rules.\n\nPROFILE"}, {"role": "user", "content": "Q"}]
    sent = client.request_kwargs(ModelRef("gemini", "gemini-flash-latest"), messages)["messages"]
    assert sent == [{"role": "system", "content": "Rules."}, {"role": "user", "content": "Q"}]
    assert [n for n, p in PROVIDERS.items() if p.no_training] == ["groq", "ollama"]


@pytest.mark.parametrize("trains", [False, True])
def test_the_profile_reaches_the_tutor_and_direct_answers_never_the_course_and_is_gone_once_forgotten(
        course, fake_llm, monkeypatch, trains):  # noqa: F811
    if trains:
        monkeypatch.setitem(PROVIDERS, "groq", dataclasses.replace(PROVIDERS["groq"], no_training=False))
    learner_store.declare("length", "short")
    learner_store.declare("level", "high_school")

    def run_all():
        fake_llm.requests.clear()
        say(fake_llm, _plan("question"), "<course>César décale de d lettres [C1].</course>")
        asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
        tutor_requests = list(fake_llm.requests)
        fake_llm.requests.clear()
        say(fake_llm, {"standalone_question": "César ?", "language": "fr"}, "César décale de d lettres [C1].")
        asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t2", mode="rag"))
        course_requests = list(fake_llm.requests)
        fake_llm.requests.clear()
        say(fake_llm, "Une explication.")
        asyncio.run(llm_direct.ask_direct("C'est quoi César ?", "t3"))
        return tutor_requests, course_requests, list(fake_llm.requests)

    tutor_requests, course_requests, direct_requests = run_all()
    assert all(r["provider"] == "groq" for r in tutor_requests + course_requests + direct_requests)
    if trains:
        assert _with_profile(tutor_requests + course_requests + direct_requests) == []
    else:
        sent = _with_profile(tutor_requests)
        assert len(sent) == 1 and "response_format" not in sent[0]           # the answer, not the planner
        assert "Length: short." in sent[0]["messages"][0]["content"]
        assert len(_with_profile(direct_requests)) == 1
        assert _with_profile(course_requests) == []
    assert all(client.NO_TRAINING_ONLY not in m for r in fake_llm.requests for m in r["messages"])

    learner_store.forget("length")
    learner_store.forget("level")
    everything = [m["content"] for r in sum(run_all(), []) for m in r["messages"]]
    assert not any(MARK in text or "Length: short." in text or "High school" in text for text in everything)


def test_the_first_rung_follows_what_the_student_prefers_when_stuck(course, fake_llm):  # noqa: F811
    assert learner_store.start_rung() == 1
    learner_store.declare("stuck", "method")
    assert learner_store.start_rung() == 3
    learner_store.declare("goal", "catch_up")
    assert learner_store.start_rung() == 4
    learner_store.declare("stuck", "worked_example")
    assert learner_store.start_rung() == 4                   # one more helps, never the solution
    say(fake_llm, _plan("exercise"), "<general>Un exemple voisin.</general><ask>À toi ?</ask>")
    result = asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    assert result["tutor_state"]["rung"] == 4


def test_the_course_language_is_imposed_when_the_student_chose_it(course, fake_llm, monkeypatch):  # noqa: F811
    monkeypatch.setattr(llm_chain, "detect_dominant_language", lambda chunks: "en")
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    assert "Reply in French" in fake_llm.requests[-1]["messages"][0]["content"]
    learner_store.declare("language", "course")
    say(fake_llm, _plan("question"), "<course>Caesar [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    assert "Reply in English" in fake_llm.requests[-1]["messages"][0]["content"]


def test_study_tools_and_the_second_chance_never_carry_it(fake_llm, documents, monkeypatch):  # noqa: F811
    from src.generation import study
    from src.retrieval import second_chance
    learner_store.declare("length", "short")
    fake_llm.reply(QUIZ)
    asyncio.run(study.make_study("quiz", "sequences", None, 2))
    fake_llm.reply({"related": False, "question": None})
    asyncio.run(second_chance.reformulate("c'est quoi ?", [{"text": "Une séquence.", "metadata": {}}]))
    assert len(fake_llm.requests) >= 2 and _with_profile(fake_llm.requests) == []

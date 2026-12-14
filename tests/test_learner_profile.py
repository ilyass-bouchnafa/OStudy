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
from src.retrieval.query_planner import QueryPlan
from src.retrieval.query_processor import RetrievalResult
from tests.conftest import make_chunk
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
    messages.append({"role": "system", "content": "WISHES", client.NO_TRAINING_ONLY: client.LAST})
    sent = client.request_kwargs(ModelRef("groq", "openai/gpt-oss-120b"), messages)["messages"]
    assert sent == [{"role": "system", "content": "Rules.\n\nPROFILE"}, {"role": "user", "content": "Q\n\nWISHES"}]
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
    async def found(*args, **options):
        return RetrievalResult(chunks=[make_chunk("c0", "Une séquence est une liste ordonnée.")],
                               plan=QueryPlan(standalone_question="sequences"))

    monkeypatch.setattr(study, "advanced_retrieve_async", found)
    monkeypatch.setattr(study, "rerank", lambda query, chunks, top_k, **options: [
        {**c, "rerank_score": 5.0} for c in chunks])
    fake_llm.reply(QUIZ)
    asyncio.run(study.make_study("quiz", "sequences", None, 2))
    fake_llm.reply({"related": False, "question": None})
    asyncio.run(second_chance.reformulate("c'est quoi ?", [{"text": "Une séquence.", "metadata": {}}]))
    assert len(fake_llm.requests) >= 2 and _with_profile(fake_llm.requests) == []


# ─── Deduced from the conversations ──────────────────────────

def test_the_planner_hint_keeps_only_a_closed_answer_that_may_be_deduced():
    from src.retrieval.query_planner import _build_prompt, _clean_profile_hint
    assert _clean_profile_hint({"question": "level", "value": "high_school"}) == {"question": "level",
                                                                                  "value": "high_school"}
    for raw in [{"question": "age", "value": "under_15"}, {"question": "stuck", "value": "hint"},
                {"question": "level", "value": "terminale S"}, "level=high_school", None]:
        assert _clean_profile_hint(raw) is None
    assert "profile_hint" in _build_prompt("q", "", False, False, tutor=True)
    assert "profile_hint" not in _build_prompt("q", "", False, False)


def test_nothing_is_counted_or_deduced_while_the_age_keeps_deducing_off():
    for _ in range(3):
        assert learner_store.observe({"question": "length", "value": "short"}) is None
        assert learner_store.observe(move="next_hint") is None
    learner_store.declare("age", "18_plus")
    assert learner_store.observe({"question": "length", "value": "short"}) is None      # counting starts now
    assert learner_store.observe({"question": "length", "value": "short"}) == {"question": "length",
                                                                               "value": "short"}


def test_a_value_is_deduced_once_seen_often_enough_and_never_over_a_declared_or_forgotten_one():
    learner_store.declare("age", "18_plus")
    assert learner_store.observe({"question": "goal", "value": "exam_soon"}, thread_id="t", message_id=3) == {
        "question": "goal", "value": "exam_soon"}
    assert learner_store.observe({"question": "goal", "value": "exam_soon"}) is None       # announced once
    assert [learner_store.observe(move="next_hint") for _ in range(3)] == [None, None, {"question": "stuck",
                                                                                        "value": "hint"}]
    learner_store.declare("level", "undergraduate")
    assert learner_store.observe({"question": "level", "value": "high_school"}) is None
    learner_store.forget("goal")
    assert learner_store.observe({"question": "goal", "value": "exam_soon"}) is None
    assert learner_store.observe(move="simpler") is None
    assert learner_store.profile() == {"age": "18_plus", "stuck": "hint", "level": "undergraduate"}


def test_the_api_announces_a_deduction_with_the_message_it_came_from(course, fake_llm):  # noqa: F811
    from fastapi.testclient import TestClient

    import backend.main as main
    learner_store.declare("age", "18_plus")
    client = TestClient(main.app)
    say(fake_llm, {**_plan("question"), "profile_hint": {"question": "goal", "value": "exam_soon"}},
        "<course>César [C1].</course>")
    body = client.post("/chat", json={"message": "J'ai un exam demain, c'est quoi César ?", "thread_id": "t",
                                      "mode": "tutor"}).json()
    assert body["learned"] == {"question": "goal", "value": "exam_soon"}
    item = next(i for i in learner_store.items() if i["question"] == "goal")
    assert item["evidence"] == {"thread_id": "t", "message_id": body["message_ids"][0]}
    # The Course mode never deduces, nor does an answer outside the API (the evaluation)
    say(fake_llm, {"standalone_question": "César ?", "language": "fr",
                   "profile_hint": {"question": "length", "value": "short"}}, "César [C1].")
    assert client.post("/chat", json={"message": "César ?", "thread_id": "t2"}).json()["learned"] is None
    say(fake_llm, {**_plan("question"), "profile_hint": {"question": "level", "value": "high_school"}},
        "<course>César [C1].</course>")
    assert asyncio.run(llm_chain.ask_async("César ?", "t3", mode="tutor"))["learned"] is None
    assert "level" not in learner_store.profile()


def test_deducing_adds_no_call_to_the_model(course, fake_llm):  # noqa: F811
    import backend.main as main
    from fastapi.testclient import TestClient
    client = TestClient(main.app)

    def calls(hint):
        fake_llm.requests.clear()
        say(fake_llm, {**_plan("question"), "profile_hint": hint}, "<course>César [C1].</course>")
        client.post("/chat", json={"message": "César ?", "thread_id": "t", "mode": "tutor"})
        return len(fake_llm.requests)

    without = calls(None)
    learner_store.declare("age", "18_plus")
    assert calls({"question": "goal", "value": "exam_soon"}) == without == 2    # the planner, then the answer
    assert learner_store.profile()["goal"] == "exam_soon"


def test_what_do_you_know_about_me_is_answered_by_the_code_and_points_to_the_page(course, fake_llm):  # noqa: F811
    say(fake_llm, {**_plan("question"), "intent": "memory"}, "should not be asked")
    before = len(fake_llm.requests)
    result = asyncio.run(llm_chain.ask_async("Que sais-tu de moi ?", "t", mode="tutor"))
    assert len(fake_llm.requests) - before == 1                      # the planner only
    assert result["policy"] == "memory" and result["sources"] == [] and "rien" in result["answer"]
    learner_store.declare("length", "short")
    say(fake_llm, {**_plan("question"), "intent": "memory"}, "should not be asked")
    result = asyncio.run(llm_chain.ask_async("Que sais-tu de moi ?", "t", mode="tutor"))
    assert "Ce que OStudy sait de vous" in result["answer"] and "rien" not in result["answer"]
    from src.generation import conversation_store
    assert conversation_store.get_messages("t")[-1]["policy"] == "memory"


def test_forgetting_a_deduction_may_take_the_question_and_answer_it_came_from():
    from fastapi.testclient import TestClient

    import backend.main as main
    from src.generation import conversation_store as store
    learner_store.declare("age", "18_plus")
    asked = store.append_message("t", "human", "J'ai un exam demain", mode="tutor")
    store.append_message("t", "ai", "Courage !", mode="tutor")
    kept = store.append_message("t", "human", "Et César ?", mode="tutor")
    learner_store.infer("goal", "exam_soon", thread_id="t", message_id=asked)
    learner_store.infer("length", "short", thread_id="t", message_id=kept)
    client = TestClient(main.app)

    client.delete("/learner/answers/length")                         # forget only: the message stays
    assert [m["content"] for m in store.get_messages("t")] == ["J'ai un exam demain", "Courage !", "Et César ?"]
    client.delete("/learner/answers/goal?with_message=true")
    assert [m["content"] for m in store.get_messages("t")] == ["Et César ?"]
    assert {t["question"] for t in learner_store.tombstones()} == {"goal", "length"}

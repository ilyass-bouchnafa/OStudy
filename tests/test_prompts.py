import asyncio
from types import SimpleNamespace

import pytest
from langchain.schema import AIMessage, HumanMessage

from src.generation import groq_llm, llm_chain, prompts
from src.retrieval.query_planner import QueryPlan
from src.retrieval.query_processor import RetrievalResult
from tests.conftest import make_chunk

CHUNKS = [make_chunk("u1", "Le filtre median est un filtre non lineaire.", source="TI.pdf", page=12)]


def test_v2_imposes_the_detected_language():
    assert "Reply in English." in prompts.system_prompt("en")
    assert "Reply in the language of the student's question." in prompts.system_prompt(None)


def test_v2_messages_use_xml_and_clean_the_history():
    history = [HumanMessage(content="Le filtre median ?"),
               AIMessage(content="Un filtre non lineaire [TI.pdf, Page 12].")]
    messages, mapping = prompts.build_messages("Et ses avantages ?", CHUNKS, history, "fr")
    assert messages[-1].content.startswith("<documents>\n<document id=\"C1\"")
    assert messages[-1].content.endswith("<question>Et ses avantages ?</question>")
    assert "[TI.pdf, Page 12]" not in messages[2].content   # le modele imitait ce format interdit
    assert list(mapping) == ["C1"]


def test_long_past_answers_are_truncated_but_questions_are_not():
    long_answer = "Le filtre median preserve les contours. " * 60
    long_question = "Explique en detail " * 80
    history = [HumanMessage(content=long_question), AIMessage(content=long_answer)]
    messages, _ = prompts.build_messages("Et ses limites ?", CHUNKS, history, "fr")
    assert messages[1].content == long_question
    assert len(messages[2].content) <= prompts.HISTORY_ANSWER_CHARS + len(" [...]")
    assert messages[2].content.endswith(" [...]")


def test_short_past_answers_are_sent_unchanged():
    history = [HumanMessage(content="Le filtre median ?"), AIMessage(content="Un filtre non lineaire.")]
    messages, _ = prompts.build_messages("Et ses avantages ?", CHUNKS, history, "fr")
    assert messages[2].content == "Un filtre non lineaire."


def test_no_answer_marker_detection():
    assert prompts.is_no_answer("NO_ANSWER") and prompts.is_no_answer(" no_answer.\n")
    assert not prompts.is_no_answer("Le filtre median... NO_ANSWER pour la seconde partie")


def test_no_answer_becomes_a_localized_refusal(monkeypatch):
    async def retrieve(question, k, **options):
        return RetrievalResult(list(CHUNKS), QueryPlan(question, language="en"))

    def rerank(question, chunks, top_k):
        for chunk in chunks:
            chunk["rerank_score"] = 5.0
        return chunks

    async def no_answer(messages):
        return "NO_ANSWER", None

    for name, value in {"advanced_retrieve_async": retrieve, "rerank": rerank, "call_llm": no_answer,
                        "get_history": lambda *a, **k: [], "append_message": lambda *a, **k: None}.items():
        monkeypatch.setattr(llm_chain, name, value)

    result = asyncio.run(llm_chain.ask_async("What is BGP?", thread_id="t"))

    assert result["answer"] == "I cannot find this information in your documents."
    assert result["sources"] == [] and result["refused_by_gate"] is False


@pytest.mark.parametrize("raw, expected", [
    # formes reelles du volet v2 de l'A/B (multipart_05, _04, _08)
    ("1) Les semaphores... [C1].\n\n2) NO_ANSWER", "1) Les semaphores... [C1].\n\n2) Partie absente."),
    ("**2) La commande find :**\nNO_ANSWER", "**2) La commande find :**\nPartie absente."),
    ("Les documents fournis ne couvrent pas cette partie. NO_ANSWER",
     "Les documents fournis ne couvrent pas cette partie."),
    ("Reponse complete [C1].", "Reponse complete [C1]."),
])
def test_inline_no_answer_is_replaced_by_a_note(raw, expected):
    assert prompts.replace_inline_no_answer(raw, "Partie absente.") == expected


def test_partial_answer_never_shows_the_marker(monkeypatch):
    async def partial(messages):
        return "1) Filtre non lineaire [C1].\n2) NO_ANSWER", None

    monkeypatch.setattr(llm_chain, "call_llm", partial)
    generation = asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr"))
    assert "NO_ANSWER" not in generation.answer + generation.answer_for_eval
    assert generation.answer.endswith("2) Tes documents ne couvrent pas cette partie.")
    assert generation.sources  # reponse partielle, pas un refus


def _generate_with(monkeypatch, content):
    async def fake(messages):
        return content, None

    monkeypatch.setattr(llm_chain, "call_llm", fake)
    return asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr"))


def test_answer_without_any_valid_citation_is_flagged_unsourced(monkeypatch):
    assert _generate_with(monkeypatch, "Le filtre median est non lineaire.").unsourced
    assert _generate_with(monkeypatch, "Le filtre median est non lineaire [C7].").unsourced  # id invente
    assert not _generate_with(monkeypatch, "Le filtre median est non lineaire [C1].").unsourced
    assert not _generate_with(monkeypatch, "NO_ANSWER").unsourced  # un refus n'est pas une reponse non sourcee


def test_call_llm_sends_roles_and_parameters_and_reports_reasoning_tokens(monkeypatch):
    sent = {}

    class Completions:
        async def create(self, **kwargs):
            sent.update(kwargs)
            usage = SimpleNamespace(prompt_tokens=900, completion_tokens=300, total_tokens=1200,
                                    completion_tokens_details=SimpleNamespace(reasoning_tokens=120))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content="Ok [C1]."))])

    monkeypatch.setattr(groq_llm, "_client", SimpleNamespace(chat=SimpleNamespace(completions=Completions())))
    monkeypatch.setattr(groq_llm, "LLM_REASONING_EFFORT", "low")
    history = [HumanMessage(content="Le filtre median ?"), AIMessage(content="Un filtre.")]
    messages, _ = prompts.build_messages("Et ses avantages ?", CHUNKS, history, "fr")
    content, usage = asyncio.run(groq_llm.call_llm(messages))
    assert content == "Ok [C1]."
    assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "user"]
    assert sent["reasoning_effort"] == "low"
    assert usage == {"input_tokens": 900, "output_tokens": 300, "total_tokens": 1200, "reasoning_tokens": 120}


def test_a_no_answer_reply_is_flagged_as_refused(monkeypatch):
    async def no_answer(messages):
        return "NO_ANSWER", None

    monkeypatch.setattr(llm_chain, "call_llm", no_answer)
    generation = asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr"))
    assert generation.refused and not generation.sources
    assert not _generate_with(monkeypatch, "Le filtre median est non lineaire [C1].").refused

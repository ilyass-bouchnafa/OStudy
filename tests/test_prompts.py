import asyncio

import pytest
from langchain.schema import AIMessage, HumanMessage

from src.generation import llm_chain, prompts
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

    class NoAnswerLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def ainvoke(self, messages):
            class Response:
                content = "NO_ANSWER"
            return Response()

    for name, value in {"advanced_retrieve_async": retrieve, "rerank": rerank, "ChatGroq": NoAnswerLLM,
                        "get_history": lambda thread_id: [], "append_message": lambda *a: None}.items():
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
    class PartialLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def ainvoke(self, messages):
            class Response:
                content = "1) Filtre non lineaire [C1].\n2) NO_ANSWER"
            return Response()

    monkeypatch.setattr(llm_chain, "ChatGroq", PartialLLM)
    generation = asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr"))
    assert "NO_ANSWER" not in generation.answer + generation.answer_for_eval
    assert generation.answer.endswith("2) Tes documents ne couvrent pas cette partie.")
    assert generation.sources  # reponse partielle, pas un refus

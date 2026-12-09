"""Answers read as they are written: provider stream, clean previews, and the /chat/stream route."""

import asyncio
import json

import httpx
import openai
from fastapi.testclient import TestClient

import backend.main as main
from src import config
from src.generation import llm_chain
from src.generation.conversation_store import get_history
from src.llm import client as llm
from tests.conftest import make_chunk

CHUNKS = [make_chunk("u1", "Le filtre median est un filtre non lineaire.", source="TI.pdf", page=12)]
ID_TO_CHUNK = {"C1": CHUNKS[0]}
TRUSTED = [CHUNKS[0]["text"]]
TPD = "Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 7m12.5s."


def _preview(raw):
    shown = llm_chain.preview(raw, ID_TO_CHUNK, TRUSTED, "fr")
    return shown and shown[0]


def _lines(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_the_stream_gives_the_whole_text_so_far_and_counts_the_call(fake_llm):
    fake_llm.reply("Un filtre non lineaire.")
    seen = []
    completion = asyncio.run(llm.chat_stream("rag", [{"role": "user", "content": "Q ?"}], seen.append))
    assert seen == ["Un ", "Un filtre ", "Un filtre non ", "Un filtre non lineaire."]
    assert completion.content == "Un filtre non lineaire."
    assert completion.usage["output_tokens"] == 5 and completion.usage["model"] == "groq:openai/gpt-oss-20b"
    assert fake_llm.requests[0]["stream"] is True


def test_the_daily_quota_switches_provider_before_the_first_piece(fake_llm, monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test")
    error = openai.RateLimitError(TPD, response=httpx.Response(
        429, request=httpx.Request("POST", "https://api.example/v1/chat/completions")), body=None)
    fake_llm.reply_for("groq", error).reply("Ok.")
    completion = asyncio.run(llm.chat_stream("rag", [{"role": "user", "content": "Q ?"}], lambda text: None))
    assert completion.content == "Ok." and completion.usage["fallback_from"] == "groq:openai/gpt-oss-20b"


def test_a_preview_shows_resolved_citations_and_whole_words_only():
    assert _preview("Le filtre median [C1] est non lin").rstrip() == "Le filtre median [TI.pdf, Page 12] est non"
    assert _preview("Le filtre [C1, ").rstrip() == "Le filtre"            # citation still open
    assert "[C7]" not in (_preview("Un filtre [C7] lineaire ") or "")   # invented id dropped as in the end


def test_a_preview_never_shows_the_no_answer_marker():
    for raw in ("", "NO", "NO_ANS", "NO_ANSWER", "**NO_ANSWER**"):
        assert _preview(raw) is None
    assert "NO_ANSWER" not in _preview("1) Un filtre [C1].\n2) NO_ANSWER\n")


def test_a_preview_drops_links_the_documents_do_not_give():
    assert "evil.example" not in _preview("Voir https://evil.example/x pour plus ")


def test_streamed_previews_end_on_the_final_answer(monkeypatch, fake_llm):
    monkeypatch.setattr(llm_chain, "PREVIEW_EVERY_S", 0)
    fake_llm.reply("Le filtre median est non lineaire [C1]. Il garde les contours.")
    shown, cited = [], []
    generation = asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr",
                                                       on_text=lambda text, sources: (shown.append(text),
                                                                                      cited.append(sources))))
    assert shown and generation.answer.startswith(shown[-1].rstrip())
    assert len(shown) == len(set(shown))      # an unchanged preview is not sent again
    assert cited[0] == [] and cited[-1] == generation.sources


def test_chat_stream_route_sends_stages_text_then_the_saved_answer(fake_llm):
    fake_llm.reply("Un thread est un fil d'execution.")
    response = TestClient(main.app).post("/chat/stream", json={"message": "Un thread ?", "mode": "direct",
                                                                "thread_id": "stream-1"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/x-ndjson")
    events = _lines(response)
    assert events[0] == {"type": "stage", "stage": "writing"}
    texts = [e["text"] for e in events if e["type"] == "text"]
    assert texts[0] == "Un " and texts[-1] == "Un thread est un fil d'execution."
    done = events[-1]
    assert done["type"] == "done" and done["answer"] == texts[-1] and len(done["message_ids"]) == 2
    assert [m.content for m in get_history("stream-1")][-1] == "Un thread est un fil d'execution."


def test_chat_stream_route_reports_an_error_without_its_details(fake_llm):
    fake_llm.reply(RuntimeError("secret internal path C:/x"))
    events = _lines(TestClient(main.app).post("/chat/stream", json={"message": "Q", "mode": "direct"}))
    assert events[-1]["type"] == "error" and events[-1]["status"] == 500
    assert "secret" not in events[-1]["message"]


def test_a_document_answer_streams_its_stages_sources_and_model(monkeypatch, fake_llm):
    monkeypatch.setattr(llm_chain, "PREVIEW_EVERY_S", 0)
    from src.retrieval.query_planner import QueryPlan
    from src.retrieval.query_processor import RetrievalResult

    async def retrieve(question, k, drive_ids=None, **options):
        return RetrievalResult(chunks=[dict(CHUNKS[0])], plan=QueryPlan(standalone_question=question, language="fr"))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
    monkeypatch.setattr(llm_chain, "rerank", lambda q, chunks, top_k: [{**c, "rerank_score": 5.0} for c in chunks])
    fake_llm.reply("Le filtre median est non lineaire [C1]. Il garde les contours.")
    events = _lines(TestClient(main.app).post("/chat/stream", json={"message": "Le filtre median ?", "mode": "rag",
                                                                     "thread_id": "stream-rag"}))
    assert [e["stage"] for e in events if e["type"] == "stage"] == ["searching", "ranking", "writing"]
    texts = [e for e in events if e["type"] == "text"]
    assert texts[-1]["sources"] and texts[-1]["sources"][0]["page"] == 12
    done = events[-1]
    assert done["type"] == "done" and done["model"] == "groq:openai/gpt-oss-20b" and done["notice"] is None


def test_previews_are_spaced_out_for_a_fast_provider(monkeypatch, fake_llm):
    monkeypatch.setattr(llm_chain, "PREVIEW_EVERY_S", 60)
    fake_llm.reply("Le filtre median est non lineaire [C1]. Il garde les contours.")
    shown = []
    asyncio.run(llm_chain.generate_answer("Q ?", list(CHUNKS), [], "fr", on_text=lambda text, sources: shown.append(text)))
    assert len(shown) == 1        # the final answer follows in the "done" event


# ─── Output caps ─────────────────────────────────────────

def test_an_answer_has_an_output_cap_and_says_when_it_was_cut(fake_llm):
    fake_llm.reply("Un thread est un fil d'execution, il partage")
    fake_llm.finish_reason = "length"
    events = _lines(TestClient(main.app).post("/chat/stream", json={"message": "Un thread ?", "mode": "direct"}))
    assert fake_llm.requests[0]["max_tokens"] == config.ANSWER_MAX_TOKENS
    assert events[-1]["type"] == "done" and events[-1]["truncated"] is True


def test_a_complete_answer_is_not_marked_cut(fake_llm):
    fake_llm.reply("Un fil d'execution.")
    completion = asyncio.run(llm.chat("rag", [{"role": "user", "content": "Q ?"}]))
    assert completion.usage["truncated"] is False
    fake_llm.finish_reason = "length"
    assert asyncio.run(llm.chat("rag", [{"role": "user", "content": "Q ?"}])).usage["truncated"] is True


def test_the_search_planning_has_its_own_cap(fake_llm):
    from src.retrieval.query_planner import plan_query
    fake_llm.reply({"standalone_question": "Q ?", "queries": [], "language": "fr"})
    asyncio.run(plan_query("Q ?", use_multi_query=True))
    assert fake_llm.requests[0]["max_tokens"] == config.PLANNER_MAX_TOKENS

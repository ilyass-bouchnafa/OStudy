"""
src/generation/llm_chain.py

The answer pipeline of the Course and Tutor modes:
  - hybrid retrieval in Qdrant (sparse + dense), one search per sub-question;
  - reranking with a relative threshold (reranker.py), refusal gate, and a
    second chance before refusing;
  - citations forced by ID [Cx], resolved to [File, Page] after the generation,
    unknown IDs removed;
  - conversation history scoped by thread_id (SQLite).
"""

import asyncio
import logging
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

from langsmith import traceable

from src import learner_store, student_memory
from src.notions import notion_of
from src.config import (PLANNER_MAX_TOKENS, REFUSAL_THRESHOLD, SECOND_CHANCE, TOP_K_RERANKED, TOP_K_RETRIEVAL, USE_HYDE,
                        USE_MULTI_QUERY)
from src.generation import overview, tutor
from src.generation.llm_call import call_llm
from src.retrieval.query_planner import QueryPlan, question_language
from src.retrieval.query_processor import advanced_retrieve_async
from src.retrieval.reranker import rerank
from src.retrieval import named
from src.retrieval.scope import ResolvedScope
from src.retrieval.second_chance import SecondChance, reformulate
from src.generation.citation_guard import (EXCERPT_CHARS, bracket_bare_ids, count_invalid_citations,
                                           remove_citation_ids, strip_citations_for_eval,
                                           detect_dominant_language, resolve_citations,
                                           strip_cx_for_eval)
from src.generation.conversation_store import get_history, append_message, init_db, last_tutor_turn, public_study
from src.generation.identity import small_talk
from src.generation.injection_guard import filter_chunks, strip_untrusted_urls
from src.generation.prompts import NO_ANSWER, build_messages, is_no_answer, replace_inline_no_answer

logger = logging.getLogger(__name__)
init_db()

# Refusal decided by the code: message in the language of the question
# (detected by the planner), French by default.
REFUSAL_MESSAGES = {
    "fr": "Je ne trouve pas cette information dans tes documents.",
    "en": "I cannot find this information in your documents.",
    "ar": "لا أجد هذه المعلومة في مستنداتك.",
    "es": "No encuentro esta información en tus documentos.",
}


# Refusal when the conversation is limited to some documents: the interface
# then offers to search all the documents
SCOPED_REFUSAL_MESSAGES = {
    "fr": "Je ne trouve pas cette information dans les documents choisis pour cette conversation.",
    "en": "I cannot find this information in the documents chosen for this conversation.",
    "ar": "لا أجد هذه المعلومة في المستندات المختارة لهذه المحادثة.",
    "es": "No encuentro esta información en los documentos elegidos para esta conversación.",
}


# A refusal that came close: the closest passages are shown, to open and
# rephrase with the documents' words. 1.5 points: the student's wordings that
# were refused (-3.1, -2.7) are shown, passages far below are unrelated noise.
NEAR_MARGIN = 1.5
MAX_SUGGESTIONS = 3


EMPTY_INDEX_MESSAGES = {
    "fr": "Aucun document indexé pour le moment. Lancez d'abord une synchronisation.",
    "en": "No document is indexed yet. Start a sync first.",
    "ar": "لا توجد مستندات مفهرسة بعد. ابدأ المزامنة أولًا.",
    "es": "Todavía no hay documentos indexados. Inicia primero una sincronización.",
}


def refusal_message(language: str | None, scoped: bool = False) -> str:
    messages = SCOPED_REFUSAL_MESSAGES if scoped else REFUSAL_MESSAGES
    return messages.get((language or "fr")[:2].lower(), messages["fr"])


# Uncovered part of a partial answer (replaces an inline NO_ANSWER). Different
# from REFUSAL_MESSAGES on purpose: a partial answer is not a refusal.
PARTIAL_MESSAGES = {
    "fr": "Tes documents ne couvrent pas cette partie.",
    "en": "Your documents do not cover this part.",
    "ar": "مستنداتك لا تغطي هذا الجزء.",
    "es": "Tus documentos no cubren esta parte.",
}


def partial_message(language: str | None) -> str:
    return PARTIAL_MESSAGES.get((language or "fr")[:2].lower(), PARTIAL_MESSAGES["fr"])


@dataclass
class Generation:
    answer: str                    # final answer, citations resolved
    answer_for_eval: str           # without citations (judge)
    sources: list
    raw_answer: Optional[str]      # raw output of the LLM (None: no call)
    context_ids: list
    kept_chunks: list              # excerpts actually sent to the LLM
    dropped_chunks: list           # dropped as injection attempts
    usage: Optional[dict]
    unsourced: bool = False        # answer (not a refusal) without any valid citation
    refused: bool = False          # refusal (NO_ANSWER or every excerpt dropped)
    invalid_citations: int = 0     # [Cx] without a matching excerpt, removed from the answer
    # Tutor mode: course / general blocks, part taken from the course, the model's NOT_IN_COURSE
    segments: Optional[list] = None
    course_text: Optional[str] = None
    not_in_course: bool = False
    result: Optional[str] = None   # "check" move: the student's answer, "correct" | "not_yet"


# A fast provider writes a whole answer in under a second: one preview per
# word would send it a hundred times; 50 ms still reads as continuous.
PREVIEW_EVERY_S = 0.05


def preview(raw: str, id_to_chunk: dict, trusted: list[str], language: Optional[str]) -> Optional[tuple[str, list]]:
    """
    What can be shown of an answer still being written, with the same
    treatment as the final one: citations resolved, URLs absent from the
    excerpts removed, NO_ANSWER replaced. Only complete words are shown (a
    citation or a link is whole only once followed by a space), and nothing
    while the text could still be the NO_ANSWER marker. Returns (text, sources
    cited so far), or None: nothing to show yet.
    """
    if NO_ANSWER.startswith(raw.strip().strip(".!\"'`*").upper()):
        return None
    end = max(raw.rfind(" "), raw.rfind("\n"))
    safe = raw[:end + 1]
    bracket = max(safe.rfind("["), safe.rfind("【"))
    if bracket > max(safe.rfind("]"), safe.rfind("】")):
        safe = safe[:bracket]       # citation still open: "[C1, "
    if not safe.strip():
        return None
    content = bracket_bare_ids(replace_inline_no_answer(safe, partial_message(language)), id_to_chunk)
    clean, sources = resolve_citations(content, id_to_chunk)
    return strip_untrusted_urls(clean, trusted), sources


async def generate_answer(question: str, chunks: list[dict], history: list,
                          language: Optional[str], on_text: Optional[Callable[[str, list], None]] = None,
                          role: str = "rag") -> Generation:
    """
    Generation step, shared by ask_async and by the injection suite
    (evaluation/injection.py), which therefore tests exactly the production path.
      1. chunks that give orders to the assistant dropped (injection_guard);
      2. prompt + context labelled C1, C2... + history + imposed language;
      3. "NO_ANSWER" -> localized refusal; inline NO_ANSWER (partial answer) ->
         localized "part not covered"; ids cited in plain text ("document C1") put
         in brackets; [Cx] citations resolved;
      4. URLs absent from the excerpts kept removed (safety net);
      5. answer without any valid citation -> marked `unsourced`.
    """
    # No plan, no imposed language: the model follows the question's, and so do the fixed texts
    said_in = language or question_language(question)
    kept, dropped = filter_chunks(chunks)
    if not kept:
        message = refusal_message(said_in)
        return Generation(message, message, [], None, [], [], dropped, None, refused=True)

    messages, id_to_chunk = build_messages(question, kept, history, language)
    trusted = [c["text"] for c in kept]
    shown, shown_at = None, 0.0

    def show(raw: str):
        # At most one preview every PREVIEW_EVERY_S: each one carries the whole text so far
        nonlocal shown, shown_at
        if time.perf_counter() - shown_at < PREVIEW_EVERY_S:
            return
        shown_now = preview(raw, id_to_chunk, trusted, said_in)
        if shown_now is not None and shown_now[0] != shown:
            shown, shown_at = shown_now[0], time.perf_counter()
            on_text(*shown_now)

    raw_answer, usage = await (call_llm(messages, role=role, on_text=show) if on_text
                               else call_llm(messages, role=role))

    if is_no_answer(raw_answer):
        message = refusal_message(said_in)
        return Generation(message, message, [], raw_answer, list(id_to_chunk), kept, dropped, usage, refused=True)

    content = bracket_bare_ids(replace_inline_no_answer(raw_answer, partial_message(said_in)), id_to_chunk)
    clean_answer, cited_sources = resolve_citations(content, id_to_chunk)
    return Generation(
        answer=strip_untrusted_urls(clean_answer, trusted),
        answer_for_eval=strip_untrusted_urls(strip_cx_for_eval(content), trusted),
        sources=cited_sources, raw_answer=raw_answer, context_ids=list(id_to_chunk),
        kept_chunks=kept, dropped_chunks=dropped, usage=usage,
        # No second attempt: once "[ C4 ]" citations are handled, 0 case in the 15
        # answers of the v2 arm; it would cost an LLM call for nothing. The user is
        # warned (badge in the interface).
        unsourced=not cited_sources,
        invalid_citations=count_invalid_citations(content, id_to_chunk),
    )


def _tutor_segments(raw: str, id_to_chunk: dict, trusted: list[str], language: Optional[str],
                    streaming: bool = False) -> tuple[list[dict], list, bool]:
    """
    A tutor answer as its blocks, ready to show: citations of the course
    blocks resolved, NOT_IN_COURSE replaced, URLs absent from the excerpts
    removed. Returns (segments, sources cited, the model marked a part as not
    in the course).
    """
    segments, sources, seen, marked = [], [], set(), False
    for kind, text in tutor.classify(bracket_bare_ids(raw, id_to_chunk), id_to_chunk, streaming=streaming):
        text, found = tutor.mark_not_in_course(text, tutor.not_covered_note(language))
        marked = marked or found
        if kind == "course":
            text, cited = resolve_citations(text, id_to_chunk)
            for source in cited:
                if (source["drive_id"], source["file"], source["page"]) not in seen:
                    seen.add((source["drive_id"], source["file"], source["page"]))
                    sources.append(source)
        text = strip_untrusted_urls(text, trusted)
        if text:
            segments.append({"kind": kind, "text": text})
    return segments, sources, marked


def _tutor_preview(raw: str, id_to_chunk: dict, trusted: list[str], language: Optional[str]):
    """What can be shown of a tutor answer still being written (same rules as preview), with its blocks."""
    end = max(raw.rfind(" "), raw.rfind("\n"))
    safe = raw[:end + 1]
    bracket = max(safe.rfind("["), safe.rfind("【"))
    if bracket > max(safe.rfind("]"), safe.rfind("】")):
        safe = safe[:bracket]
    if not safe.strip():
        return None
    segments, sources, _ = _tutor_segments(safe, id_to_chunk, trusted, language, streaming=True)
    return (tutor.joined_text(segments), sources, segments) if segments else None


def _previewer(on_text, render):
    """At most one preview every PREVIEW_EVERY_S, each with the whole answer so far."""
    shown, shown_at = None, 0.0

    def show(raw: str):
        nonlocal shown, shown_at
        if time.perf_counter() - shown_at < PREVIEW_EVERY_S:
            return
        shown_now = render(raw)
        if shown_now is not None and shown_now[0] != shown:
            shown, shown_at = shown_now[0], time.perf_counter()
            on_text(*shown_now)

    return show


def _answer_language(language: Optional[str], chunks: list[dict]) -> Optional[str]:
    """The student's language, or the course's when they chose so (and it is known)."""
    if chunks and learner_store.wants_course_language():
        course = detect_dominant_language(chunks)
        if course and course != "unknown":
            return course
    return language


async def generate_tutor_answer(question: str, chunks: list[dict], history: list, language: Optional[str],
                                uncovered: list[str], on_text: Optional[Callable] = None) -> Generation:
    """
    Tutor mode, the course covers the question (at least one part): a course
    block cited [Cn], then a short general block when it helps. uncovered :
    the parts below the gate, named to the model. Same guards as
    generate_answer (passages that give orders set aside, citations checked,
    untrusted URLs removed); what cannot be shown to come from the course is
    shown as general.
    """
    kept, dropped = filter_chunks(chunks)
    if not kept:
        return await generate_general_answer(question, history, language, tutor.OFF_COURSE, on_text, dropped)
    messages, id_to_chunk = tutor.build_tutor_messages(question, kept, history, _answer_language(language, kept),
                                                       uncovered)
    trusted = [c["text"] for c in kept]
    show = (_previewer(on_text, lambda raw: _tutor_preview(raw, id_to_chunk, trusted, language))
            if on_text else None)
    raw_answer, usage = await (call_llm(messages, role="tutor", on_text=show) if show
                               else call_llm(messages, role="tutor"))
    if tutor.forgot_its_pages(bracket_bare_ids(raw_answer, id_to_chunk), id_to_chunk):
        # 2 answers of 8 with a small model: the course told rightly, no page to open
        messages[-1].content += ("\n\nEvery sentence of the course block ends with the id of the excerpt it comes from, e.g. [C2]. "
                                 "A sentence no excerpt holds goes to the general block.")
        again, usage_again = await call_llm(messages, role="tutor")
        if not tutor.forgot_its_pages(again, id_to_chunk) and again.strip():
            raw_answer, usage = again, usage_again
    segments, sources, marked = _tutor_segments(raw_answer, id_to_chunk, trusted, language)
    if not tutor.joined_text(segments).strip():          # an empty course block: nothing to show ("1 + 1")
        return await generate_general_answer(question, history, language, tutor.OFF_COURSE, on_text, dropped)
    course = tutor.course_text(segments)
    return Generation(
        answer=tutor.joined_text(segments),
        # The judge reads the course block only: the general block is not meant to come from the excerpts
        answer_for_eval=strip_citations_for_eval(course) if course else tutor.joined_text(segments),
        sources=sources, raw_answer=raw_answer, context_ids=list(id_to_chunk), kept_chunks=kept,
        dropped_chunks=dropped, usage=usage, unsourced=not sources,
        invalid_citations=count_invalid_citations(raw_answer, id_to_chunk),
        segments=segments, course_text=course, not_in_course=marked,
    )


async def generate_move_answer(policy: str, state: tutor.TutorState, question: str, chunks: list[dict],
                               history: list, *, move: Optional[str] = None, locked: bool = False,
                               on_text: Optional[Callable] = None) -> Generation:
    """
    Tutor mode, a pedagogical move (a rung of the hint ladder, the student's
    answer checked, the previous answer rephrased). Same guards and blocks as
    a tutor answer, plus the question put to the student (ask block); the
    RESULT line of a check is read, then removed.
    """
    kept, dropped = filter_chunks(chunks) if chunks else ([], [])
    asked = tutor.TutorState(**{**state.to_dict(), "language": _answer_language(state.language, kept)})
    # First rung: no excerpt is shown to the model. It copied the passages that hold the answer into its
    # course block (2 exercises of 10: the SQL query, the majority rule); they stay saved for the next rungs
    first_rung = policy == tutor.HINT and not locked and state.rung <= tutor.FIRST_RUNG
    # "Simpler", too: with the excerpts at hand, the model copied them again ("simpler" was longer and as hard)
    from_memory = first_rung or (policy == tutor.REPHRASE and move != "example")
    messages, id_to_chunk = tutor.build_move_messages(policy, asked, question, [] if from_memory else kept, history,
                                                      move=move, locked=locked)
    trusted = [c["text"] for c in kept]

    written = "\n".join([question, state.exercise, *(m.content for m in history if m.type == "human")])

    def shown(raw: str, streaming: bool) -> tuple[str, Optional[str]]:
        """What the student may read of a move, and the result of a check."""
        body, result = tutor.read_result(raw, streaming=streaming)
        if policy != tutor.CHECK or not body:
            return body, result
        body, expected = tutor.read_expected(body, streaming=streaming)
        return (body if result == "correct" else tutor.hide_answer(body, expected, written)), result

    def render(raw: str):
        body, _ = shown(raw, True)
        return _tutor_preview(body, id_to_chunk, trusted, state.language) if body.strip() else None

    simpler = policy == tutor.REPHRASE and move != "example"
    # "Simpler" may be written twice: shown once it is kept
    show = _previewer(on_text, render) if on_text and not simpler else None
    raw_answer, usage = await (call_llm(messages, role="tutor", on_text=show) if show
                               else call_llm(messages, role="tutor"))
    before = next((m.content for m in reversed(history) if m.type == "ai"), "")
    copied = policy == tutor.REPHRASE and not simpler and bool(before) and tutor.copies(raw_answer, before)
    if (simpler and before and tutor.says_it_again(raw_answer, before)) or copied or not raw_answer.strip():
        messages[-1].content += ("\n\nYou have just copied the previous answer. Write only the example: the values first, then "
                                 "what happens at each step, to the result.") if copied else ("\n\nYou have just answered with the previous explanation again. Leave its list and its wording "
                                 "aside. One idea, one image, at most 70 words.") if simpler else ""
        raw_answer, usage = await call_llm(messages, role="tutor", temperature=0.6)
    body, result = shown(raw_answer, False)
    if policy == tutor.CHECK and result is None:
        # The first line was forgotten: without it, a right answer stayed "not yet" in what the student knows
        messages[-1].content += "\n\nStart with the line RESULT: correct or RESULT: not_yet, then the line EXPECTED:."
        raw_answer, usage = await call_llm(messages, role="tutor")
        body, result = shown(raw_answer, False)
    if policy == tutor.CHECK and tutor.contradicts_itself(raw_answer, question):
        messages[-1].content += ("\n\nYou wrote not_yet, but the right answer you gave is the student's. Work the exercise out again, "
                                 "then write the whole reply, its two first lines included.")
        raw_answer, usage = await call_llm(messages, role="tutor")
        body, result = shown(raw_answer, False)
        if tutor.contradicts_itself(raw_answer, question) and tutor.same_answer(
                tutor.read_expected(tutor.read_result(raw_answer)[0])[1], question):
            body, result = "", "correct"        # worked out twice, found twice: only its first line is wrong
    if policy == tutor.CHECK and result == "correct" and not re.sub(r"<[^>]*>", "", body).strip():
        body = f"<general>{tutor.well_done(state.language)}</general>"
    if policy == tutor.CHECK and result != "correct" and len(body.split()) < 5:
        body = f"<general>{tutor.not_yet(state.language)}</general>"
    segments, sources, _ = _tutor_segments(body, id_to_chunk, trusted, state.language)
    if policy == tutor.REPHRASE:
        segments = tutor.without_offers(segments)
    course = tutor.course_text(segments)
    return Generation(
        answer=tutor.joined_text(segments),
        answer_for_eval=strip_citations_for_eval(course) if course else tutor.joined_text(segments),
        sources=sources, raw_answer=raw_answer, context_ids=list(id_to_chunk), kept_chunks=kept,
        dropped_chunks=list(dropped), usage=usage, invalid_citations=count_invalid_citations(raw_answer, id_to_chunk),
        segments=segments, course_text=course, result=result,
    )


async def generate_general_answer(question: str, history: list, language: Optional[str], policy: str,
                                  on_text: Optional[Callable] = None, dropped: tuple = ()) -> Generation:
    """Tutor mode, nothing from the course: a short general explanation, shown as such."""
    messages = tutor.build_general_messages(question, history, language, policy)

    def render(raw: str):
        end = max(raw.rfind(" "), raw.rfind("\n"))
        text = tutor.without_tags(strip_untrusted_urls(remove_citation_ids(raw[:end + 1]), []))
        return (text, [], [{"kind": "general", "text": text}]) if text else None

    show = _previewer(on_text, render) if on_text else None
    raw_answer, usage = await (call_llm(messages, role="tutor", on_text=show) if show
                               else call_llm(messages, role="tutor"))
    text = tutor.without_tags(strip_untrusted_urls(remove_citation_ids(raw_answer), [])).strip()
    return Generation(answer=text, answer_for_eval=text, sources=[], raw_answer=raw_answer, context_ids=[],
                      kept_chunks=[], dropped_chunks=list(dropped), usage=usage,
                      segments=[{"kind": "general", "text": text}] if text else [])


def _log_answer(outcome: str, timings: dict, *, candidates: int, passages: list,
                generation: Optional[Generation] = None, second_chance: Optional[SecondChance] = None) -> None:
    """
    One line per question asked to the documents: what happened, the time of
    each step, the best reranking score (against the refusal threshold), and
    for an answer its sources and the citations that matched no excerpt.
    Never the question, the passages or the answer.
    """
    best = max((c["rerank_score"] for c in passages if c.get("rerank_score") is not None), default=None)
    fields = {
        "outcome": outcome, "candidates": candidates, "passages": len(passages),
        "best_rerank": round(best, 3) if best is not None else None,
        "second_chance": None if second_chance is None else bool(getattr(second_chance, "used", False)),
        "sources": len(generation.sources) if generation else 0,
        "invalid_citations": generation.invalid_citations if generation else 0,
        "unsourced": bool(generation and generation.unsourced),
        "model": (generation.usage or {}).get("model") if generation else None,
        "timings_ms": dict(timings),
    }
    logger.info("rag %s: " + " ".join(f"{k}=%s" for k in list(fields)[1:]), *fields.values(), extra=fields)


def rerank_retrieval(retrieval, top_k: int) -> list[dict]:
    """
    Rerank shared by ask_async and the evaluation. Question with several parts:
    each group is reranked against ITS sub-question (relative filter included),
    then the groups are interleaved rank by rank (the 1st of each sub-question,
    then the 2nds...): each part has its best pages in the context, without
    duplicates, within top_k.
    """
    if not retrieval.groups:
        return rerank(retrieval.plan.standalone_question, retrieval.chunks, top_k,
                      **_also(retrieval, retrieval.plan.standalone_question))
    return _interleave([part.chunks for part in rank_parts(retrieval, top_k)], top_k)


def _interleave(ranked: list[list[dict]], top_k: int) -> list[dict]:
    merged, seen = [], set()
    for rank in range(max((len(group) for group in ranked), default=0)):
        for group in ranked:
            if rank < len(group) and group[rank]["metadata"].get("chunk_uid") not in seen:
                seen.add(group[rank]["metadata"].get("chunk_uid"))
                merged.append(group[rank])
    return merged[:top_k]


@dataclass
class Part:
    """One part of the question (the whole question when it has one part) and its ranked passages."""
    question: str
    chunks: list[dict] = field(default_factory=list)
    second_chance: Optional[SecondChance] = None

    @property
    def best_score(self) -> Optional[float]:
        return max((c.get("rerank_score") for c in self.chunks), default=None)

    @property
    def covered(self) -> bool:
        return passes_gate(self.chunks)

    def to_dict(self) -> dict:
        return {"question": self.question, "best_score": self.best_score, "covered": self.covered,
                "second_chance": self.second_chance.to_dict() if self.second_chance else None}


def rank_parts(retrieval, top_k: int) -> list[Part]:
    """Each part reranked against its own question: the gate can then be applied part by part."""
    if not retrieval.groups:
        question = retrieval.plan.standalone_question
        return [Part(question, rerank(question, retrieval.chunks, top_k, **_also(retrieval, question)))]
    return [Part(sub_question, rerank(sub_question, chunks, top_k, **_also(retrieval, sub_question)))
            for sub_question, chunks in retrieval.groups]


def _also(retrieval, question: str) -> dict:
    """The question in the documents' language, for the reranker, when it was translated."""
    translated = getattr(retrieval, "translated", None) or {}
    return {"also": translated[question]} if question in translated else {}


async def second_chance_parts(parts: list[Part], drive_ids=None) -> None:
    """
    Tutor mode: each part below the gate gets its own second chance (in
    parallel); a part that passes afterwards takes the new passages.
    """
    failing = [part for part in parts if not part.covered]
    results = await asyncio.gather(*(second_chance(QueryPlan(standalone_question=part.question), part.chunks, drive_ids)
                                     for part in failing))
    for part, (_retrieval, final, attempt) in zip(failing, results, strict=True):
        part.second_chance = attempt
        if final is not None:
            part.chunks = final


def plan_covers(retrieval) -> bool:
    """The passages found answer at least one part of the question (the gate, before anything is written)."""
    return bool(retrieval.chunks) and any(part.covered for part in rank_parts(retrieval, TOP_K_RERANKED))


def passes_gate(chunks: list[dict]) -> bool:
    best = max((c.get("rerank_score") for c in chunks), default=None)
    return REFUSAL_THRESHOLD is None or best is None or best >= REFUSAL_THRESHOLD


async def second_chance(plan, final_chunks: list[dict], drive_ids=None):
    """
    The gate is about to refuse: rewrite the question with the documents'
    terms (src/retrieval/second_chance.py), search and rerank again in the
    same documents. Returns (retrieval, final_chunks, attempt); retrieval and
    final_chunks are None unless the new ranking passes the gate. Shared by
    ask_async and the evaluation.
    """
    attempt = await reformulate(plan.standalone_question, final_chunks)
    if not attempt.question:
        return None, None, attempt
    retrieval = await advanced_retrieve_async(
        attempt.question, k=TOP_K_RETRIEVAL, use_multi_query=False, use_hyde=False,
        history=None, use_decomposition=False, drive_ids=drive_ids)
    if not retrieval.chunks:
        return None, None, attempt
    final = await asyncio.to_thread(rerank_retrieval, retrieval, TOP_K_RERANKED)
    attempt.best_score = max(c["rerank_score"] for c in final)
    attempt.used = passes_gate(final)
    return (retrieval, final, attempt) if attempt.used else (None, None, attempt)


def _heading(chunk: dict) -> str:
    """Topic of a passage (src/notions.py)."""
    return notion_of(chunk["text"], chunk["metadata"])


def near_topics(chunks: list[dict]) -> list[dict]:
    """
    Refusal that came close (best score within NEAR_MARGIN of the threshold):
    the best passages of distinct topics, to open in the viewer. Far from the
    threshold the passages are unrelated: nothing is shown.
    """
    if REFUSAL_THRESHOLD is None:
        return []
    topics, seen = [], set()
    for chunk in sorted(chunks, key=lambda c: c.get("rerank_score", float("-inf")), reverse=True):
        if chunk.get("rerank_score", float("-inf")) < REFUSAL_THRESHOLD - NEAR_MARGIN:
            break
        meta, title = chunk["metadata"], _heading(chunk)
        if title.lower() in seen:
            continue
        seen.add(title.lower())
        topics.append({
            "title": title,
            "file": meta["source"],
            "drive_id": meta.get("drive_id"),
            "page": meta.get("page"),
            "total_pages": meta.get("total_pages", "?"),
            "format": meta.get("file_format", "?"),
            "excerpt": chunk["text"][:EXCERPT_CHARS],
            "ocr": bool(meta.get("ocr")),
        })
        if len(topics) == MAX_SUGGESTIONS:
            break
    return topics


def _chunk_ref(chunk: dict) -> dict:
    """Compact reference of a chunk for the evaluation trace (without the text)."""
    meta = chunk["metadata"]
    return {
        "chunk_uid": meta.get("chunk_uid"),
        "drive_id": meta.get("drive_id"),
        "page": meta.get("page"),
        "score": chunk.get("score"),
        "rerank_score": chunk.get("rerank_score"),
    }


# What the tutor's planner read about the student during one answer (ask_async)
_heard: ContextVar[Optional[dict]] = ContextVar("heard", default=None)


@traceable(run_type="chain", name="RAG Query")
async def ask_async(question: str, thread_id: str, *, learn: bool = False, **options) -> dict:
    """
    An answer (_answer: its options and the keys returned), plus "learned":
    with learn (the API; never the evaluation), what the tutor deduced about
    the student from this message, to announce once, or None.
    """
    heard: dict = {}
    token, weak = _heard.set(heard), learner_store.struggling.set(False)
    try:
        result = await _answer(question, thread_id, **options)
    finally:
        _heard.reset(token)
        learner_store.struggling.reset(weak)
    suggest = (options.get("mode") == "tutor" and bool(result.get("sources"))
               and result.get("policy") not in (tutor.QUIZ, tutor.LOOKUP)
               and learner_store.suggests_test(heard.get("mastery")))
    learned = None
    if learn and options.get("mode") == "tutor":
        ids = result.get("message_ids") or []
        learned = learner_store.observe(heard.get("hint"), options.get("move"), thread_id=thread_id,
                                        message_id=ids[0] if ids else None)
    return {**result, "learned": learned, "suggest_test": suggest}


def _note_focus(chunks: list[dict]) -> None:
    """
    Tutor mode: the mastery of the notion of the main passage, read once per
    answer. Below WEAK (with evidence): a more helpful first rung and a
    reminder of prerequisites (in the profile block); above STRONG, "test
    me" is put forward.
    """
    heard = _heard.get()
    if heard is None or not chunks or "mastery" in heard:
        return
    heard["mastery"] = mastery = learner_store.mastery_of_passage(chunks[0])
    if mastery is not None and mastery < learner_store.WEAK:
        learner_store.struggling.set(True)


async def _answer(
    question: str,
    thread_id: str,
    *,
    use_multi_query: bool = USE_MULTI_QUERY,
    use_hyde: bool = USE_HYDE,
    use_rewrite: bool = True,
    with_trace: bool = False,
    scope: Optional[ResolvedScope] = None,
    use_second_chance: bool = SECOND_CHANCE,
    on_event: Optional[Callable[[dict], None]] = None,
    mode: Literal["rag", "tutor"] = "rag",
    explain_anyway: bool = False,
    move: Optional[str] = None,
    in_course: bool = False,
) -> dict:
    """
    Complete RAG pipeline (async: called by the FastAPI backend).

    Parameters
    ----------
    thread_id : conversation identifier, scopes the history in SQLite.
    use_multi_query, use_hyde : query expansion steps, disabled by default
        (src/config.py: their gain was absorbed by the reranker).
    use_rewrite : rewriting of the question with the history before the search
        (follow-up questions); can be disabled for the ablations.
    with_trace : adds a "trace" key for the evaluation: query plan, ranked
        candidates, chunks kept, raw answer of the LLM, duration of each step (ms)
        and tokens of the generation call.
    scope : scope of the conversation (src/retrieval/scope.py); None or inactive =
        all the documents. A refusal within a scope says so.
    use_second_chance : before a refusal of the gate, rephrase the question with
        the words of the documents and search again (second_chance).
    mode : "rag" = the course only (refuses otherwise) ; "tutor" = the course
        first, then a general explanation kept apart (src/generation/tutor.py).
    explain_anyway : tutor mode, the documents chosen for the conversation do
        not cover the question and the student asks for a general explanation.
    move : tutor mode, a quick-reply button under the last answer ("simpler",
        "example", "next_hint", tutor.MOVES): no planning, the passages of
        that answer are read again (a new search if they are gone).
    in_course : tutor mode, "is this in my course?": yes with the pages, or no,
        without explanation (also when the planner reads that intent).
    on_event : the answer followed as it is made: {"type": "stage", "stage":
        "searching" | "ranking" | "second_chance" | "writing"}, then
        {"type": "text", "text": ..., "sources": [...]} (the whole answer so far
        and the pages it cites).

    Returns
    -------
    dict ALWAYS with the same keys (even when no document is found):
    answer, answer_for_eval, sources, raw_contexts, dominant_doc_language,
    refused_by_gate, refused (gate OR refusal of the LLM), unsourced, message_ids,
    scope (the one used, None = all the documents), suggestions (close topics after
    a narrow refusal), parts (Tutor mode: each part of the question, its best score,
    covered or not; None in Course mode), verdict, policy, segments, tutor_state
    (Tutor mode, None in Course mode) (+ trace if with_trace).
    """
    scoped = bool(scope and scope.active)
    scope_summary = scope.summary() if scope else None
    emit = on_event or (lambda event: None)
    timings = {}
    start = time.perf_counter()

    # History read BEFORE the search: it makes the question standalone ("Et ses
    # inconvenients ?") before searching, not only when generating.
    # Two histories. The planner reads every answer mode (a follow-up question
    # may refer to a Direct or Tutor turn; not to the study tools). The generator
    # only reads what comes from the documents: a Direct answer (unsourced) must
    # never be the basis of an answer taken from the documents; Course mode only
    # reads the part of a Tutor turn taken from the course.
    planner_history = get_history(thread_id, modes=("rag", "tutor", "direct"))
    history = (get_history(thread_id, modes=("rag", "tutor"), course_text_of=("tutor",)) if mode == "rag"
               else get_history(thread_id, modes=("rag", "tutor")))
    # Tutor mode: the last answer, if it was the tutor's (exercise in progress, its passages)
    previous_turn = last_tutor_turn(thread_id) if mode == "tutor" else None
    previous = tutor.TutorState.from_dict(previous_turn["state"]) if previous_turn else None
    drive_ids = scope.drive_ids if scoped else None
    followed = on_event is not None
    if mode == "tutor" and move in tutor.MOVES:
        policy, state = tutor.plan_move(previous, intent=None, move=move)
        if policy == tutor.QUIZ:
            topic = (previous.exercise if previous and previous.active else None) or _topic_of(previous, previous_turn)
            return await _tutor_quiz(question, thread_id, topic=topic, state=state, scope=scope,
                                     scope_summary=scope_summary, timings=timings, start=start, emit=emit)
        emit({"type": "stage", "stage": "searching"})
        chunks = await _move_passages(previous_turn, drive_ids, _topic_of(previous, previous_turn))
        _note_focus(chunks)
        timings["retrieval_ms"] = _elapsed_ms(start)
        return await _tutor_move(question, thread_id, policy=policy, state=state, previous=previous, move=move,
                                 chunks=chunks, history=history, plan=None, scope_summary=scope_summary,
                                 timings=timings, start=start, emit=emit, followed=followed, with_trace=with_trace)
    if said := small_talk(question, mode):
        return _talk(question, thread_id, text=said, mode=mode, previous_turn=previous_turn,
                     scope_summary=scope_summary, with_trace=with_trace, timings=timings, start=start)
    emit({"type": "stage", "stage": "searching"})

    # A course or a document named in the question: the search is limited to it, and the answer says so.
    # It stays the subject of the conversation: the next questions look there first, then everywhere
    course, focus = None, None
    if not scoped:
        if found := await asyncio.to_thread(named.find, question):
            scope, scoped, course = found, True, named.label(found)
            scope_summary = scope.summary()
        elif previous and previous.course:
            course, focus = previous.course, await asyncio.to_thread(named.find, f"cours {previous.course}")
    overview_args = dict(scope=scope, scoped=scoped, scope_summary=scope_summary, timings=timings, start=start, emit=emit,
                         followed=followed, with_trace=with_trace)
    if mode == "tutor" and scoped and overview.asks_for_one(question) and not in_course and tutor.lookup_notion(question) is None:
        return await _tutor_overview(question, thread_id, plan=QueryPlan(standalone_question=question, intent="overview",
                                                                         language=question_language(question)), **overview_args)

    # STEP 1: planning (rewriting, multi-query, HyDE), then parallel searches.
    # "Is X in my course?" (Tutor mode): X alone is searched, without planning
    notion = tutor.lookup_notion(question) if mode == "tutor" else None
    retrieval = await advanced_retrieve_async(
        notion or question, k=TOP_K_RETRIEVAL, use_multi_query=use_multi_query and not notion,
        use_hyde=use_hyde and not notion, history=planner_history if use_rewrite and not notion else None,
        drive_ids=scope.drive_ids if scoped else focus.drive_ids if focus else None, tutor=mode == "tutor" and not notion,
    )
    if focus and plan_covers(retrieval):
        scope, scoped, scope_summary = focus, True, focus.summary()
    elif focus:                                 # not in this course: everywhere, with the same plan
        planned = retrieval.plan
        retrieval = await advanced_retrieve_async(planned.standalone_question, k=TOP_K_RETRIEVAL, use_multi_query=False,
                                                  use_hyde=False, history=None)
        retrieval.plan = planned
    candidates, plan = retrieval.chunks, retrieval.plan
    if notion:
        plan.intent, plan.language = "in_course", plan.language or question_language(question)
    timings["retrieval_ms"] = _elapsed_ms(start)
    if plan.profile_hint and _heard.get() is not None:
        _heard.get()["hint"] = plan.profile_hint
    if mode == "tutor" and plan.intent == "memory":
        return _tutor_memory(question, thread_id, plan=plan, scope_summary=scope_summary, timings=timings, start=start)
    if plan.intent == "overview" and not (scoped or focus or overview.asks_for_one(question)):
        plan.intent = "question"                # "what are the graph algorithms?" names a notion, not a course
    if mode == "tutor" and plan.intent == "overview":
        if focus:                               # "and its exams?": of the course the conversation is about
            overview_args.update(scope=focus, scoped=True, scope_summary=focus.summary())
        return await _tutor_overview(question, thread_id, plan=plan, **overview_args)
    if mode == "tutor":
        _note_focus(candidates)

    # What the planner reads is checked by the code against the conversation
    if mode == "tutor":
        asked = tutor.asked_the_student(previous_turn)
        if plan.intent in (None, "question", "exercise") and asked and tutor.reads_as_answer(question):
            plan.intent = "answer"              # the tutor asked, this is the reply
        elif plan.intent == "answer" and (not asked or tutor.asks_for_material(question)):
            plan.intent = "question"            # nothing was asked, or a request: there is no answer to check
        elif plan.intent == "in_course" and not notion and not tutor.speaks_of_the_course(question):
            plan.intent = "question"            # "1 + 1" was told that the course does not cover it
        if tutor.is_a_sum(question) and plan.intent != "answer":
            # "1 + 1": no method to hint at, and the closest passage was a matrix full of 1s, explained at length
            plan.intent, candidates = "question", []
    if mode == "tutor":
        # An exercise, a request for help, an answer of the student: a pedagogical move
        policy, state = tutor.plan_move(previous, intent=plan.intent, question=plan.standalone_question or question,
                                        language=plan.language, start_rung=learner_store.start_rung())
        if policy is not None:
            same_exercise = previous is not None and previous.active and state.exercise_id == previous.exercise_id
            chunks = (await _move_passages(previous_turn, drive_ids, _topic_of(previous, previous_turn))
                      if policy == tutor.REPHRASE
                      else await _move_passages(previous_turn, drive_ids, None)
                      if same_exercise or (policy == tutor.CHECK and tutor.asked_the_student(previous_turn)) else [])
            if not chunks and candidates:
                parts = await asyncio.to_thread(rank_parts, retrieval, TOP_K_RERANKED)
                chunks = _interleave([part.chunks for part in parts if part.covered], TOP_K_RERANKED)
            return await _tutor_move(question, thread_id, policy=policy, state=state, previous=previous,
                                     move="example" if policy == tutor.REPHRASE and tutor.wants_an_example(question) else None,
                                     chunks=chunks, history=history, plan=plan, scope_summary=scope_summary,
                                     timings=timings, start=start, emit=emit, followed=followed,
                                     with_trace=with_trace, candidates=candidates)

    lookup = mode == "tutor" and (in_course or plan.intent == "in_course")
    lookup_args = dict(plan=plan, scoped=scoped, scope_summary=scope_summary, timings=timings, start=start,
                       emit=emit, with_trace=with_trace)
    if lookup and not candidates:
        return await _tutor_lookup(question, thread_id, chunks=[], has_passages=False, candidates=candidates,
                                   **lookup_args)

    if not candidates and mode == "tutor":
        policy = (tutor.OFF_COURSE if tutor.is_a_sum(question)
                  else tutor.choose_policy(has_passages=False, covered=[], scoped=scoped, explain_anyway=explain_anyway))
        return await _tutor_without_course(question, thread_id, plan=plan, policy=policy, history=history,
                                           scope_summary=scope_summary, candidates=[], final_chunks=[],
                                           suggestions=[], parts=None, attempt=None, timings=timings, start=start,
                                           emit=emit, followed=on_event is not None, with_trace=with_trace)

    if not candidates:
        # Empty index: no LLM call, and the same result format as the nominal case.
        # Within a scope, it is a refusal like any other (saved).
        said_in = plan.language or question_language(question)
        message = (refusal_message(said_in, scoped=True) if scoped
                   else EMPTY_INDEX_MESSAGES.get(said_in, EMPTY_INDEX_MESSAGES["fr"]))
        message_ids = ([append_message(thread_id, "human", question, mode=mode),
                        append_message(thread_id, "ai", message, mode=mode, refused=True, scope=scope_summary)]
                       if scoped else [])
        result = {
            "answer": message,
            "answer_for_eval": message,
            "sources": [],
            "raw_contexts": [],
            "dominant_doc_language": "unknown",
            "refused_by_gate": scoped,
            "refused": scoped,
            "unsourced": False,
            "message_ids": message_ids,
            "scope": scope_summary,
            "suggestions": [],
            "parts": None,
            "verdict": None,
            "policy": None,
            "segments": None,
            "tutor_state": None,
        }
        timings["total_ms"] = _elapsed_ms(start)
        _log_answer("empty index" if not scoped else "refused (scope)", timings, candidates=0, passages=[])
        if with_trace:
            result["trace"] = {"plan": plan.to_dict(), "candidates": [], "final_chunks": [], "raw_answer": None,
                               "timings_ms": timings, "usage": None, "second_chance": None}
        return result

    # STEP 2: reranking with a relative threshold, against the STANDALONE question
    # (the cross-encoder cannot judge a passage against "Et ses inconvenients ?")
    # or, for a question with several parts, per sub-question.
    # Cross-encoder on CPU: in a thread, otherwise it freezes the event loop (all
    # the other requests wait).
    emit({"type": "stage", "stage": "ranking"})
    step = time.perf_counter()
    parts: Optional[list[Part]] = None
    if mode == "tutor":
        parts = await asyncio.to_thread(rank_parts, retrieval, TOP_K_RERANKED)
        final_chunks = _interleave([part.chunks for part in parts], TOP_K_RERANKED)
    else:
        final_chunks = await asyncio.to_thread(rerank_retrieval, retrieval, TOP_K_RERANKED)
    timings["rerank_ms"] = _elapsed_ms(step)

    # STEP 2b: refusal decided by the code. If even the best passage is below the
    # calibrated threshold, none is relevant: localized refusal WITHOUT calling the
    # LLM (deterministic, instant, free) instead of hoping the prompt makes it
    # refuse. Sub-questions: one covered part is enough to answer (partial answer).
    # Before refusing: a second chance with the words of the documents (the LLM
    # still answers the original question).
    attempt: Optional[SecondChance] = None
    if parts is not None:
        # Tutor mode: the same threshold, applied part by part after each
        # part's second chance; the parts below it leave the context (the
        # model is told they are not in the course).
        if use_second_chance and not all(part.covered for part in parts):
            emit({"type": "stage", "stage": "second_chance"})
            step = time.perf_counter()
            await second_chance_parts(parts, scope.drive_ids if scoped else None)
            timings["second_chance_ms"] = _elapsed_ms(step)
            attempt = next((part.second_chance for part in parts if part.second_chance), None)
        covered = [part for part in parts if part.covered]
        final_chunks = _interleave([part.chunks for part in covered or parts], TOP_K_RERANKED)
    elif not passes_gate(final_chunks) and use_second_chance:
        emit({"type": "stage", "stage": "second_chance"})
        step = time.perf_counter()
        retried, retried_final, attempt = await second_chance(plan, final_chunks,
                                                              scope.drive_ids if scoped else None)
        timings["second_chance_ms"] = _elapsed_ms(step)
        if retried is not None:
            candidates, final_chunks = retried.chunks, retried_final

    if not (any(part.covered for part in parts) if parts is not None else passes_gate(final_chunks)):
        message = refusal_message(plan.language or question_language(question), scoped=scoped)
        # Passages judged unrelated by the second chance: nothing to show
        unrelated = attempt is not None and not attempt.related and not attempt.error
        suggestions = [] if unrelated else near_topics(final_chunks)
        if lookup:
            return await _tutor_lookup(question, thread_id, chunks=[], has_passages=True, candidates=candidates,
                                       **lookup_args)
        if parts is not None:
            policy = tutor.choose_policy(has_passages=True, covered=[False] * len(parts), scoped=scoped,
                                         explain_anyway=explain_anyway)
            return await _tutor_without_course(question, thread_id, plan=plan, policy=policy, history=history,
                                               scope_summary=scope_summary, candidates=candidates,
                                               final_chunks=final_chunks, suggestions=suggestions, parts=parts,
                                               attempt=attempt, timings=timings, start=start, emit=emit,
                                               followed=on_event is not None, with_trace=with_trace)
        message_ids = [append_message(thread_id, "human", question, mode=mode),
                       append_message(thread_id, "ai", message, mode=mode, refused=True, scope=scope_summary,
                                      suggestions=suggestions)]
        result = {
            "answer": message,
            "answer_for_eval": message,
            "sources": [],
            "raw_contexts": [c["text"] for c in final_chunks],
            "dominant_doc_language": detect_dominant_language(final_chunks),
            "refused_by_gate": True,
            "refused": True,
            "unsourced": False,
            "message_ids": message_ids,
            "scope": scope_summary,
            "suggestions": suggestions,
            "parts": None,
            "verdict": None,
            "policy": None,
            "segments": None,
            "tutor_state": None,
        }
        timings["total_ms"] = _elapsed_ms(start)
        _log_answer("refused (gate)", timings, candidates=len(candidates), passages=final_chunks,
                    second_chance=attempt)
        if with_trace:
            result["trace"] = {"plan": plan.to_dict(), "candidates": [_chunk_ref(c) for c in candidates],
                               "final_chunks": [_chunk_ref(c) for c in final_chunks], "raw_answer": None,
                               "context_ids": [], "timings_ms": timings, "usage": None,
                               "second_chance": attempt.to_dict() if attempt else None}
        return result

    if lookup:
        return await _tutor_lookup(question, thread_id, chunks=final_chunks, has_passages=True, candidates=candidates,
                                   **lookup_args)

    # STEPS 3 to 5: generation (anti-injection filter, prompt, LLM call, NO_ANSWER,
    # citations, URLs), see generate_answer. Original question + history: the LLM
    # sees the conversation as it took place.
    emit({"type": "stage", "stage": "writing"})
    step = time.perf_counter()
    policy = verdict = None
    if parts is not None:
        policy = tutor.choose_policy(has_passages=True, covered=[part.covered for part in parts], scoped=scoped)
        generation = await generate_tutor_answer(question, final_chunks, history, plan.language,
                                                 [part.question for part in parts if not part.covered],
                                                 on_text=_text_event(emit) if on_event else None)
        if not generation.context_ids:          # every passage set aside: a general explanation only
            policy = tutor.OFF_COURSE
        verdict = tutor.verdict(policy, bool(generation.sources), generation.not_in_course)
    else:
        generation = await generate_answer(question, final_chunks, history, plan.language,
                                           on_text=(lambda text, sources: emit({"type": "text", "text": text, "sources": sources}))
                                           if on_event else None)
    timings["generation_ms"] = _elapsed_ms(step)
    if generation.refused and scoped:
        generation.answer = generation.answer_for_eval = refusal_message(
            plan.language or question_language(question), scoped=True)

    # STEP 6: the history is saved (scoped by thread_id)
    tutor_state = (tutor.TutorState(language=plan.language, topic=plan.standalone_question or question, course=course).to_dict()
                   if parts is not None else None)
    tutor_fields = ({"course_text": generation.course_text, "segments": generation.segments, "verdict": verdict,
                     "policy": policy, "context": [_context_ref(c) for c in generation.kept_chunks],
                     "tutor_state": tutor_state}
                    if parts is not None else {})
    message_ids = [append_message(thread_id, "human", question, mode=mode),
                   append_message(thread_id, "ai", generation.answer, mode=mode, sources=generation.sources,
                                  refused=generation.refused, unsourced=generation.unsourced, scope=scope_summary,
                                  **tutor_fields)]

    result = {
        "answer": generation.answer,
        "answer_for_eval": generation.answer_for_eval,
        "sources": generation.sources,
        "raw_contexts": [c["text"] for c in generation.kept_chunks],
        "dominant_doc_language": detect_dominant_language(final_chunks),
        "refused_by_gate": False,
        "refused": generation.refused,
        "unsourced": generation.unsourced,
        "message_ids": message_ids,   # [question, answer]: deletion from the interface
        "scope": scope_summary,
        "suggestions": [],
        # Tutor mode: each part of the question, its best score and whether the course covers it,
        # where the answer comes from (decided by the code), how it was made, its course and general blocks
        "parts": [part.to_dict() for part in parts] if parts is not None else None,
        "verdict": verdict,
        "policy": policy,
        "segments": generation.segments,
        "tutor_state": tutor_state,
        # Model that answered: the API says when a backup provider answered in place of the chosen one
        "usage": generation.usage,
    }
    timings["total_ms"] = _elapsed_ms(start)
    _log_answer("refused (model)" if generation.refused else "answered", timings, candidates=len(candidates),
                passages=final_chunks, generation=generation, second_chance=attempt)
    if with_trace:
        result["trace"] = {
            "plan": plan.to_dict(),
            "candidates": [_chunk_ref(c) for c in candidates],
            # Order = the one of the ids C1, C2... (chunks dropped by the filter excluded)
            "final_chunks": [_chunk_ref(c) for c in generation.kept_chunks],
            "dropped_chunks": [_chunk_ref(c) for c in generation.dropped_chunks],
            "raw_answer": generation.raw_answer,
            "context_ids": generation.context_ids,
            "timings_ms": timings,
            # Tokens of the generation call (planning not counted)
            "usage": generation.usage,
            "second_chance": attempt.to_dict() if attempt else None,
        }
    return result


def _text_event(emit):
    """The tutor's answer so far, with its blocks (the course mode sends text and sources only)."""
    return lambda text, sources, segments: emit({"type": "text", "text": text, "sources": sources,
                                                 "segments": segments})


def _context_ref(chunk: dict) -> dict:
    """A passage given to the model, found again later by its uid, else by its file and page."""
    meta = chunk["metadata"]
    return {"chunk_uid": meta.get("chunk_uid"), "drive_id": meta.get("drive_id"), "page": meta.get("page")}


async def _tutor_without_course(question: str, thread_id: str, *, plan, policy: str, history: list,
                                scope_summary, candidates: list, final_chunks: list, suggestions: list, parts,
                                attempt, timings: dict, start: float, emit, followed: bool, with_trace: bool) -> dict:
    """
    Tutor mode, the course covers no part of the question. Documents chosen
    for the conversation: say so, no model call (the student can search
    everywhere, or ask for an explanation anyway). Otherwise a short general
    explanation, announced as such, with the closest passages when there are.
    """
    generation = None
    if policy == tutor.OUTSIDE_SELECTION:
        answer, segments = refusal_message(plan.language, scoped=True), None
    else:
        emit({"type": "stage", "stage": "writing"})
        step = time.perf_counter()
        generation = await generate_general_answer(question, history, plan.language, policy,
                                                   on_text=_text_event(emit) if followed else None)
        timings["generation_ms"] = _elapsed_ms(step)
        answer, segments = generation.answer, generation.segments
    verdict = tutor.verdict(policy, cited=False)
    refused = policy == tutor.OUTSIDE_SELECTION
    state = tutor.TutorState(language=plan.language, topic=plan.standalone_question or question).to_dict()
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", answer, mode="tutor", refused=refused, scope=scope_summary,
                                  suggestions=suggestions, segments=segments, verdict=verdict, policy=policy,
                                  tutor_state=state)]
    result = {
        "answer": answer,
        "answer_for_eval": answer,
        "sources": [],
        "raw_contexts": [c["text"] for c in final_chunks],
        "dominant_doc_language": detect_dominant_language(final_chunks) if final_chunks else "unknown",
        "refused_by_gate": refused,
        "refused": refused,
        "unsourced": False,
        "message_ids": message_ids,
        "scope": scope_summary,
        "suggestions": suggestions,
        "parts": [part.to_dict() for part in parts] if parts is not None else None,
        "verdict": verdict,
        "policy": policy,
        "segments": segments,
        "tutor_state": state,
        "usage": generation.usage if generation else None,
    }
    timings["total_ms"] = _elapsed_ms(start)
    _log_answer(f"tutor ({policy})", timings, candidates=len(candidates), passages=final_chunks,
                generation=generation, second_chance=attempt)
    if with_trace:
        result["trace"] = {"plan": plan.to_dict(), "candidates": [_chunk_ref(c) for c in candidates],
                           "final_chunks": [_chunk_ref(c) for c in final_chunks],
                           "raw_answer": generation.raw_answer if generation else None, "context_ids": [],
                           "timings_ms": timings, "usage": generation.usage if generation else None,
                           "second_chance": attempt.to_dict() if attempt else None}
    return result


async def _tutor_quiz(question: str, thread_id: str, *, topic: Optional[str], state, scope, scope_summary,
                      timings: dict, start: float, emit) -> dict:
    """
    Tutor mode, "test me": a short quiz on the topic of the last answer (the
    quiz tool, each question from a cited passage). The answers stay on the
    server: the student's choice is checked by /study/answer, first answer
    only. The message text lists the questions, never their answers.
    """
    from src.generation.study import make_study
    emit({"type": "stage", "stage": "writing"})
    step = time.perf_counter()
    # The last answer was on a whole course: a quiz on it, not on the words of the request
    if not (scope and scope.active) and state.course and (found := await asyncio.to_thread(named.find, f"cours {state.course}")):
        scope, scope_summary = found, found.summary()
        topic = None if topic == state.course else topic
    topic = tutor.short_topic(topic)
    made = await make_study("quiz", topic, scope, tutor.QUIZ_QUESTIONS)
    timings["generation_ms"] = _elapsed_ms(step)
    study = {**made.study(topic), "graded": True}
    text = "\n".join(f"{i}. {q['question']}" for i, q in enumerate(study["questions"], start=1))
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", text, mode="tutor", sources=made.sources, scope=scope_summary,
                                  study=study, policy=tutor.QUIZ, tutor_state=state.to_dict())]
    timings["total_ms"] = _elapsed_ms(start)
    return {
        "answer": text, "answer_for_eval": text, "sources": made.sources, "raw_contexts": [],
        "dominant_doc_language": "unknown", "refused_by_gate": False, "refused": False, "unsourced": False,
        "message_ids": message_ids, "scope": scope_summary, "suggestions": [], "parts": None, "verdict": None,
        "policy": tutor.QUIZ, "segments": None, "tutor_state": state.to_dict(),
        "study": public_study(study), "usage": made.usage,
    }


async def _tutor_overview(question: str, thread_id: str, *, plan, scope, scoped: bool, scope_summary, timings: dict, start: float,
                          emit, followed: bool, with_trace: bool) -> dict:
    """
    Tutor mode, a whole course to understand or revise (src/generation/overview.py):
    what it covers, its exams, what to prepare first, from its own files. No course
    named or chosen: the code asks which one, without a model call.
    """
    language, course = plan.language, named.label(scope) if scoped else None
    if scoped:
        material = await asyncio.to_thread(overview.gather, scope.drive_ids)
    if not scoped or not material["passages"]:
        text = overview.which_course(language, await asyncio.to_thread(named.courses))
        generation = Generation(answer=text, answer_for_eval=text, sources=[], raw_answer=None, context_ids=[], kept_chunks=[],
                                dropped_chunks=[], usage=None)
    else:
        kept, dropped = filter_chunks(material["passages"])
        messages, id_to_chunk = overview.build_messages(question, course, {**material, "passages": kept}, _answer_language(language, kept))
        trusted = [c["text"] for c in kept]
        emit({"type": "stage", "stage": "writing"})
        step = time.perf_counter()
        show = (_previewer(_text_event(emit), lambda raw: _tutor_preview(raw, id_to_chunk, trusted, language)) if followed else None)
        raw_answer, usage = await (call_llm(messages, role="tutor", on_text=show) if show else call_llm(messages, role="tutor"))
        segments, sources, _ = _tutor_segments(raw_answer, id_to_chunk, trusted, language)
        if not sources:                         # a whole course told without one page to open: asked once more
            messages[-1].content += "\n\nEvery line on the course or its exams ends with the id of its excerpt, e.g. [C2]."
            again, usage_again = await call_llm(messages, role="tutor")
            found = _tutor_segments(again, id_to_chunk, trusted, language)
            if found[1]:
                raw_answer, usage, (segments, sources, _) = again, usage_again, found
        timings["generation_ms"] = _elapsed_ms(step)
        course_text = tutor.course_text(segments)
        generation = Generation(answer=tutor.joined_text(segments),
                                answer_for_eval=strip_citations_for_eval(course_text) if course_text else tutor.joined_text(segments),
                                sources=sources, raw_answer=raw_answer, context_ids=list(id_to_chunk), kept_chunks=kept,
                                dropped_chunks=list(dropped), usage=usage, segments=segments, course_text=course_text,
                                invalid_citations=count_invalid_citations(raw_answer, id_to_chunk))
    state = tutor.TutorState(language=language, topic=course or question, course=course).to_dict()
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", generation.answer, mode="tutor", sources=generation.sources, scope=scope_summary,
                                  course_text=generation.course_text, segments=generation.segments, policy=tutor.OVERVIEW,
                                  context=[_context_ref(c) for c in generation.kept_chunks], tutor_state=state)]
    timings["total_ms"] = _elapsed_ms(start)
    _log_answer(f"tutor ({tutor.OVERVIEW})", timings, candidates=0, passages=generation.kept_chunks, generation=generation)
    result = {
        "answer": generation.answer, "answer_for_eval": generation.answer_for_eval, "sources": generation.sources,
        "raw_contexts": [c["text"] for c in generation.kept_chunks],
        "dominant_doc_language": detect_dominant_language(generation.kept_chunks) if generation.kept_chunks else "unknown",
        "refused_by_gate": False, "refused": False, "unsourced": False, "message_ids": message_ids, "scope": scope_summary,
        "suggestions": [], "parts": None, "verdict": None, "policy": tutor.OVERVIEW, "segments": generation.segments,
        "tutor_state": state, "usage": generation.usage,
    }
    if with_trace:
        result["trace"] = {"plan": plan.to_dict(), "candidates": [], "final_chunks": [_chunk_ref(c) for c in generation.kept_chunks],
                           "raw_answer": generation.raw_answer, "context_ids": generation.context_ids, "timings_ms": timings,
                           "usage": generation.usage, "second_chance": None}
    return result


def _talk(question: str, thread_id: str, *, text: str, mode: str, previous_turn: Optional[dict],
          scope_summary, with_trace: bool, timings: dict, start: float) -> dict:
    """
    "Who are you?", "what can you do?", "how are you?", "thanks": the code
    answers (src/generation/identity.py), no search and no model call. In Tutor
    mode, the exercise in progress and its passages are carried over: the next
    message continues it.
    """
    language = question_language(question)
    state, context, policy = None, None, None
    if mode == "tutor":
        state = (previous_turn or {}).get("state") or tutor.TutorState(language=language).to_dict()
        context, policy = (previous_turn or {}).get("context"), tutor.IDENTITY
    message_ids = [append_message(thread_id, "human", question, mode=mode),
                   append_message(thread_id, "ai", text, mode=mode, scope=scope_summary, policy=policy,
                                  context=context, tutor_state=state)]
    timings["total_ms"] = _elapsed_ms(start)
    result = {
        "answer": text, "answer_for_eval": text, "sources": [], "raw_contexts": [],
        "dominant_doc_language": "unknown", "refused_by_gate": False, "refused": False, "unsourced": False,
        "message_ids": message_ids, "scope": scope_summary, "suggestions": [], "parts": None, "verdict": None,
        "policy": policy, "segments": None, "tutor_state": state, "usage": None,
    }
    if with_trace:
        result["trace"] = {"plan": QueryPlan(standalone_question=question, language=language).to_dict(),
                           "candidates": [], "final_chunks": [], "raw_answer": None, "timings": timings,
                           "usage": None}
    return result


def _tutor_memory(question: str, thread_id: str, *, plan, scope_summary, timings: dict, start: float) -> dict:
    """
    Tutor mode, "what do you know about me?": no model call past the planner;
    the answer points to the memory page, and the interface lists under it
    what is kept, as it is now.
    """
    text = tutor.memory_answer(plan.language, known=bool(learner_store.items() or student_memory.notes()))
    state = tutor.TutorState(language=plan.language).to_dict()
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", text, mode="tutor", scope=scope_summary, policy=tutor.MEMORY,
                                  tutor_state=state)]
    timings["total_ms"] = _elapsed_ms(start)
    return {
        "answer": text, "answer_for_eval": text, "sources": [], "raw_contexts": [],
        "dominant_doc_language": "unknown", "refused_by_gate": False, "refused": False, "unsourced": False,
        "message_ids": message_ids, "scope": scope_summary, "suggestions": [], "parts": None, "verdict": None,
        "policy": tutor.MEMORY, "segments": None, "tutor_state": state, "usage": None,
    }


async def _tutor_lookup(question: str, thread_id: str, *, plan, chunks: list, scoped: bool, has_passages: bool,
                        scope_summary, candidates, timings: dict, start: float, emit, with_trace: bool) -> dict:
    """
    Tutor mode, "is this in my course?": after the gate, a small JSON call
    says which passages answer the question; the answer is written by the
    code (yes with the pages, or no), without explanation. Nothing past the
    gate: no, without a model call.
    """
    from src.llm import client as llm
    ids, usage, raw, id_to_chunk = [], None, None, {}
    kept = filter_chunks(chunks)[0] if chunks else []
    if kept:
        emit({"type": "stage", "stage": "writing"})
        step = time.perf_counter()
        messages, id_to_chunk = tutor.build_lookup_messages(question, kept)
        completion = await llm.chat("tutor", messages, json_mode=True, temperature=0, reasoning_effort="low",
                                    max_tokens=PLANNER_MAX_TOKENS)
        raw, usage = completion.content, completion.usage
        ids = tutor.read_lookup(llm.parse_json_object(raw), id_to_chunk)
        timings["generation_ms"] = _elapsed_ms(step)
    verdict = tutor.lookup_verdict(bool(ids), scoped=scoped, has_passages=has_passages)
    answer, sources = resolve_citations(tutor.lookup_answer(verdict, plan.language, ids), id_to_chunk)
    state = tutor.TutorState(language=plan.language, topic=plan.standalone_question or question).to_dict()
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", answer, mode="tutor", sources=sources, scope=scope_summary,
                                  verdict=verdict, policy=tutor.LOOKUP, tutor_state=state)]
    result = {
        "answer": answer, "answer_for_eval": answer, "sources": sources,
        "raw_contexts": [c["text"] for c in kept],
        "dominant_doc_language": detect_dominant_language(kept) if kept else "unknown",
        "refused_by_gate": False, "refused": False, "unsourced": False, "message_ids": message_ids,
        "scope": scope_summary, "suggestions": [], "parts": None, "verdict": verdict, "policy": tutor.LOOKUP,
        "segments": None, "tutor_state": state, "usage": usage,
    }
    timings["total_ms"] = _elapsed_ms(start)
    _log_answer(f"tutor ({tutor.LOOKUP})", timings, candidates=len(candidates), passages=kept)
    if with_trace:
        result["trace"] = {"plan": plan.to_dict(), "candidates": [_chunk_ref(c) for c in candidates],
                           "final_chunks": [_chunk_ref(c) for c in kept], "raw_answer": raw,
                           "context_ids": list(id_to_chunk), "timings_ms": timings, "usage": usage,
                           "second_chance": None}
    return result


def reread_passages(context: list[dict], drive_ids) -> list[dict]:
    """The passages given to the model for an earlier answer, read again (gone or outside the scope: left out)."""
    from src.retrieval import qdrant_store
    return qdrant_store.get_chunks_by_uid([c["chunk_uid"] for c in context if c.get("chunk_uid")], drive_ids)


def _topic_of(previous, previous_turn: Optional[dict]) -> Optional[str]:
    """What the conversation is about: the last planned question (a button's label is not a topic)."""
    return (previous.topic if previous else None) or (previous_turn["question"] if previous_turn else None)


async def _move_passages(previous_turn: Optional[dict], drive_ids, search_again: Optional[str]) -> list[dict]:
    """
    Passages of a move that continues the last answer: that answer's, read
    again with the conversation's current scope. All gone: a new search on
    search_again (the question that answer replied to), when given.
    """
    context = previous_turn["context"] if previous_turn else []
    chunks = await asyncio.to_thread(reread_passages, context, drive_ids) if context else []
    if chunks or not context or not search_again:
        return chunks
    retrieval = await advanced_retrieve_async(search_again, k=TOP_K_RETRIEVAL, use_multi_query=False, use_hyde=False,
                                              history=None, drive_ids=drive_ids, tutor=True)
    if not retrieval.chunks:
        return []
    parts = await asyncio.to_thread(rank_parts, retrieval, TOP_K_RERANKED)
    return _interleave([part.chunks for part in parts if part.covered], TOP_K_RERANKED)


async def _tutor_move(question: str, thread_id: str, *, policy: str, state, previous, move: Optional[str],
                      chunks: list, history: list, plan, scope_summary, timings: dict, start: float, emit,
                      followed: bool, with_trace: bool, candidates: tuple = ()) -> dict:
    """
    Tutor mode, a pedagogical move (tutor.plan_move): no verdict (it is not
    an answer to a question about the course). The exercise's state is saved
    on the answer: the next message, or the next button, continues from it.
    """
    emit({"type": "stage", "stage": "writing"})
    step = time.perf_counter()
    locked = policy == tutor.HINT and tutor.solution_locked(previous, state)
    generation = await generate_move_answer(policy, state, question, chunks, history, move=move, locked=locked,
                                            on_text=_text_event(emit) if followed else None)
    timings["generation_ms"] = _elapsed_ms(step)
    if policy == tutor.CHECK:
        state = tutor.after_check(state, generation.result)
    message_ids = [append_message(thread_id, "human", question, mode="tutor"),
                   append_message(thread_id, "ai", generation.answer, mode="tutor", sources=generation.sources,
                                  scope=scope_summary, course_text=generation.course_text,
                                  segments=generation.segments, policy=policy,
                                  context=[_context_ref(c) for c in generation.kept_chunks],
                                  tutor_state=state.to_dict())]
    result = {
        "answer": generation.answer,
        "answer_for_eval": generation.answer_for_eval,
        "sources": generation.sources,
        "raw_contexts": [c["text"] for c in generation.kept_chunks],
        "dominant_doc_language": detect_dominant_language(generation.kept_chunks) if generation.kept_chunks
        else "unknown",
        "refused_by_gate": False,
        "refused": False,
        "unsourced": False,
        "message_ids": message_ids,
        "scope": scope_summary,
        "suggestions": [],
        "parts": None,
        "verdict": None,
        "policy": policy,
        "segments": generation.segments,
        "tutor_state": state.to_dict(),
        "usage": generation.usage,
    }
    timings["total_ms"] = _elapsed_ms(start)
    _log_answer(f"tutor ({policy})", timings, candidates=len(candidates), passages=generation.kept_chunks,
                generation=generation)
    if with_trace:
        result["trace"] = {"plan": plan.to_dict() if plan else None,
                           "candidates": [_chunk_ref(c) for c in candidates],
                           "final_chunks": [_chunk_ref(c) for c in generation.kept_chunks],
                           "raw_answer": generation.raw_answer, "context_ids": generation.context_ids,
                           "timings_ms": timings, "usage": generation.usage, "second_chance": None,
                           "move_result": generation.result}
    return result


def _elapsed_ms(since: float) -> int:
    return round((time.perf_counter() - since) * 1000)


def clear_memory(thread_id: str):
    """Erases the history of ONE thread (not of all the threads)."""
    from src.generation.conversation_store import clear_thread
    clear_thread(thread_id)
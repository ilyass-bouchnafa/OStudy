"""
src/retrieval/second_chance.py

Second chance before a refusal: the question may use other words than the
documents ("algorithmes de parcours" for a course that says "strategies
d'exploration"). The reranker is a small cross-encoder that does not link
the two, so the refusal gate refused questions the documents do answer
(measured 2026-12-03: best score -3.04 for the student's wording, +4.83 for
the course's wording, same pages).

Only when the gate is about to refuse, one short LLM call gets the question
and excerpts of the closest passages. It either rewrites the question with
the documents' own terms, or says the passages are about something else.
The caller then searches and reranks again with the rewritten question; the
gate decides on that new ranking, and the answer is still generated for the
user's own question.
"""

import logging
import re
from dataclasses import asdict, dataclass
from typing import Optional

from src.config import PLANNER_MAX_TOKENS
from src.llm import client as llm
from src.llm.client import parse_json_object

logger = logging.getLogger(__name__)

NEAR_PASSAGES = 5
EXCERPT_CHARS = 300

_SYSTEM = """You help a search engine over a student's course documents.
A question found no passage judged relevant, maybe because it uses other words than the documents.
You get the question and excerpts of the closest passages found.

- If the question asks about a subject these excerpts deal with, under other words (synonyms, the
  course's own terminology), rewrite it as ONE search question that uses the documents' terms. Keep
  exactly what is asked (every part of it) and the language of the question.
- If the excerpts are about another subject, or cannot contain what is asked, set "related" to false.
- Never answer the question. Never add a subject the question does not ask about.

Reply with JSON only: {"related": true or false, "question": "the rewritten question, or empty"}"""


@dataclass
class SecondChance:
    question: Optional[str] = None   # rewritten question; None: unrelated, unchanged or failed
    related: bool = False
    error: Optional[str] = None
    best_score: Optional[float] = None   # best rerank score of the new search
    used: bool = False                    # the new search passed the gate and was used

    def to_dict(self) -> dict:
        return asdict(self)


def _normalized(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def _excerpts(chunks: list[dict]) -> str:
    near = sorted(chunks, key=lambda c: c.get("rerank_score", float("-inf")), reverse=True)[:NEAR_PASSAGES]
    lines = []
    for i, chunk in enumerate(near, 1):
        meta = chunk.get("metadata", {})
        title = meta.get("section_title")
        head = f"{meta.get('source', 'document')}" + (f" — {title}" if title else "")
        text = " ".join(chunk["text"].split())[:EXCERPT_CHARS]
        lines.append(f"[{i}] {head}\n{text}")
    return "\n\n".join(lines)


async def reformulate(question: str, near_chunks: list[dict]) -> SecondChance:
    """Rewrite the question with the documents' terms, or say they are unrelated. Never raises."""
    if not near_chunks:
        return SecondChance()
    try:
        completion = await llm.chat(
            "planner",
            [{"role": "system", "content": _SYSTEM},
             {"role": "user", "content": f"Question: {question}\n\nClosest passages:\n{_excerpts(near_chunks)}"}],
            json_mode=True,
            reasoning_effort="low",
            max_tokens=PLANNER_MAX_TOKENS,
            temperature=0,
            max_retries=2,
        )
        data = parse_json_object(completion.content)
    except Exception as e:  # no second chance: the refusal stands
        logger.warning(f"second chance unavailable, refusal kept: {e}")
        return SecondChance(error=f"{type(e).__name__}: {e}")

    related = data.get("related") is True
    rewritten = data.get("question")
    rewritten = rewritten.strip() if isinstance(rewritten, str) else ""
    if not related or not rewritten or _normalized(rewritten) == _normalized(question):
        return SecondChance(related=related)
    return SecondChance(question=rewritten, related=True)

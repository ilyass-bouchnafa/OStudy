"""
src/retrieval/translate.py

Questions written in another language than the documents, translated for the
search. The lexical search (BM25) shares no word across languages and the
small multilingual embedding model is weaker from one language to another.

A/B of 2026-12-13 (search only, 11 Arabic and 11 Spanish questions on French
courses): right pages in the first 10 after reranking, 0.64 -> 0.82 (ar) and
0.61 -> 0.82 (es), with the question and its translation both searched, and
each passage keeping the better of its two reranking scores. Asked to the
planner as one more field, the translation was sometimes the question copied
as it was: it is a call of its own, made only when the languages differ.
"""

import logging
from typing import Optional

from src.config import PLANNER_MAX_TOKENS
from src.llm import client as llm
from src.llm.client import parse_json_object

logger = logging.getLogger(__name__)

# A per-minute limit is often hit when questions follow each other: the client waits and tries again
TRANSLATION_RETRIES = 5

LANGUAGE_NAMES = {"fr": "French", "en": "English", "es": "Spanish", "ar": "Arabic", "de": "German"}

_SYSTEM = ("You translate a student's questions into {language} for a search engine over course notes written in "
           "{language}. Keep technical terms, names and formulas. Reply with a JSON object only: "
           '{{"translations": [...]}}, one translation per question, in the same order.')


async def translate_for_search(questions: list[str], language: str) -> dict[str, str]:
    """{question: its translation}; {} on failure (the search then runs as before)."""
    if not questions or language not in LANGUAGE_NAMES:
        return {}
    numbered = "\n".join(f"{index}. {question}" for index, question in enumerate(questions, 1))
    try:
        completion = await llm.chat(
            "planner",
            [{"role": "system", "content": _SYSTEM.format(language=LANGUAGE_NAMES[language])},
             {"role": "user", "content": numbered}],
            json_mode=True, temperature=0, reasoning_effort="low", max_tokens=PLANNER_MAX_TOKENS,
            max_retries=TRANSLATION_RETRIES)
        translations = parse_json_object(completion.content).get("translations")
    except Exception as e:  # the search works without it
        # The type only: a provider's message names the account (organization id)
        logger.warning("translation for the search failed: %s", type(e).__name__)
        return {}
    if not isinstance(translations, list) or len(translations) != len(questions):
        return {}
    return {question: text.strip() for question, text in zip(questions, translations, strict=True)
            if isinstance(text, str) and text.strip() and _differs(text, question)}


def _differs(a: str, b: str) -> bool:
    return " ".join(a.lower().split()).strip(" ?¿!.") != " ".join(b.lower().split()).strip(" ?¿!.")


def other_language(asked: Optional[str], documents: Optional[str]) -> Optional[str]:
    """The documents' language, when the question is clearly in another one."""
    return documents if asked and documents and documents != asked else None

"""
src/generation/groq_llm.py

Appel du LLM de generation (modes RAG et Direct) par le SDK groq (TODO
3.10) : langchain-groq 0.2.0, anterieur a gpt-oss, ne transmettait pas
reasoning_effort.

Parametres du mode RAG mesures (A/B sur 28 questions multi-parties, de
suivi et sans reponse, 01/12/2026) ; temperature 0,1 + effort medium gardes :
  - effort low : -61 % de tokens de sortie (raisonnement 295 -> 24), mais
    2 faux refus (dont une question multi-parties) et faithfulness 0,92 -> 0,86 ;
  - temperature 1,0 (carte du modele) : 4 faux refus sur 17 (F1 du refus
    0,95 -> 0,80), sans gain de correction.
"""

from typing import Optional

from groq import AsyncGroq

from src.config import GROQ_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT, LLM_TEMPERATURE

_ROLES = {"system": "system", "human": "user", "ai": "assistant"}
_client = None


async def call_llm(messages: list, temperature: Optional[float] = None) -> tuple[str, dict]:
    """
    Messages langchain (system / human / ai) -> (texte, usage). L'usage
    compte les tokens de raisonnement, factures en sortie.
    """
    global _client
    if _client is None:
        _client = AsyncGroq(api_key=GROQ_API_KEY)
    response = await _client.chat.completions.create(
        model=LLM_MODEL, reasoning_effort=LLM_REASONING_EFFORT,
        temperature=LLM_TEMPERATURE if temperature is None else temperature,
        messages=[{"role": _ROLES[m.type], "content": m.content} for m in messages],
    )
    usage = response.usage
    details = getattr(usage, "completion_tokens_details", None)
    return response.choices[0].message.content or "", {
        "input_tokens": usage.prompt_tokens,
        "output_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
        "reasoning_tokens": getattr(details, "reasoning_tokens", None),
    }

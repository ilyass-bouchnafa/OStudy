"""
src/generation/llm_call.py

Appel du LLM de generation (modes RAG et Direct), par le client commun des
fournisseurs (src/llm/client.py) : le modele vient du role, "rag" ou "direct".

Parametres du mode RAG mesures (A/B sur 28 questions multi-parties, de
suivi et sans reponse, 01/12/2026, Groq gpt-oss-20b) ; temperature 0,1 +
effort medium gardes :
  - effort low : -61 % de tokens de sortie (raisonnement 295 -> 24), mais
    2 faux refus (dont une question multi-parties) et faithfulness 0,92 -> 0,86 ;
  - temperature 1,0 (carte du modele) : 4 faux refus sur 17 (F1 du refus
    0,95 -> 0,80), sans gain de correction.
L'effort de raisonnement n'est envoye qu'aux modeles qui le gerent.
"""

from typing import Callable, Optional

from src.config import ANSWER_MAX_TOKENS, LLM_REASONING_EFFORT, LLM_TEMPERATURE
from src import learner_store
from src.llm import client

_ROLES = {"system": "system", "human": "user", "ai": "assistant"}
# Roles whose answers adapt to the student (never the Course mode, "rag": its answers stay the same for all)
PROFILE_ROLES = ("tutor", "direct")


async def call_llm(messages: list, temperature: Optional[float] = None, role: str = "rag",
                   on_text: Optional[Callable[[str], None]] = None) -> tuple[str, dict]:
    """
    Messages langchain (system / human / ai) -> (texte, usage). L'usage
    compte les tokens de raisonnement, factures en sortie. on_text : la
    reponse est lue au fur et a mesure (texte complet jusque-la a chaque morceau).
    """
    payload = [{"role": _ROLES[m.type], "content": m.content} for m in messages]
    if role in PROFILE_ROLES:
        block = learner_store.profile_block()
        if block:
            payload.insert(1 if payload and payload[0]["role"] == "system" else 0,
                           {"role": "system", "content": block, client.NO_TRAINING_ONLY: True})
    options = {"temperature": LLM_TEMPERATURE if temperature is None else temperature,
               "reasoning_effort": LLM_REASONING_EFFORT, "max_tokens": ANSWER_MAX_TOKENS}
    completion = (await client.chat_stream(role, payload, on_text, **options) if on_text
                  else await client.chat(role, payload, **options))
    return completion.content, completion.usage

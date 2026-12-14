"""
src/generation/llm_call.py

Call of the generation LLM (RAG and Direct modes), through the common client of
the providers (src/llm/client.py): the model comes from the role, "rag" or
"direct".

Parameters of RAG mode, measured (A/B on 28 multipart, follow-up and
unanswerable questions, 2026-12-01, Groq gpt-oss-20b); temperature 0.1 +
medium effort kept:
  - low effort: -61% output tokens (reasoning 295 -> 24), but 2 false refusals
    (one on a multipart question) and faithfulness 0.92 -> 0.86;
  - temperature 1.0 (model card): 4 false refusals out of 17 (refusal F1
    0.95 -> 0.80), with no gain in correctness.
The reasoning effort is only sent to the models that support it.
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
    Langchain messages (system / human / ai) -> (text, usage). The usage counts
    the reasoning tokens, billed as output. on_text: the answer is read as it is
    written (the full text so far at each piece).
    """
    payload = [{"role": _ROLES[m.type], "content": m.content} for m in messages]
    if role in PROFILE_ROLES:
        block = learner_store.profile_block()
        if block:
            payload.insert(1 if payload and payload[0]["role"] == "system" else 0,
                           {"role": "system", "content": block, client.NO_TRAINING_ONLY: True})
        if wishes := learner_store.wishes_block():
            payload.append({"role": "system", "content": wishes, client.NO_TRAINING_ONLY: client.LAST})
    options = {"temperature": LLM_TEMPERATURE if temperature is None else temperature,
               "reasoning_effort": LLM_REASONING_EFFORT, "max_tokens": ANSWER_MAX_TOKENS}
    completion = (await client.chat_stream(role, payload, on_text, **options) if on_text
                  else await client.chat(role, payload, **options))
    return completion.content, completion.usage

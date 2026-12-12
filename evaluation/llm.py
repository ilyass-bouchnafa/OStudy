"""
evaluation/llm.py

LLM client of the evaluation tools (test set generation, judge): role "judge"
of the common client (src/llm/client.py), JSON output, configurable model
(JUDGE_LLM, "provider:model").

Groq free tier (measured on 2026-10-26): 8,000 tokens/minute and 1,000
requests/day PER model. The SDK retries the 429s following the retry-after
header; the number of attempts is raised to absorb the pauses.
"""

import threading

from src.llm import client as llm
from src.llm.client import parse_json_object

# "Strong" model that generates the test set and judges: different from the
# generator being evaluated (gpt-oss-20b), with its own quota. Known bias: same
# family as the generator (alternative: qwen/qwen3.8-27b).
EVAL_MODEL = str(llm.model_for("judge"))

_lock = threading.Lock()
usage = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}


def chat_json(system: str, user: str, reasoning_effort: str = "medium") -> dict:
    """One LLM call whose answer is a JSON object (parsed and returned)."""
    completion = llm.chat_sync(
        "judge",
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        json_mode=True,
        reasoning_effort=reasoning_effort,
        temperature=1.0,  # recommended by the model card of gpt-oss
        max_retries=10,
        timeout=180,
    )
    with _lock:
        usage["requests"] += 1
        usage["prompt_tokens"] += completion.usage["input_tokens"] or 0
        usage["completion_tokens"] += completion.usage["output_tokens"] or 0
    return parse_json_object(completion.content)

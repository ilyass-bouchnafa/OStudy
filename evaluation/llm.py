"""
evaluation/llm.py

Client LLM des outils d'evaluation (generation du jeu de test, juge).
Volontairement separe du pipeline : SDK groq direct, sortie JSON imposee,
modele configurable.

Palier gratuit Groq (mesure le 26/10/2026) : 8 000 tokens/minute et 1 000
requetes/jour PAR modele. Le SDK reessaie les 429 en respectant l'en-tete
retry-after ; on monte le nombre de tentatives pour absorber les pauses.
"""

import json
import os
import threading

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

# Modele "fort" pour generer le jeu de test et juger : different du
# generateur evalue (gpt-oss-20b), avec son propre quota. Biais connu :
# meme famille que le generateur (alternative : qwen/qwen3.8-27b).
EVAL_MODEL = os.getenv("EVAL_JUDGE_MODEL", "openai/gpt-oss-120b")

_client = None
_lock = threading.Lock()
usage = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}


def _get_client() -> Groq:
    global _client
    with _lock:
        if _client is None:
            _client = Groq(api_key=os.getenv("GROQ_API_KEY"), max_retries=10, timeout=180)
        return _client


def chat_json(system: str, user: str, model: str = EVAL_MODEL, reasoning_effort: str = "medium") -> dict:
    """Un appel LLM dont la reponse est un objet JSON (parse et retourne)."""
    response = _get_client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        reasoning_effort=reasoning_effort,
        temperature=1.0,  # recommandation de la carte du modele gpt-oss
    )
    with _lock:
        usage["requests"] += 1
        usage["prompt_tokens"] += response.usage.prompt_tokens
        usage["completion_tokens"] += response.usage.completion_tokens
    return json.loads(response.choices[0].message.content)

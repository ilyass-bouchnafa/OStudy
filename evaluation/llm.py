"""
evaluation/llm.py

Client LLM des outils d'evaluation (generation du jeu de test, juge) : role
"judge" du client commun (src/llm/client.py), sortie JSON, modele reglable
(JUDGE_LLM, "fournisseur:modele").

Palier gratuit Groq (mesure le 26/10/2026) : 8 000 tokens/minute et 1 000
requetes/jour PAR modele. Le SDK reessaie les 429 en respectant l'en-tete
retry-after ; on monte le nombre de tentatives pour absorber les pauses.
"""

import threading

from src.llm import client as llm
from src.llm.client import parse_json_object

# Modele "fort" pour generer le jeu de test et juger : different du
# generateur evalue (gpt-oss-20b), avec son propre quota. Biais connu :
# meme famille que le generateur (alternative : qwen/qwen3.8-27b).
EVAL_MODEL = str(llm.model_for("judge"))

_lock = threading.Lock()
usage = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}


def chat_json(system: str, user: str, reasoning_effort: str = "medium") -> dict:
    """Un appel LLM dont la reponse est un objet JSON (parse et retourne)."""
    completion = llm.chat_sync(
        "judge",
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        json_mode=True,
        reasoning_effort=reasoning_effort,
        temperature=1.0,  # recommandation de la carte du modele gpt-oss
        max_retries=10,
        timeout=180,
    )
    with _lock:
        usage["requests"] += 1
        usage["prompt_tokens"] += completion.usage["input_tokens"] or 0
        usage["completion_tokens"] += completion.usage["output_tokens"] or 0
    return parse_json_object(completion.content)

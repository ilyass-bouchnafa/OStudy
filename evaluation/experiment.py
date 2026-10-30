"""
evaluation/experiment.py

Une experience de retrieval = une collection Qdrant dediee + une evaluation.

    python -m evaluation.experiment c2_e5s EMBEDDING_MODEL=intfloat/multilingual-e5-small
    python -m evaluation.experiment c2_e5s_h EMBEDDING_MODEL=intfloat/multilingual-e5-small CONTEXTUAL_HEADER=1

1. QDRANT_COLLECTION=driverag_exp_<nom> + les reglages donnes (variables
   d'environnement lues par src/config.py) ;
2. indexation complete dans cette collection (si elle n'existe pas deja :
   jamais de suppression, l'index de production n'est pas touche) ;
3. evaluation --config retrieval (deterministe, sans LLM) dans le meme
   environnement ; les reglages sont enregistres dans le resultat.

Chaque etape tourne dans un processus separe : la configuration est lue a
l'import, elle doit etre fixee avant.
"""

import json
import os
import subprocess
import sys
import urllib.request

from src.config import QDRANT_URL

PREFIX = "driverag_exp_"


def _collection_exists(name: str) -> bool:
    with urllib.request.urlopen(f"{QDRANT_URL}/collections/{name}/exists", timeout=10) as response:
        return json.load(response)["result"]["exists"]


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    name, overrides = sys.argv[1], dict(arg.split("=", 1) for arg in sys.argv[2:])
    collection = PREFIX + name
    env = {**os.environ, **overrides, "QDRANT_COLLECTION": collection, "PYTHONIOENCODING": "utf-8"}
    print(f"Experience {name} : collection {collection}, reglages {overrides or '(defaut)'}")

    if _collection_exists(collection):
        print("Collection deja indexee : evaluation seule")
    else:
        code = subprocess.call([sys.executable, "-m", "src.ingestion.reindex"], env=env)
        if code:
            return code
    return subprocess.call([sys.executable, "-m", "evaluation.run", "--config", "retrieval"], env=env)


if __name__ == "__main__":
    sys.exit(main())

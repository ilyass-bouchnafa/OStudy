"""
evaluation/experiment.py

One retrieval experiment = a dedicated Qdrant collection + an evaluation.

    python -m evaluation.experiment c2_e5s EMBEDDING_MODEL=intfloat/multilingual-e5-small
    python -m evaluation.experiment c2_e5s_h EMBEDDING_MODEL=intfloat/multilingual-e5-small CONTEXTUAL_HEADER=1

1. QDRANT_COLLECTION=driverag_exp_<name> + the given settings (environment
   variables read by src/config.py);
2. full indexing in that collection (completed by an incremental sync if it
   already exists, for instance after an interruption: never any deletion, the
   production index is not touched);
3. evaluation --config retrieval (deterministic, without an LLM) in the same
   environment; the settings are saved in the result.

Each step runs in a separate process: the configuration is read at import time,
it has to be set before.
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
    print(f"Experiment {name}: collection {collection}, settings {overrides or '(default)'}")

    if _collection_exists(collection):
        # May be PARTIAL (interrupted indexing): incremental sync to complete it; the
        # registry of the collection knows which files are done. Evaluating an incomplete
        # index would give wrong figures.
        print("Existing collection: completed by an incremental sync")
        code = subprocess.call([sys.executable, "-c", _INCREMENTAL_SYNC], env=env)
    else:
        code = subprocess.call([sys.executable, "-m", "src.ingestion.reindex"], env=env)
    if code:
        return code
    return subprocess.call([sys.executable, "-m", "evaluation.run", "--config", "retrieval"], env=env)


_INCREMENTAL_SYNC = (
    "import sys; from src.ingestion.sync_manager import smart_sync; "
    "s = smart_sync(); print(s); sys.exit(1 if s['errors'] or s['already_running'] else 0)"
)


if __name__ == "__main__":
    sys.exit(main())

import os
from dotenv import load_dotenv

load_dotenv()

# ─── APIs ────────────────────────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GOOGLE_DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID")

# ─── Qdrant ──────────────────────────────────────────────
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
# Collections VERSIONNEES : un changement de chunking ou d'embedder cree une
# nouvelle collection (indexation complete) au lieu d'ecraser l'ancienne ;
# revenir en arriere = changer cette valeur. Historique :
#   driverag     chunker v1 + MiniLM (baseline de la phase 2)
#   driverag_v2  chunker v2 + multilingual-e5-small (adopte le 31/10/2026, TODO 3.1/3.2)
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "driverag_v2")
# Secondes. Le defaut du client (5 s) est trop court pour les ecritures
# lourdes sur Qdrant sous Docker Desktop / Windows (upsert de gros fichiers).
QDRANT_TIMEOUT = int(os.getenv("QDRANT_TIMEOUT", "60"))

# ─── Cache des telechargements Drive ─────────────────────
# Copie locale de chaque fichier, cle = (drive_id, modifiedTime) : une
# reindexation (changement de chunking, d'embedder...) ne retelecharge que
# les fichiers modifies. Vide = desactive.
DRIVE_CACHE_DIR = os.getenv("DRIVE_CACHE_DIR", "data/drive_cache")


# ─── Chunking ────────────────────────────────────────────
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200
# En-tete "dossier/fichier — section" ajoute au texte vu par l'embedding, BM25
# et le reranker (src/retrieval/document_text.py). Changer => reindexer.
CONTEXTUAL_HEADER = os.getenv("CONTEXTUAL_HEADER", "0") == "1"

# ─── BM25 (sparse) ───────────────────────────────────────
# Longueur moyenne d'un chunk en tokens, pour la normalisation BM25.
# Valeur fixe (mesuree : 64 tokens avec le chunker v1, 76,5 avec le v2) : une
# petite erreur ne casse rien, contrairement a un vocabulaire desynchronise.
# Garde a 64 : c'est la valeur avec laquelle la configuration adoptee a ete
# evaluee ; l'ajuster = nouvelle experience (reindexation des vecteurs sparse).
BM25_AVGDL = float(os.getenv("BM25_AVGDL", "64"))

# ─── LLM ─────────────────────────────────────────────────
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
# Prompt du mode RAG (src/generation/prompts.py) : v1 = historique, v2 = refonte
# TODO 3.7. Les deux coexistent le temps de les comparer sur le meme retrieval.
PROMPT_VERSION = os.getenv("PROMPT_VERSION", "v2")

# ─── Embeddings ──────────────────────────────────────────
# multilingual-e5-small : multilingue FR/EN/AR, 384 dimensions, fenetre de 512
# tokens (MiniLM, l'ancien modele, tronquait 42 a 50 % des chunks a 128 tokens).
# Mesure (TODO 3.2) : Recall@10 avant rerank 0,806 -> 0,894, MRR 0,592 -> 0,748.
# Changer de modele => nouvelle collection (la dimension est verifiee a l'ouverture).
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")

# ─── Reranking ───────────────────────────────────────────
# Cross-encoder multilingue entraine sur mMARCO, leger, gratuit
RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"

# ─── Retrieval ───────────────────────────────────────────────
# Candidats envoyes au reranker : son cout (CPU) est proportionnel a ce nombre.
TOP_K_RETRIEVAL = int(os.getenv("TOP_K_RETRIEVAL", "30"))
# Chunks gardes apres rerank (contexte du LLM)
TOP_K_RERANKED = int(os.getenv("TOP_K_RERANKED", "10"))

# ─── Multi-query ─────────────────────────────────────────
MULTI_QUERY_COUNT = 3  # Number of query reformulations

# ─── Refus decide par le code (TODO 3.6) ─────────────────
# Si le meilleur score du reranker est sous ce seuil, aucun passage n'est
# juge pertinent : refus localise SANS appel au LLM (plus fiable qu'une
# consigne de prompt, et gratuit). Valeur calibree par
# evaluation/calibrate_refusal.py sur les questions avec / sans reponse du
# jeu de test ; vide = porte desactivee (le prompt decide seul).
# Calibre le 31/10/2026 sur driverag_v2 + e5-small + reecriture, reranker
# mmarco-mMiniLMv2 : 82 % des questions sans reponse refusees, 0 faux refus
# (evaluation/runs/2026-10-31_0151_retrieval_rewrite.json). A recalibrer a
# chaque changement de reranker, d'embedder ou de chunking.
_REFUSAL = os.getenv("REFUSAL_THRESHOLD", "-2.25")
REFUSAL_THRESHOLD = float(_REFUSAL) if _REFUSAL else None

# ─── Supported file types ────────────────────────────────
SUPPORTED_MIME_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
    "text/markdown": "md",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    # Natifs Google : exportes en PDF par gdrive_loader (vrais numeros de page)
    "application/vnd.google-apps.document": "gdoc",
    "application/vnd.google-apps.presentation": "gslides",
}

# ─── LangSmith Tracing ───────────────────────────────────
os.environ["LANGCHAIN_TRACING_V2"] = os.getenv("LANGCHAIN_TRACING_V2", "false")
os.environ["LANGCHAIN_API_KEY"] = os.getenv("LANGCHAIN_API_KEY", "")
os.environ["LANGCHAIN_PROJECT"] = os.getenv("LANGCHAIN_PROJECT", "DriveRAG")
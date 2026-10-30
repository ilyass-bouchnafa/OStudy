import os
from dotenv import load_dotenv

load_dotenv()

# ─── APIs ────────────────────────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GOOGLE_DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID")

# ─── Qdrant ──────────────────────────────────────────────
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "driverag")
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
# Valeur fixe (mesuree : 64 tokens sur le corpus du 26/10/2026) : une petite
# erreur ne casse rien, contrairement a un vocabulaire desynchronise.
# A re-mesurer apres un changement de chunking (TODO 3.1).
BM25_AVGDL = float(os.getenv("BM25_AVGDL", "64"))

# ─── LLM ─────────────────────────────────────────────────
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")

# ─── Embeddings ──────────────────────────────────────────
# Multilingue FR/EN/AR, leger, CPU. Attention : fenetre de 128 tokens (voir TODO 3.2).
# Changer de modele => reindexer (la dimension est verifiee a l'ouverture de la collection).
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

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
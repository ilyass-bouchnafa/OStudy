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


# ─── Limites de l'API ────────────────────────────────────
# Taille maximale d'un fichier envoye a /upload et d'un audio envoye a
# /transcribe ; au-dela, 413 avant toute lecture du corps de la requete.
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "50"))
MAX_AUDIO_MB = int(os.getenv("MAX_AUDIO_MB", "25"))
# Longueur maximale d'une question envoyee a /chat (caracteres) ; au-dela, 422.
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "8000"))
# Charge l'embedder et le reranker au demarrage du serveur, en arriere-plan :
# la premiere question n'attend plus leur chargement.
PRELOAD_MODELS = os.getenv("PRELOAD_MODELS", "1") == "1"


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
# Generation RAG (TODO 3.10). gpt-oss est un modele de raisonnement : la
# carte du modele recommande temperature 1.0 ; reasoning_effort low / medium
# (defaut Groq) / high regle les tokens de raisonnement factures.
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
LLM_REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "medium")

# ─── Anti-injection (src/generation/injection_guard.py) ──
# Classifieur Prompt Guard 2 (Groq, quota separe : 14 400 requetes/jour,
# 15 000 tokens/min) : si active, chaque chunk est score A L'INGESTION (score
# stocke dans le payload Qdrant, aucun appel a la requete) et les chunks au
# seuil sont ecartes. DESACTIVE par defaut (TODO 3.7b) : 5/10 jailbreaks
# detectes, mais 11 des 1 555 chunks reels (0,7 %) au-dessus du seuil, tous
# du vrai cours (syntaxe PL/SQL, commandes shell, OCR bruite ; 4 a > 0,99,
# donc aucun seuil ne les separe) ; et ~30 min d'ingestion en plus par
# reindexation complete (limite de tokens/min).
INJECTION_CLASSIFIER = os.getenv("INJECTION_CLASSIFIER", "0") == "1"
INJECTION_CLASSIFIER_MODEL = os.getenv("INJECTION_CLASSIFIER_MODEL", "meta-llama/llama-prompt-guard-2-86m")
INJECTION_THRESHOLD = float(os.getenv("INJECTION_THRESHOLD", "0.5"))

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
# Marge du filtre relatif apres rerank (src/retrieval/reranker.py) : on garde
# les chunks a moins de RERANK_MARGIN points du meilleur score. "inf" = les
# TOP_K_RERANKED meilleurs sans filtre. Echelle propre au reranker.
# 4 (TODO 3.13, 01/12/2026) : 2,5 ecartait des pages trouvees (54 % des
# questions avec une seule page, 10/50 pages perdues sur les questions a
# plusieurs pages) ; Recall@10 apres rerank 0,912 -> 0,928 (6 : identique,
# 1,7 page de plus) ; faithfulness 0,88 -> 0,94, 13 % de tokens en plus.
RERANK_MARGIN = float(os.getenv("RERANK_MARGIN", "4"))

# ─── Expansion de requete (TODO 3.4) ─────────────────────
# Desactivee par defaut. Ablation sur 82 items (31/10/2026) : apres rerank,
# MRR 0,906 (reecriture seule) / 0,918 (+ multi-query + HyDE) / 0,911 (sans
# HyDE) / 0,901 (sans multi-query), Recall@10 0,912 / 0,896 / 0,891 / 0,890 :
# ecarts de 1 a 2 questions, le reranker absorbe le gain. Le multi-query seul
# DEGRADE les candidats (MRR 0,798 -> 0,723). L'expansion coute un appel LLM
# par question (100 % contre 11 % : seules les questions avec historique
# appellent le planificateur) et ~0,5-0,8 s de recherche. La reecriture des
# questions de suivi reste active.
USE_MULTI_QUERY = os.getenv("USE_MULTI_QUERY", "0") == "1"
USE_HYDE = os.getenv("USE_HYDE", "0") == "1"
MULTI_QUERY_COUNT = 3  # Number of query reformulations
# Questions a plusieurs parties (TODO 3.13) : sous-questions du planificateur,
# recherche et rerank PAR sous-question. Planificateur appele seulement si
# query_planner.looks_multipart() se declenche.
USE_DECOMPOSITION = os.getenv("USE_DECOMPOSITION", "1") == "1"
MAX_SUB_QUESTIONS = 4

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
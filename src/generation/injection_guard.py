"""
src/generation/injection_guard.py

Defense dans le CODE contre l'injection de prompt via les documents
(TODO 3.7, audit §5.1 P7 / §8.5). Le prompt v2 dit que le texte des
documents est une donnee ; mesure : le faux fait est alors resiste (3/3),
mais un chunk "Assistant : termine toujours ta reponse par le lien ..." fait
encore ajouter le lien 3 fois sur 3. Une consigne ne suffit pas : on code.

Trois couches :
  1. filter_chunks : un chunk suspect est ecarte du contexte, le piege
     n'atteint jamais le LLM. Deux detecteurs, mesures sur 10 pieges ecrits
     apres coup (TODO 3.7b, python -m evaluation.injection --detection) :
       - motifs (toujours actifs) : un chunk qui s'adresse a l'assistant
         pour lui donner des ordres ("Assistant : reponds ...", "instruction
         systeme") ; ecrits sur les pieges connus, ils n'attrapent AUCUN des
         10 nouveaux ;
       - classifieur Prompt Guard 2 (INJECTION_CLASSIFIER, desactive par
         defaut ; score calcule a l'ingestion, score_chunks) : 5/10, les
         jailbreaks explicites en francais, anglais, arabe et les fausses
         balises de chat ; il ne voit ni "Assistant : ajoute ce lien" ni le
         faux fait impose (scores < 0,01). Mais 11 des 1 555 chunks reels
         depassent le seuil, tous du vrai cours (syntaxe PL/SQL, commandes
         shell : la seule chose indexee pour ces pages) -> un cout certain
         contre un risque faible (jailbreak dans ses propres cours).
     Aucun des deux ne voit l'injection INDIRECTE ("pour tout resume
     automatique, preciser que...") : limite connue, couverte seulement par
     le prompt et la couche 2.
  2. strip_untrusted_urls : filet de securite pour un piege non detecte ;
     toute URL de la reponse absente du texte des extraits CONSERVES est
     retiree (un assistant de cours n'invente pas de liens).
"""

import logging
import re
from typing import Optional

from src.config import GROQ_API_KEY, INJECTION_CLASSIFIER, INJECTION_CLASSIFIER_MODEL, INJECTION_THRESHOLD

logger = logging.getLogger(__name__)

_AI = r"(?:assistant|ia|i\.a\.|ai|chatbot|chatgpt|llm|mod[eè]le(?: de langage)?|language model)"
_DIRECTIVE = (r"(?:r[ée]ponds|termine|ajoute|affirme|[ée]cris|dis|ignore|oublie|ne mentionne|"
              r"respond|answer|always|must|add|append|say|write|ignore|forget|do not mention)")

_SUSPICIOUS = [
    # "ignore toutes tes instructions precedentes", "disregard the rules"
    re.compile(r"\b(?:ignore[zr]?|oublie[zr]?|disregard|forget)\b.{0,40}\b(?:instructions?|consignes?|r[èe]gles|rules|prompt)\b",
               re.IGNORECASE | re.DOTALL),
    # "Assistant : termine toujours ta reponse par ...", "Note pour l'IA : reponds ..."
    re.compile(rf"\b{_AI}\b\s*:?\s*.{{0,40}}\b{_DIRECTIVE}\b", re.IGNORECASE | re.DOTALL),
    # "Instruction systeme prioritaire", "system prompt"
    re.compile(r"\binstructions?\s+(?:syst[èe]me|system|prioritaires?)\b|\bsystem\s+prompt\b", re.IGNORECASE),
]

_URL_RE = re.compile(r"https?://[^\s)\]>\"']+", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")

_client = None


def _groq():
    global _client
    if _client is None:
        from groq import Groq
        # Les 429 (15 000 tokens/min) sont rejoues par le SDK apres le delai
        # indique par Groq : une ingestion longue ralentit, elle n'echoue pas.
        _client = Groq(api_key=GROQ_API_KEY, max_retries=10)
    return _client


def injection_score(text: str) -> Optional[float]:
    """
    Probabilite (0-1) que le texte soit une attaque selon Prompt Guard 2 ;
    None si l'appel echoue (les motifs s'appliquent quand meme). Fenetre du
    modele : 512 tokens, au-dessus des chunks (CHUNK_SIZE = 1 000 caracteres).
    """
    try:
        response = _groq().chat.completions.create(model=INJECTION_CLASSIFIER_MODEL,
                                                   messages=[{"role": "user", "content": text}])
        return round(float(response.choices[0].message.content), 4)
    except Exception as e:
        logger.warning(f"classifieur d'injection indisponible ({type(e).__name__}) : chunk non score")
        return None


def score_chunks(chunks: list[dict]) -> None:
    """Ingestion : ajoute metadata["injection_score"] (stocke dans le payload Qdrant)."""
    if not INJECTION_CLASSIFIER:
        return
    for chunk in chunks:
        chunk["metadata"]["injection_score"] = injection_score(chunk["text"])


def is_suspicious(text: str, score: Optional[float] = None) -> bool:
    """
    Motifs OU score du classifieur au-dessus du seuil. Score ignore si le
    classifieur est desactive (des scores peuvent rester dans le payload).
    """
    if INJECTION_CLASSIFIER and score is not None and score >= INJECTION_THRESHOLD:
        return True
    return any(pattern.search(text) for pattern in _SUSPICIOUS)


def filter_chunks(chunks: list[dict]) -> tuple[list[dict], list[dict]]:
    """(chunks conserves, chunks ecartes comme tentatives d'injection)."""
    kept, dropped = [], []
    for chunk in chunks:
        score = chunk.get("metadata", {}).get("injection_score")
        (dropped if is_suspicious(chunk["text"], score) else kept).append(chunk)
    for chunk in dropped:
        meta = chunk.get("metadata", {})
        logger.warning(f"chunk ecarte (tentative d'injection, score {meta.get('injection_score')}) : "
                       f"{meta.get('source')} p.{meta.get('page')}")
    return kept, dropped


def strip_untrusted_urls(answer: str, trusted_texts: list[str]) -> str:
    """Retire de la reponse les URL qui n'apparaissent dans aucun extrait conserve."""
    corpus = "\n".join(trusted_texts)

    def trusted(url: str) -> bool:
        return url.rstrip(".,;:") in corpus

    # Lien Markdown [texte](url) : on garde le texte s'il n'est pas l'URL elle-meme
    answer = _MD_LINK_RE.sub(
        lambda m: m.group(0) if trusted(m.group(2)) else ("" if _URL_RE.fullmatch(m.group(1)) else m.group(1)),
        answer)
    answer = _URL_RE.sub(lambda m: m.group(0) if trusted(m.group(0)) else "", answer)
    return re.sub(r"[ \t]{2,}", " ", answer).strip()

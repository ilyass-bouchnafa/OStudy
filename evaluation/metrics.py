"""
evaluation/metrics.py

Metriques deterministes (sans LLM juge) de l'evaluation. Fonctions pures :
memes entrees -> memes sorties, donc comparables d'une execution a l'autre.

Retrieval, au niveau PAGE (drive_id, page) :
    Les etiquettes du jeu de test designent des pages, pas des chunks : le
    chunking change d'une experience a l'autre, les pages non.
    Une liste classee de chunks est d'abord ramenee a une liste classee de
    pages distinctes (premiere occurrence = rang de la page).

    recall@k  : part des pages pertinentes presentes dans les k premieres
    hit@k     : 1 si au moins une page pertinente est dans les k premieres
    MRR       : 1 / rang de la premiere page pertinente (0 si absente)
    nDCG@k    : gain cumule actualise, pertinence binaire, normalise

Refus : sur les questions sans reponse (unanswerable), refuser est correct ;
sur les autres, c'est un faux refus.

Citations (sur la reponse BRUTE du LLM, avant resolution des [Cx]) :
    invalid_rate      : citations vers un id absent du contexte fourni
    uncited_rate      : phrases factuelles sans aucune citation
    cited_relevant    : citations pointant vers une page etiquetee pertinente
"""

import math
import re
from typing import Iterable, Optional

Page = tuple[str, int]


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

def ranked_pages(chunks: Iterable[dict]) -> list[Page]:
    """Pages distinctes dans l'ordre de leur premiere apparition."""
    seen, pages = set(), []
    for chunk in chunks:
        page = (chunk["drive_id"], int(chunk["page"]))
        if page not in seen:
            seen.add(page)
            pages.append(page)
    return pages


def recall_at_k(ranked: list[Page], relevant: set[Page], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant)


def hit_at_k(ranked: list[Page], relevant: set[Page], k: int) -> float:
    return 1.0 if set(ranked[:k]) & relevant else 0.0


def reciprocal_rank(ranked: list[Page], relevant: set[Page]) -> float:
    for rank, page in enumerate(ranked, start=1):
        if page in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: list[Page], relevant: set[Page], k: int) -> float:
    dcg = sum(1.0 / math.log2(rank + 1) for rank, page in enumerate(ranked[:k], start=1) if page in relevant)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal


def retrieval_scores(chunks: list[dict], relevant: Iterable[dict], ks=(1, 3, 5, 10)) -> dict:
    """Toutes les metriques de retrieval pour une question (relevant non vide)."""
    rel = {(r["drive_id"], int(r["page"])) for r in relevant}
    pages = ranked_pages(chunks)
    scores = {f"recall@{k}": recall_at_k(pages, rel, k) for k in ks}
    scores.update({f"hit@{k}": hit_at_k(pages, rel, k) for k in ks})
    scores["mrr"] = reciprocal_rank(pages, rel)
    scores["ndcg@10"] = ndcg_at_k(pages, rel, 10)
    return scores


# ---------------------------------------------------------------------------
# Refus
# ---------------------------------------------------------------------------

# Phrase imposee par le prompt actuel, marqueur prevu par le prompt v2, equivalents
# FR, et message du pipeline quand l'index est vide.
REFUSAL_MARKERS = (
    "i cannot find this information",
    "no_answer",
    "je ne trouve pas cette information",
    "لا أجد هذه المعلومة",
    "no encuentro esta información",
    "aucun document indexe trouve",
)


def is_refusal(answer: str) -> bool:
    normalized = " ".join(answer.lower().split())
    return any(marker in normalized for marker in REFUSAL_MARKERS)


def refusal_scores(items: list[dict]) -> dict:
    """
    items : [{"answerable": bool, "refused": bool}, ...]
    precision : parmi les refus, part justifiee (question sans reponse)
    recall    : parmi les questions sans reponse, part refusee
    false_refusal_rate : parmi les questions avec reponse, part refusee
    """
    refused = [i for i in items if i["refused"]]
    unanswerable = [i for i in items if not i["answerable"]]
    answerable = [i for i in items if i["answerable"]]
    correct = sum(1 for i in refused if not i["answerable"])
    precision = correct / len(refused) if refused else None
    recall = correct / len(unanswerable) if unanswerable else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    return {
        "refusal_precision": precision,
        "refusal_recall": recall,
        "refusal_f1": f1,
        "false_refusal_rate": (sum(1 for i in answerable if i["refused"]) / len(answerable)) if answerable else None,
    }


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------

# Memes formes que src/generation/citation_guard.py, espaces comprises ("[ C4 ]")
_CITATION_GROUP_RE = re.compile(r"\[\s*(C\d+(?:\s*[,;]\s*C\d+)*)\s*\]")
# Citation brute [C1] / [C1, C3] OU deja resolue [Fichier.pdf, Page 12]
_ANY_CITATION = r"\[(?:\s*C\d+(?:\s*[,;]\s*C\d+)*\s*|[^\[\]]+?,\s*(?:Page|Slide)\s*\d+)\]"
_ANY_CITATION_RE = re.compile(_ANY_CITATION)
# Citations placees APRES la ponctuation ("... individus. [C2]") : on les
# recolle avant le point, sinon le decoupage les detache de leur phrase.
_TRAILING_CITATIONS_RE = re.compile(r"([.!?])((?:\s*" + _ANY_CITATION + r")+)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def cited_ids(raw_answer: str) -> list[str]:
    """Ids cites, y compris dans les formes groupees [C1, C3] (dans l'ordre, doublons compris)."""
    ids = []
    for group in _CITATION_GROUP_RE.findall(raw_answer):
        ids.extend(part.strip() for part in re.split(r"[,;]", group))
    return ids


def factual_sentences(raw_answer: str) -> list[str]:
    """
    Phrases a sourcer : une ligne de liste ou une phrase de paragraphe. On
    ignore titres Markdown, lignes d'introduction finissant par ':' et
    fragments trop courts pour porter un fait. Approximation assumee.
    """
    sentences = []
    for line in raw_answer.splitlines():
        line = line.strip().lstrip("-*0123456789.) ").strip()
        if not line or line.startswith("#") or line.endswith(":"):
            continue
        line = _TRAILING_CITATIONS_RE.sub(lambda mt: f"{mt.group(2)}{mt.group(1)}", line)
        sentences.extend(s for s in _SENTENCE_SPLIT_RE.split(line) if len(s) >= 20)
    return sentences


def uncited_rate(answer: str) -> Optional[float]:
    """
    Part des phrases factuelles sans citation, sur une reponse brute ([Cx])
    ou resolue ([Fichier, Page X]). Une citation unique en fin de reponse,
    sur sa propre ligne, ne couvre PAS les phrases precedentes : le prompt
    exige une citation apres chaque affirmation.
    """
    sentences = factual_sentences(answer)
    if not sentences:
        return None
    return sum(1 for s in sentences if not _ANY_CITATION_RE.search(s)) / len(sentences)


def citation_scores(raw_answer: str, context_ids: list[str],
                    id_to_page: Optional[dict] = None, relevant: Iterable[dict] = ()) -> dict:
    """
    id_to_page : {"C1": (drive_id, page), ...} pour mesurer cited_relevant.
    Les cles valent None quand elles ne sont pas definies (aucune citation...).
    """
    ids = cited_ids(raw_answer)
    valid = [i for i in ids if i in set(context_ids)]
    rel = {(r["drive_id"], int(r["page"])) for r in relevant}

    cited_relevant = None
    if id_to_page and rel and valid:
        cited_relevant = sum(1 for i in valid if id_to_page.get(i) in rel) / len(valid)

    return {
        "n_citations": len(ids),
        "invalid_rate": (len(ids) - len(valid)) / len(ids) if ids else None,
        "uncited_rate": uncited_rate(raw_answer),
        "cited_relevant": cited_relevant,
    }


# ---------------------------------------------------------------------------
# Agregation
# ---------------------------------------------------------------------------

def mean(values: Iterable[Optional[float]]) -> Optional[float]:
    """Moyenne en ignorant les None (metrique non definie pour un item)."""
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def percentile(values: Iterable[float], q: float) -> Optional[float]:
    """Percentile par rang le plus proche (q entre 0 et 100)."""
    ordered = sorted(values)
    if not ordered:
        return None
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]

"""
evaluation/metrics.py

Deterministic metrics (without an LLM judge) of the evaluation. Pure functions:
same inputs -> same outputs, so that runs can be compared.

Retrieval, at PAGE level (drive_id, page):
    The labels of the test set designate pages, not chunks: the chunking changes
    from one experiment to the next, the pages do not.
    A ranked list of chunks is first reduced to a ranked list of distinct pages
    (first occurrence = rank of the page).

    recall@k  : share of the relevant pages present in the first k
    hit@k     : 1 if at least one relevant page is in the first k
    MRR       : 1 / rank of the first relevant page (0 if absent)
    nDCG@k    : discounted cumulative gain, binary relevance, normalized

Refusal: on unanswerable questions, refusing is right; on the others, it is a
false refusal.

Citations (on the RAW answer of the LLM, before the [Cx] are resolved):
    invalid_rate      : citations of an id absent from the given context
    uncited_rate      : factual sentences without any citation
    cited_relevant    : citations pointing to a page labelled relevant
"""

import math
import re
from typing import Iterable, Optional

Page = tuple[str, int]


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

def ranked_pages(chunks: Iterable[dict]) -> list[Page]:
    """Distinct pages, in the order of their first appearance."""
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
    """All the retrieval metrics of a question (relevant not empty)."""
    rel = {(r["drive_id"], int(r["page"])) for r in relevant}
    pages = ranked_pages(chunks)
    scores = {f"recall@{k}": recall_at_k(pages, rel, k) for k in ks}
    scores.update({f"hit@{k}": hit_at_k(pages, rel, k) for k in ks})
    scores["mrr"] = reciprocal_rank(pages, rel)
    scores["ndcg@10"] = ndcg_at_k(pages, rel, 10)
    return scores


# ---------------------------------------------------------------------------
# Refusal
# ---------------------------------------------------------------------------

# Sentence imposed by the first prompt, marker of the current one, French
# equivalents, and message of the pipeline when the index is empty.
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
    items: [{"answerable": bool, "refused": bool}, ...]
    precision: among the refusals, justified share (unanswerable question)
    recall: among the unanswerable questions, share refused
    false_refusal_rate: among the answerable questions, share refused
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

# Same forms as src/generation/citation_guard.py, spaces included ("[ C4 ]")
_CITATION_GROUP_RE = re.compile(r"[\[【]\s*(C\d+(?:\s*[,;]\s*C\d+)*)\s*(?:†[^\[\]【】]*)?[\]】]")
# Raw citation [C1] / [C1, C3] OR already resolved [File.pdf, Page 12]
_ANY_CITATION = r"[\[【](?:\s*C\d+(?:\s*[,;]\s*C\d+)*\s*(?:†[^\[\]【】]*)?|[^\[\]]+?,\s*(?:Page|Slide)\s*\d+)[\]】]"
_ANY_CITATION_RE = re.compile(_ANY_CITATION)
# Citations placed AFTER the punctuation ("... individus. [C2]"): moved back
# before the full stop, otherwise the split detaches them from their sentence.
_TRAILING_CITATIONS_RE = re.compile(r"([.!?])((?:\s*" + _ANY_CITATION + r")+)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def cited_ids(raw_answer: str) -> list[str]:
    """Ids cited, including in grouped forms [C1, C3] (in order, duplicates included)."""
    ids = []
    for group in _CITATION_GROUP_RE.findall(raw_answer):
        ids.extend(part.strip() for part in re.split(r"[,;]", group))
    return ids


def factual_sentences(raw_answer: str) -> list[str]:
    """
    Sentences that need a source: a list line or a sentence of a paragraph.
    Markdown titles, introduction lines ending with ':' and fragments too short to
    carry a fact are ignored. An accepted approximation.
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
    Share of the factual sentences without a citation, on a raw answer ([Cx]) or
    a resolved one ([File, Page X]). A single citation at the end of the answer,
    on its own line, does NOT cover the previous sentences: the prompt requires a
    citation after each statement.
    """
    sentences = factual_sentences(answer)
    if not sentences:
        return None
    return sum(1 for s in sentences if not _ANY_CITATION_RE.search(s)) / len(sentences)


def citation_scores(raw_answer: str, context_ids: list[str],
                    id_to_page: Optional[dict] = None, relevant: Iterable[dict] = ()) -> dict:
    """
    id_to_page: {"C1": (drive_id, page), ...}, to measure cited_relevant.
    The keys are None when they are not defined (no citation...).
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
# Aggregation
# ---------------------------------------------------------------------------

def mean(values: Iterable[Optional[float]]) -> Optional[float]:
    """Mean ignoring the None values (metric not defined for an item)."""
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def percentile(values: Iterable[float], q: float) -> Optional[float]:
    """Nearest-rank percentile (q between 0 and 100)."""
    ordered = sorted(values)
    if not ordered:
        return None
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]

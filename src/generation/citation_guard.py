"""
src/generation/citation_guard.py

Problem solved: "the LLM cites pages or files that match neither reality nor
the chunk actually put in the context".

Principle (citations forced by ID, not checked afterwards):
-----------------------------------------------------------
Instead of letting the LLM write "[FileName.pdf, Page 12]" freely and hoping it
invents nothing, EACH chunk is given with a short explicit identifier ([C1],
[C2], ...) and the LLM must cite these identifiers only. It can no longer
hallucinate a file name or a page: it only points to a label it was given, from
a closed, finite, verifiable list.

After the generation comes a consistency check (a safety net, not the main
mechanism): every [Cx] in the answer must exist among the chunks of the
context. If the LLM invents a [C99] (rare but possible), it is removed from the
answer rather than left as a false reference.
"""

import re
from typing import List, Dict, Tuple

# A citation [C1] or a group [C1, C3] / [C1; C3] (frequent with LLMs), spaces
# allowed inside the brackets: gpt-oss sometimes writes "[ C4 ]", which was
# shown raw to the user. gpt-oss-120b also writes its own brackets, "【C1】" or
# "【C1†L3-5】": not read, a sourced answer was marked "Unsourced".
_CITATION_RE = re.compile(r"[\[【]\s*(C\d+(?:\s*[,;]\s*C\d+)*)\s*(?:†[^\[\]【】]*)?[\]】]")
# Length of the passage returned with each source (highlighted in the viewer)
EXCERPT_CHARS = 1500


# Identifier written in plain text after a word like "document" or "Source:"
# ("(extraits du document C1)", "*Source : C1, C2*"): about 1 answer out of 18
# in the evaluations of 2026-12-01, shown as it is to the user. The word before
# it is required: "C1" alone can be a name from the course (a capacitor).
_BARE_ID_RE = re.compile(
    r"\b(documents?|extraits?|sources?|passages?|excerpts?)(\s*:?\s*)"
    r"(C\d+(?:\s*(?:,|;|&|et|and)\s*C\d+)*)\b", re.IGNORECASE)


# Identifiers alone at the end of a sentence or between parentheses ("...de priorité. C3; C7",
# "(C3; C7)"): 1 tutor answer of 10 on the mixed questions, read as uncited
_LOOSE_IDS_RE = re.compile(r"(?<=[.!?:;)\]])([ \t]*)(C\d+(?:\s*[,;&]\s*C\d+)*)(?=[ \t]*(?:\n|$))|"
                           r"\((C\d+(?:\s*[,;&]\s*C\d+)*)\)")


# "[C11-C15]", "(C11-C15)", "(C12 suite)"
_RANGE_RE = re.compile(r"[\[(]C(\d+)(?:\s*[-–à]\s*C?(\d+)|\s+(?:suite|cont\w*|page \d+))[\])]")

# The excerpt as the subject of the sentence ("**C2** et **C4** indiquent que…"): a verb of telling is required,
# a capacitor C1 "stores" but does not "say"
_ID = r"(?:\*\*)?C\d+(?:\*\*)?"
_TELLING_IDS_RE = re.compile(
    rf"(?<![\w\[])({_ID}(?:\s*(?:,|;|&|et|and|y)\s*{_ID})*)(?=\s+(?:indiqu|pr[ée]cis|mentionn|expliqu|dit\b|disent\b|montr|d[ée]cri|"
    r"d[ée]fini|says?\b|states?\b|mentions?\b|explains?\b|describes?\b|shows?\b|indica|explica|menciona|dice))", re.IGNORECASE)


# Any other run of ids in a sentence ("Exercices 1 de C11, C14, C15", "l'algorithme C4 et C5"); what is
# already between brackets is read first, and left as it is
_PLAIN_IDS_RE = re.compile(rf"[\[【][^\[\]【】\n]*[\]】]|(?<![\w.])({_ID}(?:\s*(?:,|;|&|\bet\b|\band\b|\by\b)\s*{_ID})*)(?![\w]|\.\w)")


def _not_in_the_course(known: dict) -> set[str]:
    """The ids no excerpt uses as a word: they can only name an excerpt (a C1 read in a passage may be a capacitor)."""
    texts = [chunk.get("text") for chunk in known.values()]
    if not all(texts):
        return set()
    return set(known) - set(re.findall(r"\bC\d+\b", " ".join(texts)))


def bracket_bare_ids(answer: str, known=None) -> str:
    """
    Puts the identifiers cited in plain text between brackets, so that they are
    resolved like the others. known: the excerpt ids given to the model; ids
    alone at the end of a sentence or between parentheses are bracketed only
    when all of them are known ("C1" can also be a capacitor of the course).
    """
    def _bracket(match: re.Match) -> str:
        ids = re.findall(r"C\d+", match.group(3))
        return match.group(1) + match.group(2) + "".join(f"[{cid}]" for cid in ids)

    def _loose(match: re.Match) -> str:
        ids = re.findall(r"C\d+", match.group(2) or match.group(3))
        if not all(cid in known for cid in ids):
            return match.group(0)
        return (match.group(1) or "") + "".join(f"[{cid}]" for cid in ids)

    answer = _BARE_ID_RE.sub(_bracket, answer)
    if not known:
        return answer

    def _range(match: re.Match) -> str:
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        ids = [f"C{n}" for n in range(first, last + 1)]
        return "".join(f"[{cid}]" for cid in ids) if 0 < len(ids) <= 10 and all(cid in known for cid in ids) else match.group(0)

    def _telling(match: re.Match) -> str:
        ids = re.findall(r"C\d+", match.group(1))
        return "".join(f"[{cid}]" for cid in ids) if all(cid in known for cid in ids) else match.group(0)

    answer = _TELLING_IDS_RE.sub(_telling, _LOOSE_IDS_RE.sub(_loose, _RANGE_RE.sub(_range, answer)))
    only_ids = _not_in_the_course(known)

    def _plain_run(match: re.Match) -> str:
        ids = re.findall(r"C\d+", match.group(1) or "")
        return "".join(f"[{cid}]" for cid in ids) if ids and only_ids.issuperset(ids) else match.group(0)

    return _PLAIN_IDS_RE.sub(_plain_run, answer)


def _attr(value) -> str:
    return str(value).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def build_context_with_ids(chunks: List[dict]) -> Tuple[str, Dict[str, dict]]:
    """
    Builds the text context sent to the LLM, with a short identifier C1, C2, ...
    per chunk, and returns the id -> metadata table used to resolve the
    citations after the generation.

    Format: <document id="C1" source="..." page="12">text</document>.
    A closing </document> tag found in the text of a file is neutralized: a
    document must not be able to "leave" its block.

    Returns
    -------
    (context_str, id_to_chunk):
        context_str: text ready to be put in the prompt
        id_to_chunk: {"C1": chunk_dict, "C2": chunk_dict, ...}
    """
    parts = []
    id_to_chunk: Dict[str, dict] = {}

    for i, chunk in enumerate(chunks, start=1):
        cid = f"C{i}"
        id_to_chunk[cid] = chunk
        meta = chunk["metadata"]
        section = f' section="{_attr(meta["section_title"])}"' if meta.get("section_title") else ""
        text = re.sub(r"</\s*document", "</ document", chunk["text"], flags=re.IGNORECASE)
        parts.append(f'<document id="{cid}" source="{_attr(meta["source"])}" page="{_attr(meta["page"])}"'
                     f"{section}>\n{text}\n</document>")

    return "\n".join(parts), id_to_chunk


def _reference(meta: dict) -> str:
    """'[Cours.pdf, Page 12]' or, for a presentation, '[Deck.pptx, Slide 3]'."""
    unit = "Slide" if meta.get("file_format") in ("pptx", "gslides") else "Page"
    return f"[{meta['source']}, {unit} {meta['page']}]"


def count_invalid_citations(answer: str, id_to_chunk: Dict[str, dict]) -> int:
    """[Cx] of the model that match no excerpt it was given (removed from the answer, counted in the logs)."""
    return sum(1 for match in _CITATION_RE.finditer(answer)
               for cid in re.split(r"[,;]", match.group(1)) if cid.strip() not in id_to_chunk)


def valid_citation_ids(text: str, id_to_chunk: Dict[str, dict]) -> List[str]:
    """Ids cited in the text that match an excerpt given to the model (in order, without repeats)."""
    ids = []
    for match in _CITATION_RE.finditer(text):
        for cid in (part.strip() for part in re.split(r"[,;]", match.group(1))):
            if cid in id_to_chunk and cid not in ids:
                ids.append(cid)
    return ids


def remove_citation_ids(text: str) -> str:
    """[Cx] removed (a general explanation never cites the course); punctuation and line breaks kept."""
    clean = _CX_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", clean)


def resolve_citations(answer: str, id_to_chunk: Dict[str, dict]) -> Tuple[str, List[dict]]:
    """
    Post-processes the LLM's answer:
      1. Removes the citations [Cx] that match NO chunk of the context
         (hallucinated ID -> safety net).
      2. Replaces each valid [Cx] with its readable reference
         [FileName, Page X].
      3. Builds the structured list of the sources actually cited (for the
         interface, distinct from "all the retrieved chunks": only the sources
         EFFECTIVELY cited in the text appear).

    Returns
    -------
    (clean_answer, cited_sources)
    """
    cited_sources = []
    seen_ids = set()

    def _replace(match: re.Match) -> str:
        references = []
        for cid in (part.strip() for part in re.split(r"[,;]", match.group(1))):
            chunk = id_to_chunk.get(cid)
            if chunk is None:
                # The LLM cited an identifier that is not in the context: silently removed
                # rather than showing a false reference to the user.
                continue

            meta = chunk["metadata"]
            if cid not in seen_ids:
                seen_ids.add(cid)
                cited_sources.append({
                    "file": meta["source"],
                    "drive_id": meta.get("drive_id"),   # link to the file in the interface
                    "chunk_uid": meta.get("chunk_uid"),   # the passage itself (events of the student, D18)
                    "path": meta.get("drive_path", meta["source"]),
                    "page": meta["page"],
                    "section_title": meta.get("section_title"),
                    "total_pages": meta.get("total_pages", "?"),
                    "format": meta.get("file_format", "?"),
                    "score": round(chunk.get("rerank_score", chunk.get("score", 0)), 3),
                    # Passage to highlight in the PDF viewer
                    "excerpt": chunk["text"][:EXCERPT_CHARS],
                    # Read by OCR: the page has no text to highlight
                    "ocr": bool(meta.get("ocr")),
                })
            reference = _reference(meta)
            if reference not in references:
                references.append(reference)
        return "".join(references)

    clean_answer = _CITATION_RE.sub(_replace, answer)
    # [C1][C2] from the same page gave "[Cours, Page 3][Cours, Page 3]"
    clean_answer = re.sub(r"(\[[^\[\]]+?, (?:Page|Slide) \d+\])(?:\s*\1)+", r"\1", clean_answer)
    # Cleans the double spaces left by a removed citation
    clean_answer = re.sub(r"[ \t]{2,}", " ", clean_answer).strip()

    return clean_answer, cited_sources


def detect_dominant_language(chunks: List[dict]) -> str:
    """
    Light heuristic estimating the dominant language of the retrieved chunks
    (to decide the language of the answer when the question and the documents do
    not share one, see llm_chain.py for the full rule).

    No real language detection (costly, heavy dependency): counting frequent
    function words, FR against EN, is enough to tell the two dominant cases of an
    academic corpus apart.
    """
    fr_markers = {"le", "la", "les", "de", "des", "et", "est", "une", "un", "dans", "pour", "que"}
    en_markers = {"the", "is", "are", "and", "of", "in", "for", "to", "this", "that"}

    fr_score, en_score = 0, 0
    for chunk in chunks[:5]:  # a sample is enough, no need for the whole context
        words = chunk["text"].lower().split()
        fr_score += sum(1 for w in words if w in fr_markers)
        en_score += sum(1 for w in words if w in en_markers)

    if fr_score == 0 and en_score == 0:
        return "unknown"
    return "fr" if fr_score >= en_score else "en"


_CITATION_LABEL_RE = re.compile(r"\[([^\]]+),\s*(?:Page|Slide)\s*\d+\]")

def strip_citations_for_eval(answer: str) -> str:
    """Removes the tags [File, Page X] for the evaluation."""
    clean = _CITATION_LABEL_RE.sub("", answer)
    return re.sub(r"[ \t]{2,}", " ", clean).strip()

_CX_RE = re.compile(r"\s*" + _CITATION_RE.pattern)

def strip_cx_for_eval(raw_answer: str) -> str:
    """
    Removes the [Cx] from the LLM's raw answer (before resolve_citations).
    Keeps the punctuation: "[C1]." becomes "." and not " ."
    Only used by the evaluation, never by the interface.
    """
    clean = _CX_RE.sub("", raw_answer)
    return re.sub(r"[ \t]{2,}", " ", clean).strip()

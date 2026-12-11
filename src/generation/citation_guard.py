"""
src/generation/citation_guard.py

Corrige le probleme : "le LLM cite des pages/fichiers qui ne correspondent
pas a la realite ni au chunk reellement injecte dans le contexte".

Principe (citations forcees par ID, pas verification a posteriori) :
------------------------------------------------------------------------
Au lieu de laisser le LLM ecrire librement "[NomFichier.pdf, Page 12]" et
esperer qu'il invente pas, on lui donne CHAQUE chunk avec un identifiant
court et explicite (ex: [C1], [C2], ...) et on lui IMPOSE de citer
exclusivement ces identifiants. Le LLM ne peut plus halluciner un nom de
fichier ou une page : il ne fait que pointer vers une etiquette qu'on lui
a fournie, fermee, finie, verifiable.

Apres generation, on fait un controle de coherence (filet de securite,
pas le mecanisme principal) : on extrait tous les [Cx] presents dans la
reponse et on verifie qu'ils existent bien parmi les chunks injectes. Si
le LLM invente un [C99] qui n'existe pas (rare mais possible), on le
retire de la reponse plutot que de laisser une fausse reference.
"""

import re
from typing import List, Dict, Tuple

# Une citation [C1] ou un groupe [C1, C3] / [C1; C3] (forme frequente chez les
# LLM), espaces tolerees dans les crochets : gpt-oss ecrit parfois "[ C4 ]",
# qui restait affiche brut a l'utilisateur.
_CITATION_RE = re.compile(r"\[\s*(C\d+(?:\s*[,;]\s*C\d+)*)\s*\]")
# Longueur du passage renvoye avec chaque source (surlignage dans la visionneuse)
EXCERPT_CHARS = 1500


# Identifiant ecrit en clair apres un mot comme "document" ou "Source :"
# ("(extraits du document C1)", "*Source : C1, C2*") : environ 1 reponse sur
# 18 dans les evaluations du 01/12, affiche tel quel a l'utilisateur. Le mot
# qui precede est exige : "C1" seul peut etre un nom du cours (condensateur).
_BARE_ID_RE = re.compile(
    r"\b(documents?|extraits?|sources?|passages?|excerpts?)(\s*:?\s*)"
    r"(C\d+(?:\s*(?:,|;|&|et|and)\s*C\d+)*)\b", re.IGNORECASE)


def bracket_bare_ids(answer: str) -> str:
    """Met entre crochets les identifiants cites en clair, pour qu'ils soient resolus comme les autres."""
    def _bracket(match: re.Match) -> str:
        ids = re.findall(r"C\d+", match.group(3))
        return match.group(1) + match.group(2) + "".join(f"[{cid}]" for cid in ids)
    return _BARE_ID_RE.sub(_bracket, answer)


def _attr(value) -> str:
    return str(value).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def build_context_with_ids(chunks: List[dict]) -> Tuple[str, Dict[str, dict]]:
    """
    Construit le contexte textuel envoye au LLM, avec un identifiant
    court C1, C2, ... par chunk, et retourne la table de mapping
    id -> metadata pour le remapping apres generation.

    Format : <document id="C1" source="..." page="12">texte</document>.
    Une balise fermante </document> presente dans le texte d'un fichier est
    neutralisee : un document ne doit pas pouvoir "sortir" de son bloc.

    Returns
    -------
    (context_str, id_to_chunk) :
        context_str : texte pret a injecter dans le prompt
        id_to_chunk : {"C1": chunk_dict, "C2": chunk_dict, ...}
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
    """'[Cours.pdf, Page 12]' ou, pour une presentation, '[Deck.pptx, Slide 3]'."""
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
    Post-traite la reponse du LLM :
      1. Retire les citations [Cx] qui ne correspondent a AUCUN chunk
         reellement injecte (hallucination d'ID -> filet de securite).
      2. Remplace chaque [Cx] valide par sa reference lisible humaine
         [NomFichier, Page X].
      3. Construit la liste structuree des sources reellement citees
         (pour affichage UI, distincte de "tous les chunks retrieves" :
         seules les sources EFFECTIVEMENT citees dans le texte apparaissent).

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
                # Le LLM a cite un identifiant qui n'existe pas dans le
                # contexte fourni : on supprime silencieusement plutot que
                # d'afficher une fausse reference a l'utilisateur.
                continue

            meta = chunk["metadata"]
            if cid not in seen_ids:
                seen_ids.add(cid)
                cited_sources.append({
                    "file": meta["source"],
                    "drive_id": meta.get("drive_id"),   # lien vers le fichier dans l'interface
                    "chunk_uid": meta.get("chunk_uid"),   # the passage itself (events of the student, D18)
                    "path": meta.get("drive_path", meta["source"]),
                    "page": meta["page"],
                    "section_title": meta.get("section_title"),
                    "total_pages": meta.get("total_pages", "?"),
                    "format": meta.get("file_format", "?"),
                    "score": round(chunk.get("rerank_score", chunk.get("score", 0)), 3),
                    # Passage a surligner dans la visionneuse PDF
                    "excerpt": chunk["text"][:EXCERPT_CHARS],
                    # Lu par OCR : la page n'a pas de texte a surligner
                    "ocr": bool(meta.get("ocr")),
                })
            reference = _reference(meta)
            if reference not in references:
                references.append(reference)
        return "".join(references)

    clean_answer = _CITATION_RE.sub(_replace, answer)
    # [C1][C2] issus de la meme page donnaient "[Cours, Page 3][Cours, Page 3]"
    clean_answer = re.sub(r"(\[[^\[\]]+?, (?:Page|Slide) \d+\])(?:\s*\1)+", r"\1", clean_answer)
    # Nettoyage des doubles espaces laisses par une citation supprimee
    clean_answer = re.sub(r"[ \t]{2,}", " ", clean_answer).strip()

    return clean_answer, cited_sources


def detect_dominant_language(chunks: List[dict]) -> str:
    """
    Heuristique legere pour estimer la langue dominante des chunks
    retrieves (utile pour decider si la reponse doit etre en FR/EN/etc
    quand la question et les documents ne sont pas dans la meme langue,
    voir docstring de llm_chain.py pour la regle complete).

    On ne fait pas une vraie detection de langue (couteux, dependance
    lourde) : un comptage de mots-outils frequents FR vs EN suffit a
    distinguer les deux cas dominants du corpus academique ENSA/IMT.
    """
    fr_markers = {"le", "la", "les", "de", "des", "et", "est", "une", "un", "dans", "pour", "que"}
    en_markers = {"the", "is", "are", "and", "of", "in", "for", "to", "this", "that"}

    fr_score, en_score = 0, 0
    for chunk in chunks[:5]:  # un echantillon suffit, pas besoin du tout le contexte
        words = chunk["text"].lower().split()
        fr_score += sum(1 for w in words if w in fr_markers)
        en_score += sum(1 for w in words if w in en_markers)

    if fr_score == 0 and en_score == 0:
        return "unknown"
    return "fr" if fr_score >= en_score else "en"


_CITATION_LABEL_RE = re.compile(r"\[([^\]]+),\s*(?:Page|Slide)\s*\d+\]")

def strip_citations_for_eval(answer: str) -> str:
    """Retire les tags [Fichier, Page X] pour l'évaluation RAGAS."""
    clean = _CITATION_LABEL_RE.sub("", answer)
    return re.sub(r"[ \t]{2,}", " ", clean).strip()

_CX_RE = re.compile(r"\s*\[\s*C\d+(?:\s*[,;]\s*C\d+)*\s*\]")

def strip_cx_for_eval(raw_answer: str) -> str:
    """
    Retire les [Cx] de la réponse brute du LLM (avant resolve_citations).
    Préserve la ponctuation : "[C1]." devient "." et non " ."
    Utilisé exclusivement pour l'évaluation RAGAS — jamais pour l'UI.
    """
    clean = _CX_RE.sub("", raw_answer)
    return re.sub(r"[ \t]{2,}", " ", clean).strip()
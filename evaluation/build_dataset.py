"""
evaluation/build_dataset.py

Builds the test set evaluation/dataset.jsonl.

    python -m evaluation.build_dataset            # generates (resumes if interrupted)
    python -m evaluation.build_dataset --review   # only writes the review sheet again

Method
------
1. GROUNDED generation: chunks are drawn from the index (fixed seed, spread
   over the files) and a strong LLM writes a question + a reference answer from
   the excerpt. The source page gives the "relevant" label without manual
   annotation.
2. Types: single (FR), single in English on French courses, followup (history +
   implicit reference), multipart (two pages), unanswerable (topics absent from
   the corpus), legacy (20 earlier hand-written questions).
3. POOLING (TREC style): an answer may also be found on other pages (duplicates
   between files, overlapping courses). The best pages found by the system are
   judged by the LLM; those that hold the answer are added to the labels
   (via="pooling"). For unanswerable questions, a page judged relevant raises a
   "possibly_answerable" flag, to be checked by hand.
4. Human review: evaluation/dataset_review.md lists each item with its source
   excerpt; dataset.jsonl is corrected, then "reviewed": true is set. The raw
   generations are not the ground truth as long as they have not been reviewed.
"""

import argparse
import json
import logging
import random
import sys
from collections import defaultdict
from pathlib import Path

from evaluation.llm import EVAL_MODEL, chat_json, usage

EVAL_DIR = Path(__file__).parent
DATASET_PATH = EVAL_DIR / "dataset.jsonl"
REVIEW_PATH = EVAL_DIR / "dataset_review.md"

SEED = 42
TARGETS = {"single": 26, "single_en": 8, "followup": 12, "multipart": 8, "unanswerable": 12}
MIN_CHUNK_CHARS = 400
POOL_PAGES = 5
EXCERPT_CHARS = 1200

logger = logging.getLogger("build_dataset")

# ---------------------------------------------------------------------------
# Prompts de generation
# ---------------------------------------------------------------------------

_GEN_SYSTEM = (
    "Tu construis un jeu d'evaluation pour un assistant qui repond aux questions d'un etudiant "
    "ingenieur a partir de ses propres supports de cours. Tu reponds uniquement en JSON."
)

_QUESTION_RULES = """Regles pour la question :
- elle doit se suffire a elle-meme : jamais "dans ce document", "d'apres l'extrait", "dans ce chapitre", "ce cours" ;
- reformule avec tes propres mots plutot que de recopier les phrases de l'extrait ;
- vise une notion de cours precise (definition, role, difference, etapes, propriete, avantage/limite), pas un detail anecdotique (numero de page, nom d'enseignant, date, exercice numerote).
Si l'extrait n'a pas de contenu de cours exploitable (sommaire, page de titre, bibliographie, code seul sans explication, texte illisible), reponds {"skip": true}."""

SINGLE_PROMPT = """EXTRAIT (fichier : {file}, page {page}) :
\"\"\"
{text}
\"\"\"

Ecris UNE question qu'un etudiant poserait en revisant, dont la reponse se trouve entierement dans l'extrait, et la reponse de reference (1 a 3 phrases, fidele a l'extrait).
{rules}
Langue de la question ET de la reponse : {lang}.
Format : {{"question": "...", "answer": "..."}}"""

FOLLOWUP_PROMPT = """EXTRAIT (fichier : {file}, page {page}) :
\"\"\"
{text}
\"\"\"

Ecris un mini-dialogue de revision en francais, entierement repondable avec l'extrait :
1. une premiere question autonome et sa reponse (1 a 3 phrases) ;
2. une question de SUIVI sur un AUTRE point de l'extrait, qui n'est comprehensible qu'avec la premiere : elle reprend le sujet par un pronom ou une ellipse ("et comment est-il initialise ?", "et dans le cas inverse ?"), sans renommer la notion ; et sa reponse de reference.
La reponse au suivi doit figurer EXPLICITEMENT dans l'extrait : ne demande pas d'avantages, d'inconvenients ou d'exemples que l'extrait ne donne pas, et n'invente rien.
{rules}
Format : {{"first_question": "...", "first_answer": "...", "followup_question": "...", "followup_answer": "..."}}"""

MULTIPART_PROMPT = """EXTRAIT A (fichier : {file_a}, page {page_a}) :
\"\"\"
{text_a}
\"\"\"

EXTRAIT B (fichier : {file_b}, page {page_b}) :
\"\"\"
{text_b}
\"\"\"

Ecris UNE question en francais composee de deux sous-questions explicites, la premiere repondable avec l'extrait A, la seconde avec l'extrait B (ex. "Qu'est-ce que X et a quoi sert Y ?"), et la reponse de reference qui traite les deux parties.
{rules}
Si les deux extraits ne permettent pas une question naturelle, reponds {{"skip": true}}.
Format : {{"question": "...", "answer": "..."}}"""

UNANSWERABLE_PROMPT = """Voici les supports de cours d'un etudiant ingenieur (dossier / fichier) :
{files}

Ecris {n} questions en francais qu'un etudiant ingenieur en informatique pourrait poser, mais dont la reponse n'est PAS dans ces cours :
- environ la moitie sur des sujets d'informatique absents (reseaux, compilation, developpement web, systemes distribues, genie logiciel...) ;
- l'autre moitie sont des "quasi-voisines" : meme domaine qu'un cours mais notion qu'il ne traite certainement pas (ex. un autre SGBD, un algorithme non vu), pour tester que l'assistant ne repond pas avec un contenu voisin.
Questions precises et variees, une seule notion chacune.
Format : {{"questions": ["...", "..."]}}"""

POOLING_SYSTEM = "Tu es annotateur pour un jeu d'evaluation de recherche documentaire. Tu reponds uniquement en JSON."

POOLING_PROMPT = """QUESTION : {question}
{reference}
EXTRAITS CANDIDATS :
{excerpts}

Pour chaque extrait, decide s'il contient l'information necessaire pour repondre a la question (en totalite ou pour une partie essentielle). Un extrait qui ne fait que mentionner le sujet sans donner la reponse ne compte pas.
Format : {{"supporting": [numeros des extraits qui contiennent la reponse]}}"""


# ---------------------------------------------------------------------------
# Access to the index
# ---------------------------------------------------------------------------

def load_chunks() -> list[dict]:
    """All the chunks of the index (text + metadata)."""
    from src.retrieval.qdrant_store import get_all_chunks
    return get_all_chunks()


def sample_chunks(chunks: list[dict], n: int, rng: random.Random, used: set) -> list[dict]:
    """n substantial chunks, alternating the files; a page is drawn only once."""
    by_file = defaultdict(list)
    for chunk in chunks:
        if len(chunk["text"]) >= MIN_CHUNK_CHARS:
            by_file[chunk["metadata"]["drive_id"]].append(chunk)
    files = sorted(by_file)
    rng.shuffle(files)
    picked, i = [], 0
    while len(picked) < n and any(by_file.values()):
        pool = by_file[files[i % len(files)]]
        i += 1
        if not pool:
            continue
        chunk = pool.pop(rng.randrange(len(pool)))
        page = (chunk["metadata"]["drive_id"], chunk["metadata"]["page"])
        if page not in used:
            used.add(page)
            picked.append(chunk)
    return picked


def _label(chunk: dict, via: str = "source") -> dict:
    meta = chunk["metadata"]
    return {"drive_id": meta["drive_id"], "page": meta["page"], "file": meta["source"], "via": via}


def _excerpt(chunk: dict) -> str:
    return chunk["text"][:EXCERPT_CHARS]


def pool_relevant(question: str, reference: str | None, known: list[dict]) -> list[dict]:
    """Additional pages that hold the answer, among the best ones found by the system."""
    from src.retrieval.qdrant_store import hybrid_search
    from src.retrieval.reranker import rerank

    known_pages = {(r["drive_id"], int(r["page"])) for r in known}
    candidates, seen = [], set(known_pages)
    for chunk in rerank(question, hybrid_search(question, k=30), top_k=15):
        page = (chunk["metadata"]["drive_id"], int(chunk["metadata"]["page"]))
        if page not in seen:
            seen.add(page)
            candidates.append(chunk)
        if len(candidates) == POOL_PAGES:
            break
    if not candidates:
        return []

    excerpts = "\n\n".join(
        f"[{i}] ({c['metadata']['source']}, page {c['metadata']['page']})\n{_excerpt(c)}"
        for i, c in enumerate(candidates, start=1)
    )
    ref = f"REPONSE DE REFERENCE : {reference}\n" if reference else ""
    verdict = chat_json(POOLING_SYSTEM, POOLING_PROMPT.format(question=question, reference=ref, excerpts=excerpts),
                        reasoning_effort="low")
    return [_label(candidates[i - 1], via="pooling")
            for i in verdict.get("supporting", []) if isinstance(i, int) and 1 <= i <= len(candidates)]


# ---------------------------------------------------------------------------
# Generators per type
# ---------------------------------------------------------------------------

# Wordings that betray a question written "from the excerpt" instead of a real
# student's question. The prompt forbids it, but the model does it anyway: it is
# checked in the code, with one retry.
_FORBIDDEN = ("extrait", "excerpt", "document", "passage", "ce cours", "ce chapitre", "le texte",
              "this course", "this chapter", "the text", "slide")


def _bad_question(text: str) -> bool:
    return any(word in text.lower() for word in _FORBIDDEN)


def _generate(prompt: str, question_keys: tuple[str, ...]) -> dict | None:
    """Generation with validation of the questions; None if the excerpt cannot be used."""
    for attempt in range(2):
        out = chat_json(_GEN_SYSTEM, prompt if attempt == 0 else prompt + (
            "\n\nATTENTION : ta proposition precedente mentionnait l'extrait, le document ou le cours. "
            "La question doit etre posee comme un etudiant qui n'a pas l'extrait sous les yeux."))
        if out.get("skip") or not all(out.get(k) for k in question_keys):
            return None
        if not any(_bad_question(out[k]) for k in question_keys):
            return out
    logger.info("question rejected twice (worded from the excerpt)")
    return None


def _gen_single(chunk: dict, lang: str) -> dict | None:
    meta = chunk["metadata"]
    out = _generate(SINGLE_PROMPT.format(
        file=meta["source"], page=meta["page"], text=_excerpt(chunk), rules=_QUESTION_RULES,
        lang="anglais" if lang == "en" else "francais"), ("question",))
    if out is None:
        return None
    return {"question": out["question"], "reference_answer": out["answer"], "relevant": [_label(chunk)]}


def _gen_followup(chunk: dict) -> dict | None:
    meta = chunk["metadata"]
    out = _generate(FOLLOWUP_PROMPT.format(
        file=meta["source"], page=meta["page"], text=_excerpt(chunk), rules=_QUESTION_RULES),
        ("first_question", "followup_question"))
    if out is None:
        return None
    return {
        "history": [{"role": "user", "content": out["first_question"]},
                    {"role": "assistant", "content": out["first_answer"]}],
        "question": out["followup_question"],
        "reference_answer": out["followup_answer"],
        "relevant": [_label(chunk)],
    }


def _gen_multipart(a: dict, b: dict) -> dict | None:
    ma, mb = a["metadata"], b["metadata"]
    out = _generate(MULTIPART_PROMPT.format(
        file_a=ma["source"], page_a=ma["page"], text_a=_excerpt(a),
        file_b=mb["source"], page_b=mb["page"], text_b=_excerpt(b), rules=_QUESTION_RULES), ("question",))
    if out is None:
        return None
    return {"question": out["question"], "reference_answer": out["answer"], "relevant": [_label(a), _label(b)]}


def _legacy_items() -> list[dict]:
    from evaluation.legacy_questions import GROUND_TRUTHS, TEST_QUESTIONS
    return [{"id": f"legacy_{i:02d}", "type": "single", "lang": "fr", "origin": "legacy",
             "question": q, "reference_answer": a, "relevant": []}
            for i, (q, a) in enumerate(zip(TEST_QUESTIONS, GROUND_TRUTHS, strict=True), start=1)]


# ---------------------------------------------------------------------------
# Orchestration (resumes after an interruption: an item written is an item kept)
# ---------------------------------------------------------------------------

def _existing() -> dict:
    if not DATASET_PATH.exists():
        return {}
    items = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {item["id"]: item for item in items}


def _append(item: dict) -> None:
    with DATASET_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")


def _finalize(item: dict) -> dict:
    """Pooling of the labels, then common default values."""
    flags = []
    # A follow-up question is ambiguous on its own, on purpose: the pooling of the
    # labels uses its complete form (previous question + follow-up).
    full_question = " ".join([t["content"] for t in item.get("history", []) if t["role"] == "user"]
                             + [item["question"]])
    extra = pool_relevant(full_question, item.get("reference_answer"), item["relevant"])
    if item["type"] == "unanswerable":
        if extra:
            flags.append("possibly_answerable")
        item["pooled_candidates"] = extra  # kept for the review, NOT labels
    else:
        item["relevant"] = item["relevant"] + extra
        if not item["relevant"]:
            flags.append("no_relevant_page_found")
    item.setdefault("origin", "synthetic")
    item["flags"] = flags
    item["reviewed"] = False
    return item


def build(seed: int = SEED) -> None:
    rng = random.Random(seed)
    done = _existing()
    logger.info(f"{len(done)} items already there, generating with {EVAL_MODEL}")
    chunks = load_chunks()
    used: set = set()
    # The draws are made for ALL the types, even those already generated, so that
    # resuming after an interruption lands on exactly the same excerpts.
    plan = []

    for lang, key in (("fr", "single"), ("en", "single_en")):
        for n, chunk in enumerate(sample_chunks(chunks, TARGETS[key] + 6, rng, used), start=1):
            plan.append((f"{key}_{n:02d}", "single", lang, lambda c=chunk, lg=lang: _gen_single(c, lg), chunk))
    for n, chunk in enumerate(sample_chunks(chunks, TARGETS["followup"] + 4, rng, used), start=1):
        plan.append((f"followup_{n:02d}", "followup", "fr", lambda c=chunk: _gen_followup(c), chunk))
    pairs = sample_chunks(chunks, 2 * (TARGETS["multipart"] + 3), rng, used)
    for n in range(len(pairs) // 2):
        a, b = pairs[2 * n], pairs[2 * n + 1]
        plan.append((f"multipart_{n + 1:02d}", "multipart", "fr", lambda a=a, b=b: _gen_multipart(a, b), a))

    produced = defaultdict(int)
    for item in done.values():
        produced[item["id"].rsplit("_", 1)[0]] += 1

    for item_id, item_type, lang, generate, chunk in plan:
        key = item_id.rsplit("_", 1)[0]
        if item_id in done or produced[key] >= TARGETS[key]:
            continue
        try:
            fields = generate()
        except Exception as e:  # a failed generation must not stop the others
            logger.warning(f"{item_id}: generation failed ({e})")
            continue
        if fields is None:
            logger.info(f"{item_id}: excerpt cannot be used, skipped")
            continue
        item = {"id": item_id, "type": item_type, "lang": lang, **fields,
                "source_excerpt": _excerpt(chunk)[:600]}
        _append(_finalize(item))
        produced[key] += 1
        logger.info(f"{item_id} ok ({produced[key]}/{TARGETS[key]}) | tokens: {usage}")

    if produced["unanswerable"] < TARGETS["unanswerable"]:
        from src.ingestion import file_registry
        files = "\n".join(f"- {f['path']}" for f in file_registry.list_files() if f["n_chunks"])
        questions = chat_json(_GEN_SYSTEM, UNANSWERABLE_PROMPT.format(files=files, n=TARGETS["unanswerable"]))
        for n, question in enumerate(questions.get("questions", [])[:TARGETS["unanswerable"]], start=1):
            item_id = f"unanswerable_{n:02d}"
            if item_id not in done:
                _append(_finalize({"id": item_id, "type": "unanswerable", "lang": "fr", "question": question,
                                   "reference_answer": None, "relevant": []}))
                logger.info(f"{item_id} ok")

    for item in _legacy_items():
        if item["id"] not in done:
            _append(_finalize(item))
            logger.info(f"{item['id']} ok (pooling)")

    logger.info(f"Done. Tokens used: {usage}")


# ---------------------------------------------------------------------------
# Review sheet
# ---------------------------------------------------------------------------

def write_review_sheet() -> None:
    items = list(_existing().values())
    lines = [
        "# Relecture du jeu de test",
        "",
        "Pour chaque item : la question est-elle naturelle et autonome (sauf `followup`) ? "
        "La reponse de reference est-elle correcte d'apres l'extrait ? Les pages etiquetees sont-elles justes ? "
        "Corriger `dataset.jsonl` (ou supprimer la ligne), puis passer `\"reviewed\": true`. "
        "Regenerer cette fiche : `python -m evaluation.build_dataset --review`.",
        "",
        f"**{len(items)} items** · relus : {sum(i.get('reviewed', False) for i in items)} · "
        f"avec drapeau : {sum(bool(i.get('flags')) for i in items)}",
        "",
    ]
    for item in items:
        lines.append(f"## `{item['id']}` · {item['type']} · {item['lang']}"
                     f"{' · ✅ relu' if item.get('reviewed') else ''}"
                     f"{' · ⚠️ ' + ', '.join(item['flags']) if item.get('flags') else ''}")
        for turn in item.get("history", []):
            lines.append(f"- *{turn['role']}* : {turn['content']}")
        lines.append(f"- **Question** : {item['question']}")
        if item.get("reference_answer"):
            lines.append(f"- **Reponse de reference** : {item['reference_answer']}")
        for rel in item.get("relevant", []):
            lines.append(f"- Page pertinente ({rel.get('via', '?')}) : {rel.get('file', rel['drive_id'])} p.{rel['page']}")
        for rel in item.get("pooled_candidates", []):
            lines.append(f"- ⚠️ Page jugee pertinente pour une question « sans reponse » : {rel['file']} p.{rel['page']}")
        if item.get("source_excerpt"):
            excerpt = " ".join(item["source_excerpt"].split())
            lines.append(f"- Extrait source : > {excerpt[:400]}…")
        lines.append("")
    REVIEW_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--review", action="store_true", help="only write the review sheet again")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    if not args.review:
        build(args.seed)
    write_review_sheet()
    print(f"Review sheet: {REVIEW_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

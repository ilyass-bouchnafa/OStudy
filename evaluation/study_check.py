"""
evaluation/study_check.py

Are the quiz questions (or the flashcards) checkable? They are written for a
few documents (one per course folder, the largest), then a judge reads, for
each question or card, the passage it cites and says:
  - supported: the passage states that the marked answer is correct (a card:
    that its back answers its front);
  - unique: no other choice is also correct (quiz only);
  - useful: it tests a notion of the course, not a detail like a title.

    python -m evaluation.study_check                 # 4 documents, 5 questions each
    python -m evaluation.study_check --docs 6 --count 5
    python -m evaluation.study_check --skill flashcards --count 8
    python -m evaluation.study_check --skill compare            # COMPARE_PAIRS, in all documents
    python -m evaluation.study_check --skill compare --pair "HDFS vs MapReduce"
    python -m evaluation.study_check --skill exam --count 6     # EXAM_CASES: exam used / suggested / none
    python -m evaluation.study_check --skill mindmap            # 4 documents, every node judged
    python -m evaluation.study_check --skill summary --docs 2   # full summaries, every sentence judged
    python -m evaluation.study_check --drive-id <id> --drive-id <id>

Cost: one generation call per document (role "rag") and one judge call per
document (role "judge", all its questions at once). Result:
evaluation/runs/<date>_study_check.json (or _flashcards_check.json).
"""

import argparse
import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path

from evaluation import llm as eval_llm
from evaluation import said
from src.generation import study
from src.ingestion import file_registry
from src.retrieval import qdrant_store
from src.retrieval.scope import resolve as resolve_scope
from src.retrieval.scope import validate as validate_scope

RUNS_DIR = Path(__file__).parent / "runs"

JUDGE_SYSTEM = """You check multiple-choice questions written from a student's course documents.
For each question you get the passage it was written from, the choices and the answer marked as correct.
Judge only from the passage (and, for "unique", from basic knowledge of the subject):
- "supported": true if the passage states, or makes certain, that the marked answer is correct.
- "unique": true if no other choice is also correct.
- "useful": true if the question tests a notion of the course (definition, role, difference, step, syntax, result), false if it asks about a title, a page, an author or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "unique": true, "useful": true, "reason": "one short sentence"}]}"""


CARDS_JUDGE_SYSTEM = """You check flashcards written from a student's course documents.
For each card you get the passage it was written from, its front (a question or a term) and its back (the answer).
Judge only from the passage:
- "supported": true if the passage states what the back says, and the back answers the front correctly.
- "useful": true if the card tests a notion of the course (definition, role, difference, step, syntax, result), false if it asks about a title, a page, an author or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""


CELLS_JUDGE_SYSTEM = """You check the cells of a table comparing notions, written from a student's course documents.
For each cell you get the passage it cites, the notion (column), the aspect (row) and the text of the cell.
Judge only from the passage:
- "supported": true if the passage states what the cell says, about THIS notion (not about another one).
- "useful": true if the cell says something that helps tell the notions apart or understand this one.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""

# Notions found in the test library (each has passages), one pair per course
COMPARE_PAIRS = ["trigger vs procédure stockée", "filtre moyenneur vs filtre médian", "A* vs recherche gloutonne",
                 "HDFS vs MapReduce", "MapReduce vs Spark"]


def pick_documents(count: int) -> list[dict]:
    """The largest indexed document of each top folder, largest folders first."""
    best = {}
    for f in file_registry.list_files():
        if f["status"] != "indexed":
            continue
        folder = f["path"].split("/")[0] if "/" in f["path"] else "(root)"
        if folder not in best or f["n_chunks"] > best[folder]["n_chunks"]:
            best[folder] = f
    return sorted(best.values(), key=lambda f: -f["n_chunks"])[:count]


def _judge_input(questions: list[dict]) -> str:
    parts = []
    for n, q in enumerate(questions, start=1):
        choices = "\n".join(f"{chr(65 + i)}) {c}" for i, c in enumerate(q["choices"]))
        parts.append(f"<question n=\"{n}\">\n<passage>\n{q['source']['excerpt']}\n</passage>\n"
                     f"{q['question']}\n{choices}\nMarked answer: {chr(65 + q['answer'])}\n</question>")
    return "\n\n".join(parts)


def _cards_judge_input(cards: list[dict]) -> str:
    return "\n\n".join(f"<card n=\"{n}\">\n<passage>\n{c['source']['excerpt']}\n</passage>\n"
                       f"Front: {c['front']}\nBack: {c['back']}\n</card>" for n, c in enumerate(cards, start=1))


def judge_cards(cards: list[dict]) -> list[dict]:
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(CARDS_JUDGE_SYSTEM, _cards_judge_input(cards)).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "useful")}
            | {"unique": True, "reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(cards) + 1)]


def table_cells(table: dict) -> list[dict]:
    return [{"notion": notion, "aspect": row["aspect"], "text": cell["text"], "source": cell["source"]}
            for row in table["rows"] for notion, cell in zip(table["notions"], row["cells"], strict=True) if cell]


def judge_cells(cells: list[dict]) -> list[dict]:
    text = "\n\n".join(f"<cell n=\"{n}\">\n<passage>\n{c['source']['excerpt']}\n</passage>\n"
                       f"Notion: {c['notion']}\nAspect: {c['aspect']}\nCell: {c['text']}\n</cell>"
                       for n, c in enumerate(cells, start=1))
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(CELLS_JUDGE_SYSTEM, text).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "useful")}
            | {"unique": True, "reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(cells) + 1)]


async def check_pair(pair: str) -> dict:
    start = time.perf_counter()
    try:
        result = await study.make_study("compare", pair)
        seconds = round(time.perf_counter() - start, 1)
        cells = table_cells(result.table)
        verdicts = await asyncio.to_thread(judge_cells, cells)
    except Exception as e:
        print(f"   error: {type(e).__name__}: {said(e)}", flush=True)
        return {"file": pair, "error": f"{type(e).__name__}: {said(e)}", "asked": 0, "questions": []}
    empty = sum(1 for row in result.table["rows"] for c in row["cells"] if c is None)
    return {"file": pair, "seconds": seconds, "passages_used": result.passages_used,
            "passages_total": result.passages_total, "rows": len(result.table["rows"]), "empty_cells": empty,
            "asked": len(cells), "kept": len(cells), "usage": result.usage,
            "questions": [{"notion": c["notion"], "aspect": c["aspect"], "text": c["text"], "file_cited": c["source"]["file"],
                           "page": c["source"]["page"]} | v for c, v in zip(cells, verdicts, strict=True)]}


def judge(questions: list[dict]) -> list[dict]:
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(JUDGE_SYSTEM, _judge_input(questions)).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "unique", "useful")}
            | {"reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(questions) + 1)]


def _items(result, skill: str) -> list[dict]:
    if skill == "flashcards":
        return [{"front": c["front"], "back": c["back"], "page": c["source"]["page"]} for c in result.cards]
    if skill == "mindmap":
        return [{"parent": d["parent"], "label": d["label"], "page": d["source"]["page"]}
                for d in mindmap_nodes(result.mindmap)]
    return [{"question": q["question"], "choices": q["choices"], "answer": q["answer"], "page": q["source"]["page"]}
            for q in result.questions]


async def check_document(doc: dict, count: int, skill: str = "quiz") -> dict:
    scope = resolve_scope(validate_scope([{"type": "file", "id": doc["drive_id"]}]))
    start = time.perf_counter()
    try:
        result = await study.make_study(skill, scope=scope, count=count, seed=0)
        seconds = round(time.perf_counter() - start, 1)
        written = {"flashcards": result.cards, "mindmap": mindmap_nodes(result.mindmap) if result.mindmap else []
                   }.get(skill, result.questions)
        judge_of = {"flashcards": judge_cards, "mindmap": judge_nodes}.get(skill, judge)
        verdicts = await asyncio.to_thread(judge_of, written)
    except Exception as e:      # one document failing (quota, provider error) does not lose the others
        print(f"   error: {type(e).__name__}: {said(e)}", flush=True)
        return {"file": doc["path"], "drive_id": doc["drive_id"], "error": f"{type(e).__name__}: {said(e)}",
                "asked": count, "questions": []}
    return {
        "file": doc["path"], "drive_id": doc["drive_id"], "seconds": seconds,
        "passages_used": result.passages_used, "passages_total": result.passages_total,
        "asked": count, "kept": len(written), "usage": result.usage,
        "questions": [item | v for item, v in zip(_items(result, skill), verdicts, strict=True)],
    }


def summarize(documents: list[dict]) -> dict:
    questions = [q for d in documents for q in d["questions"]]
    n = len(questions)

    def rate(test):
        return round(sum(1 for q in questions if test(q)) / n, 3) if n else None
    return {
        "documents": len(documents), "errors": sum(1 for d in documents if d.get("error")),
        "questions": n, "asked": sum(d.get("asked", 0) for d in documents),
        "supported": rate(lambda q: q["supported"]), "unique": rate(lambda q: q["unique"]),
        "useful": rate(lambda q: q["useful"]),
        "checkable": rate(lambda q: q["supported"] and q["unique"]),
        "all_three": rate(lambda q: q["supported"] and q["unique"] and q["useful"]),
    } | ({"exam_choice_ok": round(sum(d["exam_choice_ok"] for d in choices) / len(choices), 3)}
         if (choices := [d for d in documents if "exam_choice_ok" in d]) else {})


async def run(docs: list[dict], count: int, skill: str = "quiz") -> list[dict]:
    results = []
    for i, doc in enumerate(docs, start=1):
        print(f"[{i}/{len(docs)}] {doc['path']}", flush=True)
        results.append(await check_document(doc, count, skill))
    return results


EXAM_JUDGE_SYSTEM = """You check exam questions written from a student's course documents, each with its expected answer.
For each question you get its kind, the passage its answer cites (a course page, or a past exam with its answer key), the question and the answer.
Judge only from the passage:
- "supported": for a question, true if the passage states the answer, and the answer is a correct answer to the question. For an exercise (a method of the course applied to a new case), true if the passage gives the method, formula or rule the solution uses, and the solution applies it correctly: check every step and the result.
- "useful": true if the question tests a notion of the course, as an exam would, false if it asks about a title, a page, an author or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""

# Conversations to write exam questions for: the documents chosen (file names, start) or a topic with
# none chosen, and what must happen to the past exam: "used", "suggested" (an exam of the course outside
# the chosen documents: never used without the user's click) or "none". The suggested and topic cases
# need the exam linked to its course (DOCUMENTS: "Exam for").
EXAM_EXAM = "QCM_VF_Systeme_exploitation"
EXAM_CASES = [
    {"files": [EXAM_EXAM, "Chap2_SGF", "Chap3_Les processus_Partie I"], "expect": "used"},
    {"files": [EXAM_EXAM, "Chap4_Gestion de la memoire"], "expect": "used"},
    {"files": ["Cours Final"], "expect": "none"},
    {"files": ["2026-Fondamentaux du Big Data"], "expect": "none"},
    {"files": ["1-Cryptographie classique"], "expect": "none"},        # calculations: exercises with new values
    {"files": ["Chap4_Gestion de la memoire"], "expect": "suggested"},
    {"topic": "système d'exploitation", "expect": "used"},
]
RATE_LIMIT_PAUSE = 30                     # seconds before trying a case again after a 429


NODES_JUDGE_SYSTEM = """You check the nodes of a mind map written from a student's course documents.
For each node you get the passage it cites, its parent (the notion it belongs to) and its label.
Judge only from the passage:
- "supported": true if the passage states the label, and the label does belong to its parent as the passage says.
- "useful": true if the node is a notion, a part, a step, a property or an example worth remembering, false for a title, a page or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""


def mindmap_nodes(tree: dict) -> list[dict]:
    found = []

    def walk(nodes, parent):
        for node in nodes:
            found.append({"label": node["label"], "parent": parent, "source": node["source"]})
            walk(node["children"], node["label"])
    walk(tree["branches"], tree["title"])
    return found


def judge_nodes(nodes: list[dict]) -> list[dict]:
    text = "\n\n".join(f"<node n=\"{n}\">\n<passage>\n{d['source']['excerpt']}\n</passage>\n"
                       f"Parent: {d['parent']}\nLabel: {d['label']}\n</node>" for n, d in enumerate(nodes, start=1))
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(NODES_JUDGE_SYSTEM, text).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "useful")}
            | {"unique": True, "reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(nodes) + 1)]


def judge_exam(questions: list[dict]) -> list[dict]:
    text = "\n\n".join(f"<question n=\"{n}\" kind=\"{q.get('kind', 'question')}\">\n<passage>\n{q['source']['excerpt']}\n"
                       f"</passage>\nQuestion: {q['question']}\nAnswer: {q['answer']}\n</question>"
                       for n, q in enumerate(questions, start=1))
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(EXAM_JUDGE_SYSTEM, text).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "useful")}
            | {"unique": True, "reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(questions) + 1)]


# ─── Full summaries: every sentence against the pages it cites ───

SUMMARY_JUDGE_SYSTEM = """You check the sentences of a summary written from a student's course documents.
For each sentence you get the text of the pages it cites and the sentence.
Judge only from those pages:
- "supported": true if the pages state what the sentence says (a fair rewording counts; a fact the pages do not give, or a wrong one, does not).
- "useful": true if the sentence says something about the course worth revising, false for filler (a title, "this chapter covers…" with nothing more).
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""

_REFERENCE = re.compile(r"\[([^\[\]]+?), (?:Page|Slide) (\d+)\]")
_SENTENCE_END = re.compile(r"(?<=[.!?\]])\s+(?=[A-ZÀ-ÝÉ0-9«\"(])")
SUMMARY_BATCH = 12                        # sentences per judge call
PAGE_CHARS = 3000                         # text of a cited page given to the judge


def summary_sentences(content: str) -> list[dict]:
    """The sentences and list items of a summary, each with the pages it cites ([file, Page n])."""
    found = []
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "|", ">")):
            continue
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line)
        for sentence in _SENTENCE_END.split(line):
            refs = [(name, int(page)) for name, page in _REFERENCE.findall(sentence)]
            text = re.sub(r"\s+([.,;:!?])", r"\1", re.sub(r"\s+", " ", _REFERENCE.sub("", sentence)))
            text = text.strip(" *_")
            if len(text) >= 15:
                found.append({"text": text, "refs": refs})
    return found


def page_texts(drive_ids: list[str]) -> dict:
    """(file name, page) -> the text of that page, from the index."""
    pages: dict = {}
    for chunk in qdrant_store.get_file_chunks(drive_ids):
        meta = chunk["metadata"]
        key = (meta["source"], int(meta["page"]))
        pages[key] = (pages.get(key, "") + "\n" + chunk["text"]).strip()
    return pages


def judge_summary(sentences: list[dict], pages: dict) -> list[dict]:
    verdicts = []
    for start in range(0, len(sentences), SUMMARY_BATCH):
        batch = sentences[start:start + SUMMARY_BATCH]
        text = "\n\n".join(
            f"<sentence n=\"{n}\">\n" + "".join(
                f"<page file=\"{name}\" n=\"{page}\">\n{pages.get((name, page), '(not found)')[:PAGE_CHARS]}\n</page>\n"
                for name, page in d["refs"]) + f"Sentence: {d['text']}\n</sentence>"
            for n, d in enumerate(batch, start=1))
        got = {v.get("n"): v for v in eval_llm.chat_json(SUMMARY_JUDGE_SYSTEM, text).get("verdicts", [])}
        verdicts += [{key: bool(got.get(n, {}).get(key)) for key in ("supported", "useful")}
                     | {"unique": True, "reason": got.get(n, {}).get("reason")} for n in range(1, len(batch) + 1)]
    return verdicts


async def check_summary(doc: dict) -> dict:
    """A full summary (every page read through notes), then each cited sentence judged against its pages.
    Sentences without a citation are counted apart: they cannot be checked."""
    scope = resolve_scope(validate_scope([{"type": "file", "id": doc["drive_id"]}]))
    start = time.perf_counter()
    try:
        result = await study.make_study("summary", scope=scope, depth="full")
        seconds = round(time.perf_counter() - start, 1)
        sentences = summary_sentences(result.content)
        cited = [d for d in sentences if d["refs"]]
        pages = await asyncio.to_thread(page_texts, [doc["drive_id"]])
        verdicts = await asyncio.to_thread(judge_summary, cited, pages) if cited else []
    except Exception as e:      # one document failing (quota, provider error) does not lose the others
        print(f"   error: {type(e).__name__}: {said(e)}", flush=True)
        return {"file": doc["path"], "drive_id": doc["drive_id"], "error": f"{type(e).__name__}: {said(e)}",
                "asked": 0, "questions": []}
    return {
        "file": doc["path"], "drive_id": doc["drive_id"], "seconds": seconds, "coverage": result.coverage,
        "sentences": len(sentences), "uncited": len(sentences) - len(cited),
        "asked": len(sentences), "kept": len(cited), "usage": result.usage,
        "questions": [{"sentence": d["text"], "pages": [f"{n} p.{p}" for n, p in d["refs"]]} | v
                      for d, v in zip(cited, verdicts, strict=True)],
    }


async def run_summaries(docs: list[dict]) -> list[dict]:
    results = []
    for i, doc in enumerate(docs, start=1):
        print(f"[{i}/{len(docs)}] {doc['path']}", flush=True)
        results.append(await check_summary(doc))
    return results


def exam_choice(case: dict, used: list[str], suggested: list[str]) -> bool:
    """Was the past exam used, suggested or left out as the case expects?"""
    has = {"used": any(n.startswith(EXAM_EXAM) for n in used),
           "suggested": any(n.startswith(EXAM_EXAM) for n in suggested)}
    if case["expect"] == "used":
        return has["used"]
    if case["expect"] == "suggested":
        return has["suggested"] and not has["used"]
    return not used and not suggested


async def check_exam_case(case: dict, count: int) -> dict:
    files = [f for f in file_registry.list_files() if f["status"] == "indexed"]
    chosen = [next(f for f in files if f["name"].startswith(n)) for n in case.get("files", [])]
    scope = resolve_scope(validate_scope([{"type": "file", "id": f["drive_id"]} for f in chosen])) if chosen else None
    label = " + ".join(f["name"] for f in chosen) or f"topic: {case['topic']}"
    exams = [f["name"] for f in files if f["exam"]]
    for attempt in (1, 2):
        start = time.perf_counter()
        try:
            result = await study.make_study("exam", case.get("topic"), scope=scope, count=count)
            seconds = round(time.perf_counter() - start, 1)
            verdicts = await asyncio.to_thread(judge_exam, result.exam_questions)
            break
        except Exception as e:
            if attempt == 1 and "429" in str(e):
                print(f"   rate limited, trying again in {RATE_LIMIT_PAUSE} s", flush=True)
                await asyncio.sleep(RATE_LIMIT_PAUSE)
                continue
            print(f"   error: {type(e).__name__}: {said(e)}", flush=True)
            return {"file": label, "expect": case["expect"], "error": f"{type(e).__name__}: {said(e)}", "asked": count,
                    "questions": []}
    suggested = [x["name"] for x in result.exam_suggestions]
    choice_ok = exam_choice(case, result.exam_files, suggested)
    print(f"   exam {case['expect']}: {'ok' if choice_ok else 'WRONG'} (used {result.exam_files}, suggested {suggested})",
          flush=True)
    return {"file": label, "expect": case["expect"], "exam_choice_ok": choice_ok,
            "exam_files_used": result.exam_files, "exam_suggestions": suggested, "seconds": seconds,
            "coverage": result.coverage, "passages_used": result.passages_used, "passages_total": result.passages_total,
            "asked": count, "kept": len(result.exam_questions), "usage": result.usage,
            "from_exam": sum(1 for q in result.exam_questions if q["from_exam"]),
            "answer_from_exam": sum(1 for q in result.exam_questions if q["source"]["file"] in exams),
            "questions": [{"kind": q["kind"], "question": q["question"], "answer": q["answer"],
                           "file_cited": q["source"]["file"], "page": q["source"]["page"],
                           "from_exam_page": q["from_exam"]["page"] if q["from_exam"] else None} | v
                          for q, v in zip(result.exam_questions, verdicts, strict=True)]}


async def run_exam(count: int) -> list[dict]:
    exam = next((f for f in file_registry.list_files() if f["name"].startswith(EXAM_EXAM)), None)
    if exam and not exam.get("exam_for"):
        print(f"Warning: {exam['name']} is linked to no course (DOCUMENTS: Exam for): "
              "the suggested and topic cases will fail.", flush=True)
    results = []
    for i, case in enumerate(EXAM_CASES, start=1):
        print(f"[{i}/{len(EXAM_CASES)}] {' + '.join(case.get('files', [])) or 'topic: ' + case['topic']}"
              f" (exam {case['expect']})", flush=True)
        results.append(await check_exam_case(case, count))
    return results


async def run_pairs(pairs: list[str]) -> list[dict]:
    results = []
    for i, pair in enumerate(pairs, start=1):
        print(f"[{i}/{len(pairs)}] {pair}", flush=True)
        results.append(await check_pair(pair))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Checks quiz questions or flashcards against the pages they cite.")
    parser.add_argument("--skill", choices=("quiz", "flashcards", "compare", "exam", "mindmap", "summary"),
                        default="quiz")
    parser.add_argument("--pair", action="append", help='compare: "A vs B" (default: COMPARE_PAIRS)')
    parser.add_argument("--docs", type=int, default=4, help="documents, one per course folder")
    parser.add_argument("--drive-id", action="append", help="these documents instead")
    parser.add_argument("--count", type=int, default=5, help="questions or cards per document")
    args = parser.parse_args()

    known = {f["drive_id"]: f for f in file_registry.list_files()}
    docs = [known[d] for d in args.drive_id] if args.drive_id else pick_documents(args.docs)
    if args.skill == "compare":
        documents = asyncio.run(run_pairs(args.pair or COMPARE_PAIRS))
    elif args.skill == "exam":
        documents = asyncio.run(run_exam(args.count))
    elif args.skill == "summary":
        documents = asyncio.run(run_summaries(docs))
    else:
        documents = asyncio.run(run(docs, args.count, args.skill))
    summary = summarize(documents)
    if args.skill == "summary":
        sentences = sum(d.get("sentences", 0) for d in documents)
        summary["cited_sentences"] = round(summary["questions"] / sentences, 3) if sentences else None
    suffix = {"flashcards": "flashcards_check", "compare": "compare_check", "exam": "exam_check",
              "mindmap": "mindmap_check", "summary": "summary_check"}.get(args.skill, "study_check")
    report = {"run_id": f"{datetime.now():%Y-%m-%d_%H%M}_{suffix}", "judge_model": eval_llm.EVAL_MODEL,
              "summary": summary, "judge_usage": eval_llm.usage, "documents": documents}
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{report['run_id']}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Results: {out}")


if __name__ == "__main__":
    main()

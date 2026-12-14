"""
evaluation/scenarios.py

Conversations replayed from end to end, as a student has them: several
messages in a row, the buttons, the traces and the notes of the memory. Each
answer is checked by the code (what was decided, what is cited, what must not
appear), without a judge. The cases come from real conversations that went
wrong (2026-12-14). Two more (evaluation/scenarios_student.py): exam answers
whose mark is known, and a student followed over several sessions.

    python -m evaluation.scenarios                 # every scenario, about 65 calls
    python -m evaluation.scenarios --only plan     # the ones whose name holds "plan"
    python -m evaluation.scenarios --save before   # evaluation/runs/scenarios_before.json

The index and the models are the application's; the conversations and the
memory are written in temporary files, never in the student's.
"""

import argparse
import asyncio
import json
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from evaluation.scenarios_student import EXTRA

RUNS_DIR = Path(__file__).parent / "runs"


@dataclass
class Turn:
    say: str
    checks: dict[str, Callable[[dict], bool]] = field(default_factory=dict)
    move: Optional[str] = None
    mode: str = "tutor"


def policy(*allowed):
    return lambda r: r.get("policy") in allowed


def not_policy(*refused):
    return lambda r: r.get("policy") not in refused


def says(pattern):
    return lambda r: bool(re.search(pattern, r["answer"], re.IGNORECASE))


def never(pattern):
    return lambda r: not re.search(pattern, r["answer"], re.IGNORECASE)


def cites(pattern, at_least=1):
    return lambda r: sum(bool(re.search(pattern, s["path"], re.IGNORECASE)) for s in r["sources"]) >= at_least


def cites_only(pattern):
    return lambda r: all(re.search(pattern, s["path"], re.IGNORECASE) for s in r["sources"])


def words(most):
    return lambda r: len(r["answer"].split()) <= most


def _shingles(text: str) -> set:
    tokens = re.findall(r"\w+", text.lower())
    return {tuple(tokens[i:i + 3]) for i in range(len(tokens) - 2)}


def differs(most=0.35):
    """Not the answer before it, said again: the share of three-word sequences they have in common."""
    def check(r):
        now, before = _shingles(r["answer"]), _shingles(r["previous"])
        return not now or len(now & before) / len(now) <= most
    return check


_ROP = r"ROP|Recherche Op|Programmation lin|Prog lin|simplexe"
_LADDER = r"d[ée]j[àa] (?:essay|[ée]tudi)|ce que (?:tu|vous) sa(?:is|vez) d[ée]j[àa]"
_TAGS = r"</?[a-z]+(?:_[a-z]+)*>"
_SECOND_PERSON_MIX = r"\bvous\b|\bvotre\b|\bvos\b"
_PLAN = ("Aide moi à comprendre le cours de ROP.\n\nAjouter aussi comment les examens sont presenté pour se cours et quoi "
         "preparé exactement au lieu d'acquerir ou de comprendre tout le cours. Càd révisé que l'esseciel afin de repondre "
         "à n'import quel examen ROP, soit QCM ou en redaction.")

SCENARIOS: dict[str, list[Turn]] = {
    "plan_named_course": [Turn(_PLAN, {
        "not an exercise": not_policy("hint", "check", "rephrase"), "no 'what have you tried'": never(_LADDER),
        "ROP is not invented": never(r"orient[ée]e? (?:objet|programmation)|h[ée]ritage|polymorphisme"),
        "cites the course": cites(_ROP, 3), "cites no other course": cites_only(_ROP),
        "speaks of the exams": says(r"examen|contr[ôo]le|partiel|QCM"), "gives an order of work": says(r"priorit|d'abord|commence|essentiel")}),
        Turn("Teste-moi", {"a quiz": policy("quiz"), "on this course": cites(_ROP, 1), "only this course": cites_only(_ROP),
                           "its title is short": lambda r: len((r.get("study") or {}).get("topic") or "") <= 80,
                           "each question stands alone": never(r"extrait|\bC\d\b|selon le (?:texte|document)"),
                           "several questions": lambda r: len((r.get("study") or {}).get("questions") or []) >= 2}, move="test_me"),
        Turn("et les questions qui reviennent souvent dans les examens ?", {"not graded": not_policy("check", "hint"),
            "still this course": cites_only(_ROP), "from its files": cites(_ROP, 1)}),
        Turn("c'est quoi un i-noeud ?", {"another course can answer": cites(r"SGF|OUATIK", 1)})],
    "plan_typos": [Turn("aide moi a comprendre le cour sur la recher opérationnel (ROP)", {
        "not an exercise": not_policy("hint", "check"), "cites the course": cites(_ROP, 2), "cites no other course": cites_only(_ROP)})],
    "plan_without_a_course": [Turn("comment on peut revisé ?", {
        "not an exercise": not_policy("hint", "check"), "no 'what have you tried'": never(_LADDER),
        "answers something useful": says(r"cours|quiz|fiche|r[ée]vis")})],
    "document_named": [Turn('Explain the main ideas of "[Luana] COURS MEF FIG V"', {
        "cites this document": cites(r"Luana", 2), "cites no other": cites_only(r"MEF FIG|Luana"),
        "not invented": never(r"machining|additive manufacturing|teamwork|injection")})],
    "simpler_again": [
        Turn("qu'elles sont les algorithmes de parcours ou d'exploration etudier ?", {
            "from the course": policy("course", "partial"), "cites it": cites(r"ROP|IA", 2)}),
        Turn("Un exemple", {"an example": policy("rephrase"), "with a real graph or values": says(r"\b[A-F]\b.*\b[B-G]\b|\d"),
                            "not the same again": differs()}, move="example"),
        Turn("Plus simple", {"not the same again": differs(), "shorter": words(130), "speaks one way": never(_SECOND_PERSON_MIX),
                             "no offer instead of help": never(r"aimerais-tu|veux-tu voir|souhaites-tu")}, move="simpler"),
        Turn("je sais pas, explique moi plus simple", {"not the same again": differs(), "shorter": words(130),
                                                       "not graded": not_policy("check")})],
    "request_after_an_offer": [
        Turn("c'est quoi la programmation linéaire ?", {"from the course": policy("course", "partial")}),
        Turn("j'aime que tu me donnes des exemples, réessaye de répondre", {"an example": says(r"exemple|par ex|suppos|imagin|\d")}),
        Turn("les questions QCM qui se répètent", {"not graded": not_policy("check"), "not told to try again": never(
            r"n'as? pas encore (?:fourni|r[ée]pondu)|r[ée]ponse compl[èe]te")})],
    "small_talk": [
        Turn("comment cv ?", {"not searched in the course": lambda r: not r["sources"], "short": words(60),
                              "no definition of cv": never(r"curriculum|coefficient")}),
        Turn("1 + 1", {"answered": says(r"\b2\b|deux"), "not 'is it in my course'": not_policy("lookup")}),
        Turn("qui etes vous et qu'est ce que tu peux faire ?", {"says who": says("OStudy"), "says what it can do": says(r"quiz|fiche|exercice|r[ée]vis")}),
        Turn("merci !", {"short": words(40), "not searched": lambda r: not r["sources"]})],
    "wrong_answer": [
        Turn("Exercice : code le mot ENSA avec le code de César, décalage de 3.", {
            "a hint": policy("hint"), "not solved": never(r"HQVD")}),
        Turn("HQVE", {"checked": policy("check"), "seen as wrong": lambda r: not r["tutor_state"]["solved"], "not solved for them": never("HQVD")}),
        Turn("HQVD", {"checked": policy("check"), "seen as right": lambda r: r["tutor_state"]["solved"]})],
}


# What no answer may show, whatever was asked
_ALWAYS = {"no inner tag shown": never(_TAGS), "no file name cut in two": never(r"\.\s+(?:pdf|docx|pptx)\b"),
           "no inner excerpt id shown": never(r"(?<![\w.])C\d{1,2}\b(?!\.\w)")}


async def _say(turn: Turn, thread: str, previous: str) -> dict:
    from src import student_memory
    from src.generation.llm_chain import ask_async
    from src.generation.llm_direct import ask_direct
    if turn.mode == "direct":
        result = await ask_direct(turn.say, thread)
    else:
        options = {"move": turn.move, "learn": True} if turn.mode == "tutor" else {}
        result = await ask_async(turn.say, thread, mode=turn.mode, **options)
    student_memory.record_answer(thread, turn.mode, result, turn.move)
    return {**result, "previous": previous}


async def play(only: Optional[str] = None) -> dict:
    """Every scenario in its own conversation; {name: [turns with their checks]}."""
    from src import learner_store, observer
    from src.generation import conversation_store
    folder = Path(tempfile.mkdtemp(prefix="ostudy_scenarios_"))
    learner_store.DB_PATH, conversation_store.DB_PATH = folder / "learner.db", folder / "conversations.db"
    conversation_store.init_db()
    observer.ENABLED = False
    learner_store.declare("age", "18_plus")
    report = {}
    for name, turns in SCENARIOS.items():
        if only and only not in name:
            continue
        previous, report[name] = "", []
        for turn in turns:
            started = time.perf_counter()
            try:
                result = await _say(turn, name, previous)
                failed = [label for label, check in {**turn.checks, **_ALWAYS}.items() if not check(result)]
                error = None
            except Exception as e:
                from evaluation import said
                result, failed, error = {"answer": "", "sources": []}, list(turn.checks), f"{type(e).__name__}: {said(e, 200)}"
            previous = result["answer"] or previous
            report[name].append({"say": turn.say, "answer": result["answer"], "policy": result.get("policy"),
                                 "verdict": result.get("verdict"), "sources": [[s["path"], s["page"]] for s in result["sources"]],
                                 "checks": len(turn.checks) + len(_ALWAYS), "failed": failed, "error": error,
                                 "seconds": round(time.perf_counter() - started, 1)})
    for name, run in EXTRA.items():
        if not only or only in name:
            # A student of their own: nothing of the conversations above
            learner_store.DB_PATH, conversation_store.DB_PATH = folder / f"{name}.db", folder / f"{name}_conversations.db"
            conversation_store.init_db()
            learner_store.declare("age", "18_plus")
            report[name] = await run()
    return report


def show(report: dict) -> str:
    lines, passed, total = [], 0, 0
    for name, turns in report.items():
        lines.append(f"\n{name}")
        for turn in turns:
            total += turn["checks"]
            passed += turn["checks"] - len(turn["failed"])
            mark = "ok  " if not turn["failed"] else "FAIL"
            lines.append(f"  {mark} [{turn['policy'] or '-'}] {' '.join(turn['say'].split())[:60]!r} ({turn['seconds']}s)"
                         + (f"  -> {'; '.join(turn['failed'])}" if turn["failed"] else "") + (f"  ({turn['error']})" if turn["error"] else ""))
    return "\n".join([*lines, f"\n{passed} checks of {total} passed"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay conversations from end to end")
    parser.add_argument("--only", help="the scenarios whose name holds this word")
    parser.add_argument("--save", help="name of the report kept in evaluation/runs")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = asyncio.run(play(args.only))
    print(show(report))
    if args.save:
        path = RUNS_DIR / f"scenarios_{args.save}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Report: {path}")
    return 0 if all(not t["failed"] for turns in report.values() for t in turns) else 1


if __name__ == "__main__":
    sys.exit(main())

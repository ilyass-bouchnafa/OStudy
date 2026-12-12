"""
The tutor's answer split into course and general blocks. Rule: what the code
cannot prove comes from the course (a valid citation) is shown as general.
Each case is a model output written by hand, often broken: GENERAL must never
end up in a course block, COURSE must.
"""

import re

import pytest

from src.generation import llm_chain, tutor
from tests.conftest import make_chunk

CHUNKS = {"C1": make_chunk("a", "Un i-nœud décrit un fichier.", source="SGF.pdf", page=40, drive_id="sgf"),
          "C2": make_chunk("b", "Le super bloc décrit la partition.", source="SGF.pdf", page=30, drive_id="sgf")}

COURSE = "Un i-nœud décrit un fichier"
GENERAL = "Comme une fiche de bibliothèque"

CASES = {
    "well formed": f"<course>{COURSE} [C1].</course><general>{GENERAL}.</general>",
    "no tags, cited then uncited": f"{COURSE} [C1]. {GENERAL}.",
    "no tags, uncited first": f"{GENERAL}. {COURSE} [C1].",
    "course never closed": f"<course>{COURSE} [C1].\n<general>{GENERAL}.",
    "general first": f"<general>{GENERAL}.</general><course>{COURSE} [C1].</course>",
    "general never closed": f"<course>{COURSE} [C1].</course><general>{GENERAL}.",
    "course block without citation": f"<course>{COURSE} [C1].</course><course>{GENERAL}.</course>",
    "course block citing an unknown id": f"<course>{COURSE} [C1].</course><course>{GENERAL} [C9].</course>",
    "citation inside the general block": f"<course>{COURSE} [C1].</course><general>{GENERAL} [C2].</general>",
    "upper-case tags": f"<COURSE>{COURSE} [C1].</COURSE><GENERAL>{GENERAL}.</GENERAL>",
    "spaced tags": f"< course >{COURSE} [C1].< /course >< general >{GENERAL}.< / general >",
    "uncited text between blocks": f"<course>{COURSE} [C1].</course>\n{GENERAL}.\n<general>Fin.</general>",
    "cited text between blocks": f"<general>Avant.</general>\n{COURSE} [C1].\n<general>{GENERAL}.</general>",
    "course opened twice": f"<course>{COURSE} [C1].<course>Le super bloc [C2].</course><general>{GENERAL}.</general>",
    "closing tags only": f"{COURSE} [C1].</course>\n{GENERAL}.</general>",
    "list in the course block": f"<course>\n- {COURSE} [C1].\n- Le super bloc décrit la partition [C2].\n</course>\n"
                                f"<general>\n- {GENERAL}.\n</general>",
    "id written in clear": f"{COURSE} (document C1). {GENERAL}.",
    "grouped citation": f"<course>{COURSE} [C1, C2].</course><general>{GENERAL}.</general>",
    "spaced citation": f"{COURSE} [ C1 ]. {GENERAL}.",
    "NOT_IN_COURSE on its line": f"<course>{COURSE} [C1].\nNOT_IN_COURSE</course><general>{GENERAL}.</general>",
    "loose text after general": f"<general>Avant.</general>{COURSE} [C1]. {GENERAL}.",
    "empty course block": f"<course></course><general>{GENERAL}.</general>",
    "tags in French": f"<cours>{COURSE} [C1].</cours><général>{GENERAL}.</général>",
    "markdown bold tags": f"**<course>** {COURSE} [C1]. **</course>**\n**<general>** {GENERAL}. **</general>**",
    "general only": f"{GENERAL}.",
    "citation glued to the general sentence": f"{COURSE}[C1].{GENERAL}.",
}


@pytest.mark.parametrize("raw", CASES.values(), ids=CASES.keys())
def test_general_content_is_never_shown_as_course(raw):
    segments, sources, _ = llm_chain._tutor_segments(raw, CHUNKS, [c["text"] for c in CHUNKS.values()], "fr")
    course = " ".join(s["text"] for s in segments if s["kind"] == "course")
    general = " ".join(s["text"] for s in segments if s["kind"] == "general")
    assert GENERAL not in course
    assert GENERAL in general
    if COURSE in raw and "[C" in raw or "document C1" in raw:
        assert COURSE in course and sources
    assert "[C" not in course + general
    assert not re.search(r"</?\s*(course|cours|general|g[ée]n[ée]ral)", course + general, re.IGNORECASE)


def test_there_are_at_least_twenty_broken_outputs():
    assert len(CASES) >= 20


def test_the_marker_of_a_part_not_in_the_course_is_replaced_and_reported():
    segments, _, marked = llm_chain._tutor_segments(CASES["NOT_IN_COURSE on its line"], CHUNKS, [], "es")
    assert marked and "Tu curso no cubre esta parte" in segments[0]["text"] and "NOT_IN_COURSE" not in segments[0]["text"]


def test_while_streaming_an_open_course_block_stays_course():
    pieces = tutor.classify("<course>Un i-nœud décrit", CHUNKS, streaming=True)
    assert pieces == [("course", "Un i-nœud décrit")]
    pieces = tutor.classify("<course>Un i-nœud [C1].</course><gen", CHUNKS, streaming=True)
    assert pieces == [("course", "Un i-nœud [C1].")]
    assert tutor.classify("<course>Un i-nœud décrit", CHUNKS) == [("general", "Un i-nœud décrit")]


@pytest.mark.parametrize("policy, cited, marked, expected", [
    ("course", True, False, "in_course"),
    ("course", True, True, "partial"),
    ("partial", True, False, "partial"),
    ("course", False, False, "not_in_course"),
    ("partial", False, True, "not_in_course"),
    ("off_course", False, False, "not_in_course"),
    ("outside_selection", False, False, "not_in_selection"),
    ("no_documents", False, False, "no_documents"),
])
def test_the_verdict_is_decided_by_the_code(policy, cited, marked, expected):
    assert tutor.verdict(policy, cited, marked) == expected


@pytest.mark.parametrize("covered, scoped, anyway, passages, expected", [
    ([True, True], False, False, True, "course"),
    ([True, False], False, False, True, "partial"),
    ([False], False, False, True, "off_course"),
    ([False], True, False, True, "outside_selection"),
    ([False], True, True, True, "off_course"),
    ([], False, False, False, "no_documents"),
    ([], True, False, False, "outside_selection"),
])
def test_the_policy_is_chosen_by_the_code(covered, scoped, anyway, passages, expected):
    assert tutor.choose_policy(has_passages=passages, covered=covered, scoped=scoped, explain_anyway=anyway) == expected


def test_the_course_mode_prompt_never_mentions_the_tutor():
    from src.generation.prompts import system_prompt
    assert "<general>" not in system_prompt("fr") and "NOT_IN_COURSE" not in system_prompt("fr")


def test_a_tag_written_in_bold_leaves_no_marks_behind():
    raw = "**<course>**\n**Process**: a program in execution [C1].\n**</course>**\n**<general>** Like a recipe being cooked.**</general>**"
    assert [(kind, text.strip()) for kind, text in tutor.split_blocks(raw)] == [
        ("course", "**Process**: a program in execution [C1]."), ("general", "Like a recipe being cooked.")]
    assert tutor.split_blocks("<course>**Process** [C1]</course>") == [("course", "**Process** [C1]")]

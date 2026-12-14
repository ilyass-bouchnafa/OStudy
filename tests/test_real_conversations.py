# ruff: noqa: F811  (fixtures of other modules, taken by name)
"""
What real conversations showed on 2026-12-14, as rules of the code (no model
called): a course named in the question, a whole course to revise, small talk,
the course kept from one question to the next, an answer left empty.
evaluation/scenarios.py replays the conversations themselves, with a model.
"""

import asyncio
import re

import pytest

from src import learner_store, notions
from src.generation import conversation_store as store
from src.generation import llm_chain, overview, study, tutor
from src.generation.citation_guard import bracket_bare_ids
from src.generation.identity import small_talk
from src.ingestion import file_registry
from src.llm import client
from src.retrieval import named, query_planner, scope
from tests.conftest import make_chunk
from tests.test_model_chain import keys  # noqa: F401  (a fixture)
from tests.test_study import QUIZ, documents  # noqa: F401  (documents: a fixture)
from tests.test_tutor_moves import _plan, course, say  # noqa: F401  (course: a fixture)

ROP, EFI = "S7 - Tronc commun/MOD 7.1 - ROP 1- Recherche Opérationnelle", "S7 - Tronc commun/MOD 7.2 - EFI - Eléments finis"


def _file(drive_id, path, n_chunks=3):
    return {"drive_id": drive_id, "name": path.rsplit("/", 1)[-1], "path": path, "status": file_registry.INDEXED,
            "n_chunks": n_chunks, "exam": "Examens" in path}


FILES = [_file("rop1", f"{ROP}/Cours/ROP_cours_1.pdf"), _file("rop2", f"{ROP}/Examens/Partiel 2022.pdf"),
         _file("efi1", f"{EFI}/Cours/[Luana] COURS MEF FIG PARTIE 1 V17.pdf"), _file("seul", "Chap2_SGF_Pr_Ouatik.pdf")]


# ─── A course or a document named in the question ────────────────

@pytest.mark.parametrize("question, found", [
    ("Aide moi à comprendre le cours de ROP.", {"rop1", "rop2"}),
    ("aide moi a comprendre le cour sur la recher opérationnel", {"rop1", "rop2"}),
    ("Que couvre le module éléments finis ?", {"efi1"}),
    ('Explain the main ideas of "[Luana] COURS MEF FIG V"', {"efi1"}),
    ("Résume le document SGF", {"seul"}),
    ("C'est quoi un kernel ?", None),                                    # names no course
    ("les questions QCM qui se répètent dans les examens", None),
    ("c'est quoi ROP ?", None),                                          # an abbreviation, not "the course of"
])
def test_the_code_finds_the_course_a_question_names(question, found):
    limits = named.find(question, FILES)
    assert (set(limits.drive_ids) if limits else None) == found


def test_a_course_is_called_by_its_name_not_by_its_folder():
    assert named.label(named.find("le cours de ROP", FILES)) == "ROP 1- Recherche Opérationnelle"
    assert named.courses(FILES) == ["ROP 1- Recherche Opérationnelle", "EFI - Eléments finis"]


def test_the_course_stays_the_subject_and_the_rest_is_searched_when_it_has_no_answer(course, fake_llm, monkeypatch):
    seen = []
    inside = named.find("le cours de ROP", FILES)
    monkeypatch.setattr(named, "find", lambda question, files=None: inside if "ROP" in question else None)
    search = llm_chain.advanced_retrieve_async

    async def spy(*args, **options):
        seen.append(options.get("drive_ids"))
        return await search(*args, **options)

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", spy)
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    first = asyncio.run(llm_chain.ask_async("Que dit le cours de ROP sur César ?", "t", mode="tutor"))
    assert first["tutor_state"]["course"] == "ROP 1- Recherche Opérationnelle"
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    second = asyncio.run(llm_chain.ask_async("Et pour déchiffrer ?", "t", mode="tutor"))
    assert seen[1] == inside.drive_ids and second["tutor_state"]["course"] == first["tutor_state"]["course"]
    monkeypatch.setattr(llm_chain, "plan_covers", lambda retrieval: False)
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi un i-noeud ?", "t", mode="tutor"))
    assert seen[-2:] == [inside.drive_ids, None]


# ─── A whole course to understand or revise ────────────────

def test_what_a_course_holds_is_counted_by_the_code():
    words = " ".join(["mot"] * 30)
    chunks = [make_chunk("a", f"Programmation linéaire {words}", drive_id="rop1", page=1),
              make_chunk("b", f"QCM a) oui\nb) non\nc) peut-être\nExercice 1 {words}", drive_id="rop2", page=1)]
    material = overview.gather({"rop1", "rop2"}, FILES, read=lambda ids: [c for c in chunks if c["metadata"]["drive_id"] in ids])
    assert material["exams"]["count"] == 1 and material["exams"]["multiple_choice"] == 1 and material["exams"]["exercises"] == 1
    messages, table = overview.build_messages("Aide-moi", "ROP", material, "fr")
    assert "1 past exams" in messages[-1].content and len(table) == 2
    nothing = {"passages": [], "outline": [], "exams": {**material["exams"], "count": 0}}
    assert "no past exam of this course" in overview.build_messages("Aide-moi", "ROP", nothing, "fr")[0][-1].content


def test_a_course_told_without_any_page_is_asked_again(course, fake_llm, monkeypatch):
    inside = named.find("le cours de ROP", FILES)
    monkeypatch.setattr(named, "find", lambda question, files=None: inside)
    chunk = make_chunk("a", "Programmation linéaire et simplexe.", drive_id="rop1", page=4)
    monkeypatch.setattr(overview, "gather", lambda ids: {"passages": [chunk], "outline": [], "exams": {"count": 0}})
    fake_llm.reply("<course>La programmation linéaire.</course>", "<course>La programmation linéaire [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("Aide-moi à comprendre le cours de ROP", "t", mode="tutor"))
    assert [s["page"] for s in result["sources"]] == [4] and len(fake_llm.requests) == 2


def test_revising_without_naming_a_course_asks_which_one_without_writing_anything(course, fake_llm, monkeypatch):
    monkeypatch.setattr(named, "courses", lambda files=None, most=8: ["ROP", "EFI"])
    say(fake_llm, _plan("overview"))
    result = asyncio.run(llm_chain.ask_async("comment on peut réviser ?", "t", mode="tutor"))
    assert result["policy"] == "overview" and "- ROP\n- EFI" in result["answer"] and len(fake_llm.requests) == 1


def test_a_notion_taken_for_a_whole_course_by_the_model_is_a_question(course, fake_llm):
    say(fake_llm, _plan("overview"), "<course>César décale [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("quels sont les algorithmes de chiffrement ?", "t", mode="tutor"))
    assert result["policy"] == "course" and result["sources"]


# ─── Small talk, and what the planner may not decide ────────────────

@pytest.mark.parametrize("message, language", [("comment cv ?", "fr"), ("Salut", "fr"), ("merci !", "fr"), ("How are you?", "en"),
                                               ("¡Gracias!", "es"), ("qui etes vous et qu'est ce que tu peux faire ?", "fr")])
def test_small_talk_is_answered_without_a_model(message, language):
    found = small_talk(message, "rag")
    words = {"fr": "cours|quiz|OStudy", "en": "course|quiz", "es": "curso|cuestionario"}[language]
    assert found and re.search(words, found)


@pytest.mark.parametrize("message", ["ok", "comment ça marche ?", "Merci, et le tri fusion ?", "1 + 1", "bonjour, c'est quoi un thread ?"])
def test_a_message_that_may_be_about_the_course_is_not_small_talk(message):
    assert small_talk(message, "rag") is None


def test_the_reply_to_an_offer_is_not_an_answer_to_check():
    offer = {"segments": [{"kind": "ask", "text": "Souhaites-tu voir un exemple ?"}], "state": {}}
    question = {"segments": [{"kind": "ask", "text": "Quelle lettre obtiens-tu ?"}], "state": {}}
    assert not tutor.asked_the_student(offer) and tutor.asked_the_student(question)


def test_a_bare_calculation_is_answered_without_the_passages(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<general>1 + 1 = 2.</general>")
    result = asyncio.run(llm_chain.ask_async("1 + 1", "t", mode="tutor"))
    assert result["policy"] == "off_course" and result["answer"] == "1 + 1 = 2." and not result["sources"]
    assert not tutor.is_a_sum("42") and not tutor.is_a_sum("x + 1")


# ─── An answer left empty ────────────────

def test_a_provider_that_answers_nothing_hands_over(fake_llm, keys):
    fake_llm.reply_for("groq", "").reply("Un fil d'exécution.")
    done = asyncio.run(client.chat("tutor", [{"role": "user", "content": "q"}]))
    assert done.content == "Un fil d'exécution." and done.usage["fallback_reason"] == "empty"
    seen = []
    streamed = asyncio.run(client.chat_stream("tutor", [{"role": "user", "content": "q"}], seen.append))
    assert streamed.content == seen[-1] == "Un fil d'exécution."


def test_an_empty_answer_kept_in_the_history_does_not_break_the_next_question():
    store.append_message("t", "human", "q", mode="tutor")
    store.append_message("t", "ai", "", mode="tutor")
    assert "q" in query_planner.render_history(store.get_history("t"))


# ─── Quizzes ────────────────

CHUNKS = {"C1": make_chunk("a", "Le lien symbolique contient un chemin.", drive_id="sgf", page=3)}


def _question(**fields):
    return {"question": "Que contient un lien symbolique ?", "choices": ["un chemin", "un i-nœud", "un bloc", "rien"], "answer": 0,
            "explanation": "e", "hint": "Pense à ce que suit le système pour l'ouvrir.", "source": "C1", **fields}


@pytest.mark.parametrize("source", ["C1", "[C1]", "C1, C4", "extrait C1"])
def test_the_source_is_read_however_the_model_writes_it(source):
    assert len(study.check_quiz({"questions": [_question(source=source)]}, CHUNKS, 5)) == 1


ORACLE = [{"type": "file", "id": "cf1", "name": "Cours Final.pdf"}]


@pytest.mark.parametrize("written, read", [
    ("**C1** et **C2** indiquent 94 questions.", "[C1][C2] indiquent 94 questions."), ("C2 précise la règle.", "[C2] précise la règle."),
    ("Les examens (C1-C2) et la suite (C2 suite).", "Les examens [C1][C2] et la suite [C2]."), ("[C1-C9]", "[C1-C9]"),
    ("C1 se charge à travers R.", "C1 se charge à travers R."), ("C9 précise la règle.", "C9 précise la règle.")])
def test_an_excerpt_named_as_the_subject_of_a_sentence_is_a_citation(written, read):
    assert bracket_bare_ids(written, {"C1": {}, "C2": {}}) == read


@pytest.mark.parametrize("planner", ["answer", "question"])
def test_material_asked_for_without_a_verb_is_not_an_answer(course, fake_llm, planner):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    text = "les questions QCM qui se répètent"
    say(fake_llm, {**_plan(planner), "standalone_question": text}, "<course>Voici [C1].</course>")
    assert asyncio.run(llm_chain.ask_async(text, "t", mode="tutor"))["policy"] != "check"
    assert not tutor.asks_for_material("HQVD") and not tutor.asks_for_material("Une file FIFO.")


def test_a_block_that_says_it_is_empty_is_not_shown():
    assert tutor.classify("<course>Non applicable.</course><general>On part de A.</general>", CHUNKS) == [("general", "On part de A.")]


@pytest.mark.parametrize("written, read", [
    ("Exercices 1 de C1, C2 et C3.", "Exercices 1 de [C1][C2][C3]."), ("Selon l'algorithme C1, on part de A.", "Selon l'algorithme [C1], on part de A."),
    ("Vu [C1, C2] puis [C3].", "Vu [C1, C2] puis [C3]."), ("L'algorithme C4.5 et C9.", "L'algorithme C4.5 et C9.")])
def test_an_id_that_no_excerpt_uses_as_a_word_names_an_excerpt(written, read):
    texts = {cid: {"text": "Le parcours en largeur."} for cid in ("C1", "C2", "C3", "C4")}
    assert bracket_bare_ids(written, texts) == read
    circuit = {cid: {"text": "Les condensateurs C1, C2 et C3 en série."} for cid in ("C1", "C2", "C3")}
    assert bracket_bare_ids("On charge C1 puis C2 et C3.", circuit) == "On charge C1 puis C2 et C3."


def test_a_course_answer_without_its_pages_is_asked_again(course, fake_llm):
    told = "Le chiffre de César décale chaque lettre du message d'un même nombre de places dans l'alphabet."
    say(fake_llm, _plan("question"), f"<course>{told}</course>", f"<course>{told} [C1]</course>")
    result = asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    assert result["sources"] and result["segments"][0]["kind"] == "course"
    say(fake_llm, _plan("question"), f"<course>{told}</course>", "")        # nothing better: the first one, as general
    result = asyncio.run(llm_chain.ask_async("C'est quoi César ?", "u", mode="tutor"))
    assert told in result["answer"] and not result["sources"]


@pytest.mark.parametrize("question, found", [
    ("Aide-moi à comprendre le cours de ROP et les examens pour se cours, afin de se préparer", {"rop1", "rop2"}),
    ("Aide-moi pour le cours de se", {"se1"}), ("Que couvre le cours SE ?", {"se1"})])
def test_a_small_word_is_not_the_name_of_a_course(question, found):
    files = [*FILES, _file("se1", "SE_OUATIK/Chap5_Shell_Pr_Ouatik.pdf")]
    assert set(named.find(question, files).drive_ids) == found


def test_an_example_that_copies_the_answer_is_written_again(course, fake_llm):
    told = "Le chiffre de César décale chaque lettre du message d'un même nombre de places dans l'alphabet [C1]."
    say(fake_llm, _plan("question"), f"<course>{told}</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    say(fake_llm, f"<course>{told}</course>", "<general>Avec 3 : A devient D, B devient E.</general>")
    result = asyncio.run(llm_chain.ask_async("Un exemple", "t", mode="tutor", move="example"))
    assert result["answer"] == "Avec 3 : A devient D, B devient E."


def test_a_file_name_or_a_number_is_not_cut_at_its_dot():
    pieces = tutor.classify("Voir QCM_21.pdf et 3.5 points. Le cours le dit [C1]. Fin !", CHUNKS)
    assert pieces == [("general", "Voir QCM_21.pdf et 3.5 points."), ("course", "Le cours le dit [C1]."), ("general", "Fin !")]


@pytest.mark.parametrize("written, shown", [
    ("Que contient un lien symbolique selon l'extrait C1 ?", "Que contient un lien symbolique ?"),
    ("Selon l'extrait C1, que contient un lien symbolique ?", "Que contient un lien symbolique ?"),
    ("Que contient un lien symbolique selon les cours ?", "Que contient un lien symbolique ?"),
    ("What does a symbolic link hold according to excerpt C1?", "What does a symbolic link hold ?")])
def test_a_source_said_in_the_question_becomes_its_source(written, shown):
    data = study._add_missing_sources({"questions": [_question(question=written, source=None)]}, CHUNKS)
    kept = study.check_quiz(data, CHUNKS, 5)
    assert kept[0]["question"] == shown and kept[0]["source"]["page"] == 3


def test_questions_without_any_source_are_asked_again(fake_llm, documents):
    unknown = {"question": "Que fait un commutateur Ethernet ?", "choices": ["relier des stations", "router", "chiffrer"], "answer": 0}
    fake_llm.reply({"questions": [{**unknown, "question": f"{unknown['question']} {i}"} for i in range(4)]}, QUIZ)
    made = asyncio.run(study.make_study("quiz", None, scope.resolve(ORACLE)))
    assert len(made.questions) == 2 and "Every item needs" in fake_llm.requests[1]["messages"][-1]["content"]


def test_a_source_left_out_is_found_by_the_words_of_the_answer(fake_llm, documents):
    fake_llm.reply({"questions": [{"question": "Quel objet Oracle genere des numeros uniques ?", "choices": ["une sequence", "un index", "une vue"],
                                   "answer": 0, "source": None}] + [{"question": f"Que fait un pont {i} ?", "choices": ["a", "b", "c"], "answer": 0}
                                                                    for i in range(3)]})
    made = asyncio.run(study.make_study("quiz", None, scope.resolve(ORACLE)))
    assert [q["source"]["page"] for q in made.questions] == [5] and len(fake_llm.requests) == 1


def test_a_hint_that_gives_the_answer_is_dropped_the_question_kept():
    kept = study.check_quiz({"questions": [_question(), _question(question="Q2 ?", hint="C'est un chemin vers le fichier.")]}, CHUNKS, 5)
    assert kept[0]["hint"].startswith("Pense") and "hint" not in kept[1]


@pytest.mark.parametrize("question", ["Quel élément n'est pas mentionné dans l'extrait C1 ?", "Selon le document, que contient un lien ?"])
def test_a_question_that_needs_the_excerpt_is_dropped(question):
    assert study.check_quiz({"questions": [_question(question=question)]}, CHUNKS, 5) == []


def test_a_question_with_two_right_choices_is_dropped_by_the_second_reading(fake_llm):
    questions = study.check_quiz({"questions": [_question(), _question(question="Q2 ?"), _question(question="Q3 ?")]}, CHUNKS, 5)
    letter = [chr(65 + q["answer"]) for q in questions]
    other = next(c for c in "ABCD" if c != letter[1])
    fake_llm.reply({"answers": [{"question": 1, "correct": [letter[0]]}, {"question": 2, "correct": [letter[1], other]}]})
    assert asyncio.run(study.keep_sound_questions(questions, CHUNKS)) == [questions[0], questions[2]]     # 3: not judged, kept
    shown = fake_llm.requests[0]["messages"][-1]["content"]
    assert "Le lien symbolique contient un chemin." in shown and '"answer"' not in shown
    fake_llm.reply(RuntimeError("down"))
    assert len(asyncio.run(study.keep_sound_questions(questions, CHUNKS))) == 3


def test_a_quiz_that_lost_questions_is_completed_on_other_notions(fake_llm, documents, monkeypatch):
    monkeypatch.setattr(study, "VERIFY_QUIZ", True)
    first, second = QUIZ["questions"][0], QUIZ["questions"][1]
    fake_llm.reply({"questions": [first, {"question": "x ?"}, {"question": "y ?"}]}, {"answers": []}, {"questions": [first, second]}, {"answers": []})
    made = asyncio.run(study.make_study("quiz", None, scope.resolve(ORACLE), 2))
    assert [q["question"] for q in made.questions] == [first["question"], second["question"]]
    assert first["question"] in fake_llm.requests[2]["messages"][-1]["content"] and len(fake_llm.requests) == 4


def test_one_missing_comma_does_not_lose_the_whole_quiz():
    broken = '{"questions": [{"question": "a", "answer": 1}, {"question": "b" "answer": 2}, {"question": "c", "answer": 0}]}'
    assert [q["question"] for q in study.read_json(broken)["questions"]] == ["a", "c"]
    with pytest.raises(ValueError):
        study.read_json("no json")


# ─── Notions ────────────────

@pytest.mark.parametrize("text, expected", [
    ("Quelquesapplications", "Quelques applications"),
    ("Algorithme de marquage et exploration en profondeur12345671Pile4", "Algorithme de marquage et exploration en profondeur"),
    ("𝜆஺𝜆஻𝜆 = 0", None), ("f(x) = 3x + 2y - 4z", None), ("où x est la variable", None),
])
def test_a_heading_is_read_again_or_left_out(text, expected):
    chunks = [make_chunk("a", f"{text}\nquelques mots et applications du cours", source="ROP.pdf", page=2, drive_id="r")]
    assert [name for _, name in notions.outline(chunks)] == ([expected] if expected else [])


def test_a_passage_without_a_notion_takes_the_name_of_its_document_not_a_formula():
    source = {"drive_id": "absent", "page": 1, "file": "ROP_cours_1.pdf", "excerpt": "𝜆஺𝜆஻𝜆 = 0\nla suite"}
    with learner_store._connect() as conn:
        assert "ROP" in learner_store._notion(conn, source)

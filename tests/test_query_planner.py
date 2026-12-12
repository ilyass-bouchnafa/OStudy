import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.retrieval import query_planner, query_processor
from src.retrieval.query_planner import plan_query, render_history
from tests.conftest import make_chunk

HISTORY = [{"role": "user", "content": "Qu'est-ce que le filtre median ?"},
           {"role": "assistant", "content": "Un filtre non lineaire qui remplace chaque pixel par la mediane."}]


@pytest.fixture
def groq(fake_llm):
    """The planner will answer `content` (dict sent as JSON, or raw text)."""
    def install(content):
        return fake_llm.reply(content)
    return install


def test_no_history_and_no_expansion_means_no_llm_call():
    # any call to the LLM would raise an error (no fake provider installed)
    plan = asyncio.run(plan_query("Qu'est-ce que le filtre median ?", None, False, False))
    assert plan.standalone_question == "Qu'est-ce que le filtre median ?"
    assert plan.llm_called is False


def test_followup_question_is_rewritten_with_the_history(groq):
    client = groq({"standalone_question": "Quels sont les inconvenients du filtre median ?", "language": "fr"})

    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, False, False))

    assert plan.standalone_question == "Quels sont les inconvenients du filtre median ?"
    assert plan.rewritten is True and plan.language == "fr"
    assert "Qu'est-ce que le filtre median ?" in client.prompts[0]


def test_only_requested_fields_are_asked(groq):
    client = groq({"standalone_question": "q"})
    asyncio.run(plan_query("q", HISTORY, use_multi_query=False, use_hyde=False))
    assert '"queries"' not in client.prompts[0] and '"hypothetical_passage"' not in client.prompts[0]


def test_queries_are_cleaned_and_hyde_kept(groq, monkeypatch):
    monkeypatch.setattr(query_planner, "MULTI_QUERY_COUNT", 2)
    groq({"standalone_question": "Filtre median", "language": "fr",
          "queries": ["1. filtre median bruit", "- Filtre median", "filtre median bruit", "median filter", "extra"],
          "hypothetical_passage": "  Le filtre median est un filtre non lineaire...  "})

    plan = asyncio.run(plan_query("Filtre median", None, True, True))

    assert plan.queries == ["filtre median bruit", "median filter"]  # numbering, duplicate and question removed
    assert plan.hypothetical_passage == "Le filtre median est un filtre non lineaire..."
    assert plan.rewritten is False


def test_invalid_json_falls_back_to_the_raw_question(groq):
    groq("pas du json")
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, True, True))
    assert plan.standalone_question == "Et ses inconvenients ?"
    assert plan.error and plan.queries == [] and plan.hypothetical_passage is None


def test_render_history_accepts_dicts_and_langchain_messages():
    long_answer = "mot " * 200
    text = render_history([HumanMessage(content="Question ?"), AIMessage(content=long_answer)])
    assert text.startswith("Etudiant : Question ?\nAssistant : mot")
    assert text.endswith("...") and len(text) < 500
    assert render_history(HISTORY).splitlines()[0] == "Etudiant : Qu'est-ce que le filtre median ?"


def test_hyde_passage_is_searched_dense_only_and_standalone_question_is_used(groq, monkeypatch):
    groq({"standalone_question": "inconvenients du filtre median", "queries": ["limites filtre median"],
          "hypothetical_passage": "Passage invente sur le filtre median."})
    searches = []
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, use_sparse=True, drive_ids=None: searches.append((query, use_sparse)) or [make_chunk(query)])

    result = asyncio.run(query_processor.advanced_retrieve_async("Et ses inconvenients ?", k=5, history=HISTORY))

    assert sorted(searches) == sorted([("inconvenients du filtre median", True), ("limites filtre median", True),
                                       ("Passage invente sur le filtre median.", False)])
    assert result.plan.rewritten is True
    assert len(result.chunks) == 3


def test_whitespace_normalisation_is_not_counted_as_a_rewrite(groq):
    groq({"standalone_question": "Quel processus s'active a chaque COMMIT ?"})
    plan = asyncio.run(plan_query("Quel processus s'active a chaque COMMIT\xa0?", HISTORY, False, False))
    assert plan.rewritten is False


class JsonValidateFailed(Exception):
    """Groq's 400 error: the refused output is in body.error.failed_generation."""

    def __init__(self, failed_generation):
        super().__init__("json_validate_failed")
        self.body = {"error": {"code": "json_validate_failed", "failed_generation": failed_generation}}


def failing_groq(fake_llm, failed_generation):
    fake_llm.reply(JsonValidateFailed(failed_generation))


# Real outputs (followup_11 in both runs of the A/B, multipart_03): the HyDE
# passage is closed with '"]' or '.}}'
@pytest.mark.parametrize("ending", ['"]', '.}}'])
def test_badly_closed_json_is_salvaged(fake_llm, ending):
    failing_groq(fake_llm, '{"standalone_question":"Quels sont les inconvénients du DFS ?","language":"fr",'
                              '"queries":["DFS inconvénients","DFS disadvantages"],'
                              '"hypothetical_passage":"Le DFS consomme\nde la mémoire.' + ending)
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, True, True))
    assert plan.standalone_question == "Quels sont les inconvénients du DFS ?"
    assert plan.language == "fr" and plan.queries == ["DFS inconvénients", "DFS disadvantages"]
    assert plan.salvaged and plan.rewritten and plan.error is None


def test_unsalvageable_output_falls_back_to_the_raw_question(fake_llm):
    failing_groq(fake_llm, '{"language":"fr"')
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, True, True))
    assert plan.standalone_question == "Et ses inconvenients ?" and plan.error


@pytest.mark.parametrize("question, expected", [
    # a real user question (2026-12-01) and forms of the test set
    ("C'est quoi un systeme d'exploitation, une memoire et un CPU ? et par quel algorithme en fait "
     "l'ordonnancement avec l'explication ?", True),
    ("Qu'est-ce qu'un i-noeud et quel est le role du SYSDBA dans Oracle ?", True),
    ("1) Objectifs d'un curseur explicite ? 2) Parametres de la commande find ?", True),
    ("What is the Operate Palette in NiFi and what actions can you perform with it?", True),
    ("C'est quoi une mémoire ? les types de mémoire étudier avec explication", True),
    ("C'est quoi une mémoire ?  ", False),
    ("Qu'est-ce qu'un thread ? Merci", False),
    ("Quels sont les algorithmes d'ordonnancement et leur explication ?", False),
    ("Quelle est la difference entre un processus et un thread ?", False),
])
def test_multipart_detection(question, expected):
    assert query_planner.looks_multipart(question) is expected


def test_multipart_question_is_split_and_each_part_searched(groq, monkeypatch):
    client = groq({"standalone_question": "q", "language": "fr",
                   "sub_questions": ["Qu'est-ce qu'un i-noeud ?", "Quel est le role du SYSDBA dans Oracle ?",
                                     "  qu'est-ce qu'un i-noeud ?  "]})
    searches = []
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, use_sparse=True, drive_ids=None: searches.append(query) or [make_chunk(query)])

    result = asyncio.run(query_processor.advanced_retrieve_async(
        "Qu'est-ce qu'un i-noeud et quel est le role du SYSDBA ?", k=5, use_multi_query=False, use_hyde=False))

    assert "sub_questions" in client.prompts[0]
    assert result.plan.sub_questions == ["Qu'est-ce qu'un i-noeud ?", "Quel est le role du SYSDBA dans Oracle ?"]
    assert searches == result.plan.sub_questions        # one search per part, not the whole question
    assert [sub for sub, _ in result.groups] == result.plan.sub_questions


def test_a_single_sub_question_is_not_a_split(groq, monkeypatch):
    groq({"standalone_question": "q", "sub_questions": ["Seule partie ?"]})
    monkeypatch.setattr(query_processor, "hybrid_search", lambda query, k, use_sparse=True, drive_ids=None: [make_chunk(query)])
    result = asyncio.run(query_processor.advanced_retrieve_async(
        "Quel role joue le SE et quelles sont ses fonctions ?", k=5, use_multi_query=False, use_hyde=False))
    assert result.groups == [] and result.plan.sub_questions == []


def test_simple_question_does_not_call_the_planner(fake_llm, monkeypatch):
    monkeypatch.setattr(query_processor, "hybrid_search", lambda query, k, use_sparse=True, drive_ids=None: [make_chunk(query)])
    result = asyncio.run(query_processor.advanced_retrieve_async(
        "Quels sont les algorithmes d'ordonnancement ?", k=5, use_multi_query=False, use_hyde=False))
    assert result.plan.llm_called is False and result.groups == [] and fake_llm.requests == []


def test_the_tutor_planner_runs_on_a_first_message_and_gives_the_intent(groq):
    client = groq({"standalone_question": "Code le mot OUI avec un décalage de 10.", "language": "fr",
                   "intent": "exercise"})
    plan = asyncio.run(plan_query("Code le mot OUI avec un décalage de 10.", None, False, False, tutor=True))
    assert plan.llm_called and plan.intent == "exercise"
    assert '"intent"' in client.prompts[0] and '"in_course"' in client.prompts[0]


@pytest.mark.parametrize("raw", ["solve", "", None, 3, "EXERCISE "])
def test_an_intent_outside_the_list_is_dropped(groq, raw):
    groq({"standalone_question": "q", "intent": raw})
    plan = asyncio.run(plan_query("q", None, False, False, tutor=True))
    assert plan.intent == ("exercise" if raw == "EXERCISE " else None)


def test_the_course_planner_never_asks_for_an_intent(groq):
    client = groq({"standalone_question": "Quels sont ses inconvenients ?", "language": "fr", "intent": "help"})
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, False, False))
    assert plan.intent is None and '"intent"' not in client.prompts[0]


@pytest.mark.parametrize("question", [
    "ما هي شفرة قيصر، وما هو مبدأ كيركهوف في التشفير؟",
    "ما الفرق بين العنوان المنطقي والعنوان الفيزيائي، وكيف تعمل الخدمات المصغرة؟",
    "ما هو KNN؟ ما هي المسافة الإقليدية؟",
    "¿Qué es la búsqueda de coste uniforme y qué es la matriz de confusión?",
    "¿Qué contiene un i-nodo y cómo funciona Elasticsearch?",
    "¿Qué es un proceso? ¿Y un hilo?",
])
def test_arabic_and_spanish_multipart_questions_are_detected(question):
    assert query_planner.looks_multipart(question)


@pytest.mark.parametrize("question", ["ما هي شفرة قيصر؟", "¿Qué es el cifrado César?", "Il y a combien de blocs ?"])
def test_single_arabic_and_spanish_questions_are_not_split(question):
    assert not query_planner.looks_multipart(question)


@pytest.mark.parametrize("raw, question, expected", [
    ("course", "Compute the average waiting time with First Come First Served.", "en"),
    ("course", "¿Cuál es la diferencia entre un proceso y un hilo?", "es"),
    ("course", "ما هي شفرة قيصر؟", "ar"),
    (None, "Quelle est la différence entre un processus et un thread ?", "fr"),
    ("fr", "Compute the average waiting time for three processes that arrive at time 0.", "en"),
    ("en-US", "PCB or TCB ?", "en"),
    ("course", "PCB ?", None),
])
def test_a_language_that_is_not_one_is_read_from_the_question(groq, raw, question, expected):
    groq({"standalone_question": question, "language": raw, "intent": "question"})
    assert asyncio.run(plan_query(question, None, False, False, tutor=True)).language == expected


def test_the_language_asked_for_the_answers_has_its_own_name(groq):
    client = groq({"standalone_question": "q", "profile_hint": {"question": "answers_in", "value": "course"}})
    plan = asyncio.run(plan_query("Réponds dans la langue du cours", None, False, False, tutor=True))
    assert plan.profile_hint == {"question": "language", "value": "course"}
    assert client.prompts[0].count("\"language\"") == 1

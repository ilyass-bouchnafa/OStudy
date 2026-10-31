import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.retrieval import query_planner, query_processor
from src.retrieval.query_planner import plan_query, render_history
from tests.conftest import make_chunk

HISTORY = [{"role": "user", "content": "Qu'est-ce que le filtre median ?"},
           {"role": "assistant", "content": "Un filtre non lineaire qui remplace chaque pixel par la mediane."}]


class FakeGroq:
    """Client AsyncGroq factice : renvoie `content` et enregistre les prompts."""

    def __init__(self, content):
        self.prompts, outer = [], self

        class Completions:
            async def create(self, model, messages, **kwargs):
                outer.prompts.append(messages[-1]["content"])

                class Message:
                    pass

                message = Message()
                message.content = content if isinstance(content, str) else json.dumps(content)

                class Choice:
                    pass

                choice = Choice()
                choice.message = message

                class Response:
                    choices = [choice]
                return Response()

        class Chat:
            completions = Completions()

        self.chat = Chat()


@pytest.fixture
def groq(monkeypatch):
    def install(content):
        client = FakeGroq(content)
        monkeypatch.setattr(query_planner, "_get_client", lambda: client)
        return client
    return install


def test_no_history_and_no_expansion_means_no_llm_call(monkeypatch):
    monkeypatch.setattr(query_planner, "_get_client", None)  # tout appel leverait TypeError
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

    assert plan.queries == ["filtre median bruit", "median filter"]  # numerotation, doublon et question retires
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
                        lambda query, k, use_sparse=True: searches.append((query, use_sparse)) or [make_chunk(query)])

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
    """Erreur 400 de Groq : la sortie refusee est dans body.error.failed_generation."""

    def __init__(self, failed_generation):
        super().__init__("json_validate_failed")
        self.body = {"error": {"code": "json_validate_failed", "failed_generation": failed_generation}}


def failing_groq(monkeypatch, failed_generation):
    class Completions:
        async def create(self, **kwargs):
            raise JsonValidateFailed(failed_generation)

    class Client:
        class chat:
            completions = Completions()

    monkeypatch.setattr(query_planner, "_get_client", lambda: Client())


# Sorties reelles (followup_11 aux deux executions de l'A/B, multipart_03) :
# le passage HyDE est ferme par '"]' ou '.}}'
@pytest.mark.parametrize("ending", ['"]', '.}}'])
def test_badly_closed_json_is_salvaged(monkeypatch, ending):
    failing_groq(monkeypatch, '{"standalone_question":"Quels sont les inconvénients du DFS ?","language":"fr",'
                              '"queries":["DFS inconvénients","DFS disadvantages"],'
                              '"hypothetical_passage":"Le DFS consomme\nde la mémoire.' + ending)
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, True, True))
    assert plan.standalone_question == "Quels sont les inconvénients du DFS ?"
    assert plan.language == "fr" and plan.queries == ["DFS inconvénients", "DFS disadvantages"]
    assert plan.salvaged and plan.rewritten and plan.error is None


def test_unsalvageable_output_falls_back_to_the_raw_question(monkeypatch):
    failing_groq(monkeypatch, '{"language":"fr"')
    plan = asyncio.run(plan_query("Et ses inconvenients ?", HISTORY, True, True))
    assert plan.standalone_question == "Et ses inconvenients ?" and plan.error

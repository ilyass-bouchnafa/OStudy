"""
src/retrieval/query_planner.py

Prepares the search in ONE LLM call.

Measured problem (baseline of 2026-10-27): follow-up questions ("Et ses
inconvenients ?") got a Recall@10 of 0.556, against 0.918 for standalone
questions. The search received the raw question, without the history: there
is nothing to look for in "Et ses inconvenients ?". The reranker, too,
judged the relevance against that empty question.

A single structured call (JSON output) covers the rewriting, the query
variants and the HyDE passage:
  - standalone_question: the question made standalone (references resolved
    with the history); it is the one searched AND given to the reranker;
  - language: language of the question (the code imposes the language of the
    answer from it);
  - queries: short variants for the search (if multi-query);
  - hypothetical_passage: a "course" passage that would answer the question
    (if HyDE), used in DENSE search only: 100 invented words have no place in
    a BM25 lexical index;
  - sub_questions: a question with several parts ("C'est quoi un SE, une
    memoire et un CPU ? et par quel algorithme...") split into standalone
    sub-questions, each searched and reranked on its own; asked only when
    looks_multipart() triggers.

No call when there is neither a history nor an expansion requested. Invalid
JSON: the fields are recovered from the refused output (_salvage). On failure
(network, nothing recoverable), fallback to the question as it is: the search
always works, in degraded mode; the error is kept in the plan (visible in the
evaluation trace).
"""

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from src.config import MAX_SUB_QUESTIONS, MULTI_QUERY_COUNT, PLANNER_MAX_TOKENS
from src.llm import client as llm
from src.llm.client import parse_json_object

logger = logging.getLogger(__name__)

HISTORY_TURNS = 3
HISTORY_ANSWER_CHARS = 400

@dataclass
class QueryPlan:
    standalone_question: str
    language: Optional[str] = None
    queries: list[str] = field(default_factory=list)
    hypothetical_passage: Optional[str] = None
    rewritten: bool = False          # the question was rewritten with the history
    llm_called: bool = False
    error: Optional[str] = None
    salvaged: bool = False           # invalid JSON, fields recovered (see _salvage)
    sub_questions: list[str] = field(default_factory=list)  # >= 2, else empty
    intent: Optional[str] = None     # Tutor mode only (INTENTS); None = not asked or unreadable
    # Tutor mode: what the student explicitly says about themselves, {"question", "value"} taken from the closed
    # choices of the questionnaire (src/learner_store.py); None = nothing
    profile_hint: Optional[dict] = None
    # The standalone question in the language of the documents, when the student writes in another one
    # (src/retrieval/translate.py): searched and reranked too
    course_query: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


def render_history(history) -> str:
    """
    Last turns of the history, as text. Accepts langchain messages (type
    attribute: human / ai) or dicts {"role": user|assistant}.
    The answers are truncated: only the topic matters to resolve a reference,
    not the full answer.
    """
    lines = []
    for message in list(history)[-2 * HISTORY_TURNS:]:
        role = getattr(message, "type", None) or message.get("role")
        content = message.content if hasattr(message, "content") else message.get("content", "")
        if role in ("human", "user"):
            lines.append(f"Etudiant : {content}")
        else:
            content = " ".join(content.split())
            lines.append(f"Assistant : {content[:HISTORY_ANSWER_CHARS]}"
                         f"{'...' if len(content) > HISTORY_ANSWER_CHARS else ''}")
    return "\n".join(lines)


# "et à quoi sert", "et c'est quoi", "y para qué": 2 mixed questions of 10 were not split without them
_INTERROGATIVE = (r"(?:quel(?:le)?s?|comment|pourquoi|que|qu['’]|quand|o[uù]|combien|par quel(?:le)?s?|en quoi|"
                  r"[àa] quoi|c['’]est quoi|para qu[ée]|what['’]s|"
                  r"what|how|why|which|who|when|where|"
                  r"qu[ée]|c[óo]mo|por qu[ée]|cu[áa]l(?:es)?|cu[áa]ndo|d[óo]nde|cu[áa]nt[oa]s?|qui[ée]n(?:es)?)")
# Arabic question words, after the conjunction "و" attached or not ("وما هو", "و كيف")
_ARABIC_INTERROGATIVE = r"(?:ما|ماذا|كيف|لماذا|متى|أين|هل|كم|أي|ما هو|ما هي)"
_MULTIPART = [
    re.compile(r"[?؟].*[?؟]", re.DOTALL),                              # two question marks (Arabic one included)
    # A question, then a second request without "?": "C'est quoi une memoire ? les
    # types de memoire etudies avec explication". When it is not split, the
    # reranker scores the whole sentence below the refusal threshold although the
    # right pages are found.
    re.compile(r"[?؟]\s*\S+(?:\s+\S+){2,}"),
    re.compile(r"(?:^|\s)1\s*[).].*(?:^|\s)2\s*[).]", re.DOTALL),     # 1) ... 2)
    re.compile(rf"\s(?:et|and|y)\s+{_INTERROGATIVE}\b", re.IGNORECASE),  # "..., et quels sont", "and how", "y cómo"
    re.compile(rf"(?:^|[\s،,])و\s?{_ARABIC_INTERROGATIVE}(?=\s|$)"),      # "...، وما هو"
]


def looks_multipart(question: str) -> bool:
    """
    LLM-free detector of questions with several parts: only decides whether the
    planner must be called to split them. Measured (82-question set): 8/8
    multipart detected; 14/74 others triggered, almost all of them real double
    questions ("Quel role joue le SE et quelles sont ses trois fonctions ?");
    the planner does not split the others.
    """
    return any(pattern.search(question) for pattern in _MULTIPART)


# What the student wants in Tutor mode (the tutor's router chooses its policy from it)
INTENTS = ("question", "exercise", "help", "answer", "in_course", "overview", "memory")
_INTENT_FIELD = (
    '"intent": ce que veut l\'etudiant, UNE valeur parmi : "question" (comprendre une notion, une definition), '
    '"exercise" (il donne un exercice ou un enonce a resoudre), "help" (il est bloque ou demande une autre '
    'explication : plus simple, un exemple, un indice), "answer" (il repond a une question que le tuteur vient de '
    'lui poser), "in_course" (il demande seulement si une notion est dans son cours), "overview" (il veut comprendre, '
    'resumer ou reviser un cours ou un document entier, savoir comment reviser, quoi preparer, ou comment sont les examens), "memory" (il demande ce que '
    "l'application sait de lui). Si le dernier message de l'assistant pose une question a l'etudiant et que CE "
    'message y repond (souvent court, sans point d\'interrogation : « Un arbre binaire. », « 42 secondes. »), c\'est '
    '"answer", meme si la reponse est fausse. Un nouvel enonce a resoudre est "exercise", pas "help". Pour '
    '"in_course", standalone_question est la notion seule, sans « est-ce dans mon cours » (ex. « le tri rapide »)'
)

# "answers_in" is the questionnaire's "language": under that name, the model wrote
# its value over the language of the question ("language": "course", 53 plans of 57)
_PROFILE_FIELD = (
    '"profile_hint": si, dans CE message, l\'etudiant dit explicitement une de ces choses sur lui, '
    '{"question": ..., "value": ...} ; sinon null. "level" : "middle_school" (college), "high_school" (lycee, '
    'terminale), "undergraduate" (licence, bac+1 a bac+3), "graduate_or_vocational" (master, bac+4 et plus, '
    'formation pro) ; "goal" : "exam_soon" (un examen bientot), "catch_up" (rattraper des bases) ; "length" : '
    '"short" (il demande des reponses plus courtes), "detailed" (il demande plus de details) ; "answers_in" : '
    '"course" (il veut les reponses dans la langue du cours). Rien d\'autre : jamais l\'age, la sante, la famille, '
    "les emotions ou les notes"
)

_SYSTEM = (
    "Tu prepares la recherche documentaire d'un assistant qui repond aux questions d'un etudiant "
    "a partir de ses propres cours. Tu reponds uniquement en JSON."
)


def _build_prompt(question: str, history_text: str, use_multi_query: bool, use_hyde: bool,
                  decompose: bool = False, tutor: bool = False) -> str:
    fields = [
        '"standalone_question": la question reecrite pour etre comprehensible SANS l\'historique '
        "(remplace les pronoms et ellipses par ce qu'ils designent) ; recopie-la telle quelle si elle "
        "est deja autonome ; garde sa langue et son sens, n'ajoute aucune information",
        '"language": code ISO 639-1 de la langue de la question (fr, en, ar...)',
    ]
    if use_multi_query:
        fields.append(f'"queries": {MULTI_QUERY_COUNT} formulations courtes et differentes pour un moteur de '
                      "recherche (mots-cles, synonymes techniques, terme anglais si courant), sans numerotation")
    if use_hyde:
        fields.append('"hypothetical_passage": un passage de 80 a 120 mots, style support de cours, qui '
                      "repondrait a la question autonome")
    if decompose:
        fields.append(f'"sub_questions": si la question porte sur plusieurs sujets ou demande plusieurs choses '
                      f"distinctes, la liste de ces sous-questions (2 a {MAX_SUB_QUESTIONS}), chacune autonome et "
                      "complete (repete le sujet au lieu d'un pronom), dans la langue de la question ; sinon []")
    if tutor:
        fields.extend([_INTENT_FIELD, _PROFILE_FIELD])
    history_block = f"HISTORIQUE (du plus ancien au plus recent) :\n{history_text}\n\n" if history_text else ""
    return (f"{history_block}QUESTION : {question}\n\n"
            "Produis un objet JSON avec les cles suivantes :\n- " + "\n- ".join(fields))


def _clean_queries(raw, standalone: str) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen, queries = {standalone.strip().lower()}, []
    for query in raw:
        if not isinstance(query, str):
            continue
        query = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", query).strip()
        if query and query.lower() not in seen:
            seen.add(query.lower())
            queries.append(query)
    return queries[:MULTI_QUERY_COUNT]


def _clean_sub_questions(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen, subs = set(), []
    for sub in raw:
        if isinstance(sub, str) and sub.strip() and _normalized(sub) not in seen:
            seen.add(_normalized(sub))
            subs.append(sub.strip())
    return subs[:MAX_SUB_QUESTIONS] if len(subs) >= 2 else []


async def plan_query(question: str, history=None, use_multi_query: bool = True,
                     use_hyde: bool = True, decompose: bool = False, tutor: bool = False) -> QueryPlan:
    """
    decompose: ask for sub-questions (question detected as multi-part).
    tutor: Tutor mode, the plan also gives the student's intent; called for each
    message, the first one included (it is often the exercise itself).
    """
    history_text = render_history(history) if history else ""
    if not tutor and not history_text and not use_multi_query and not use_hyde and not decompose:
        return QueryPlan(standalone_question=question)

    try:
        completion = await llm.chat(
            "planner",
            [{"role": "system", "content": _SYSTEM},
             {"role": "user", "content": _build_prompt(question, history_text, use_multi_query, use_hyde, decompose,
                                                       tutor)}],
            json_mode=True,
            reasoning_effort="low",
            max_tokens=PLANNER_MAX_TOKENS,
            temperature=0,   # same rewriting from one run to the next
            max_retries=2,
        )
        data = _parse_plan(completion.content)
    except Exception as e:  # fallback: the search must work even without an LLM
        data = _salvage(e)
        if data is None:
            logger.warning(f"query planning failed, raw question used: {e}")
            return QueryPlan(standalone_question=question, language=question_language(question), llm_called=True,
                             error=f"{type(e).__name__}: {e}")
        logger.info("invalid planning JSON, fields recovered from failed_generation")

    standalone = data.get("standalone_question")
    standalone = standalone.strip() if isinstance(standalone, str) and standalone.strip() else question
    passage = data.get("hypothetical_passage") if use_hyde else None
    return QueryPlan(
        standalone_question=standalone,
        language=(question_language(question, lead=2) or _clean_language(data.get("language"))
                  or question_language(question)),
        queries=_clean_queries(data.get("queries"), standalone) if use_multi_query else [],
        hypothetical_passage=passage.strip() if isinstance(passage, str) and passage.strip() else None,
        rewritten=bool(history_text) and _normalized(standalone) != _normalized(question),
        llm_called=True,
        salvaged=bool(data.get("_salvaged")),
        sub_questions=_clean_sub_questions(data.get("sub_questions")) if decompose else [],
        intent=_clean_intent(data.get("intent")) if tutor else None,
        profile_hint=_clean_profile_hint(data.get("profile_hint")) if tutor else None,
    )


_LANGUAGE_RE = re.compile(r"^([a-z]{2})(?:[-_][a-z]{2,4})?$")


def _clean_language(raw) -> Optional[str]:
    """An ISO 639-1 code ("fr", "en-US" -> "en"); any other word = None."""
    match = _LANGUAGE_RE.match(raw.strip().lower()) if isinstance(raw, str) else None
    return match.group(1) if match else None


_ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
# Words found in one of these languages only
_LANGUAGE_WORDS = {
    "fr": {"le", "les", "des", "est", "une", "un", "du", "dans", "pour", "quelle", "quel", "quels", "quelles", "c", "qu",
           "comment", "pourquoi", "et", "sont", "avec", "sur", "je", "ce", "moi", "explique", "au", "aux"},
    "en": {"the", "is", "are", "of", "and", "what", "how", "why", "which", "does", "do", "to", "in", "with", "they",
           "this", "explain", "between", "my", "i", "it", "for", "when"},
    "es": {"el", "los", "las", "es", "una", "del", "qué", "cómo", "cuál", "cuáles", "por", "para", "y", "son", "con",
           "explica", "entre", "mi", "cuando", "al", "lo", "me", "más", "pero", "está", "están", "esta", "este",
           "hay", "según", "también", "ejercicio", "palabra", "cambios", "entiendo", "explicas"},
}


def question_language(question: str, lead: int = 1) -> Optional[str]:
    """
    Language of a question from its script and its function words; None when they
    do not tell (fewer than `lead` words more than the next language). Read before
    the model's answer when it is clear: the planner, whose prompt is in French,
    gave "fr" to questions in English.
    """
    if len(_ARABIC_RE.findall(question)) * 2 > sum(c.isalpha() for c in question):
        return "ar"
    words = re.findall(r"[^\W\d_]+", question.lower())
    scores = sorted(((sum(w in known for w in words), lang) for lang, known in _LANGUAGE_WORDS.items()), reverse=True)
    return scores[0][1] if scores[0][0] - scores[1][0] >= lead else None


def _clean_profile_hint(raw) -> Optional[dict]:
    """A closed answer of the questionnaire that may be deduced; anything else = None."""
    from src.learner_store import DEDUCED_FROM_WORDS, QUESTIONS
    if not isinstance(raw, dict):
        return None
    question, value = raw.get("question"), raw.get("value")
    if question == "answers_in":
        question = "language"
    if question not in DEDUCED_FROM_WORDS or value not in QUESTIONS[question]:
        return None
    return {"question": question, "value": value}


def _clean_intent(raw) -> Optional[str]:
    """One of INTENTS; any other answer = None (the tutor treats it as a question)."""
    value = raw.strip().lower() if isinstance(raw, str) else None
    return value if value in INTENTS else None


_JSON_STRING = r'"((?:[^"\\]|\\.)*)"'


def _decode(json_string_body: str) -> str:
    return json.loads(f'"{json_string_body}"', strict=False)


def _parse_plan(text: str) -> dict:
    """
    Output of the planner. In JSON mode, the provider guarantees an object;
    without it (a model that does not support it), the text may be badly closed:
    same recovery as for a refused output.
    """
    try:
        return parse_json_object(text)
    except ValueError:
        data = _salvage_text(text)
        if data is None:
            raise
        return data


def _salvage(error: Exception) -> Optional[dict]:
    """
    Groq refuses a malformed JSON output (400 json_validate_failed) but returns
    it in `failed_generation`. Measured (prompt A/B of 2026-10-31): gpt-oss-20b
    sometimes closes the long HyDE passage with '"]' or '.}}'; everything before
    it is valid. On followup_11 it happened in BOTH runs: follow-up question not
    rewritten -> wrong passages -> wrongful refusal.
    """
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        return None
    generation = (body.get("error") or body).get("failed_generation")
    return _salvage_text(generation) if isinstance(generation, str) else None


def _salvage_text(generation: str) -> Optional[dict]:
    """
    Fields of a malformed JSON, each recovered separately; without a
    recoverable standalone_question, it is a failure (None).
    """
    try:
        data = json.loads(generation)
        return {**data, "_salvaged": True} if isinstance(data, dict) else None
    except ValueError:
        pass

    def string_field(key: str) -> Optional[str]:
        match = re.search(rf'"{key}"\s*:\s*{_JSON_STRING}', generation)
        return _decode(match.group(1)) if match else None

    data = {key: string_field(key) for key in ("standalone_question", "language", "hypothetical_passage", "intent")}
    if not data["standalone_question"]:
        return None
    queries = re.search(r'"queries"\s*:\s*\[((?:\s*' + _JSON_STRING + r'\s*,?)*)\]', generation)
    data["queries"] = [_decode(q) for q in re.findall(_JSON_STRING, queries.group(1))] if queries else []
    data["_salvaged"] = True
    return data


def _normalized(text: str) -> str:
    """To compare two questions regardless of non-breaking spaces and punctuation."""
    return re.sub(r"[\W_]+", " ", text.lower()).strip()

"""
src/retrieval/query_planner.py

Prepare la recherche en UN appel LLM.

Probleme mesure (baseline du 27/10/2026) : les questions de suivi ("Et ses
inconvenients ?") obtenaient un Recall@10 de 0,556, contre 0,918 pour les
questions autonomes. La recherche recevait la question brute, sans
l'historique : rien a chercher dans "Et ses inconvenients ?". Le reranker,
lui aussi, jugeait la pertinence par rapport a cette question vide.

Un seul appel structure (sortie JSON) remplace les deux appels separes
d'avant (reformulations multi-query + passage HyDE) et ajoute la
condensation de l'historique :
  - standalone_question : la question rendue autonome (references resolues
    avec l'historique) ; c'est elle qui est cherchee ET donnee au reranker ;
  - language : langue de la question (servira a imposer la langue de reponse
    par le code) ;
  - queries : reformulations courtes pour la recherche (si multi-query) ;
  - hypothetical_passage : passage "de cours" qui repondrait a la question
    (si HyDE) -- utilise en recherche DENSE uniquement : 100 mots inventes
    n'ont rien a faire dans un index lexical BM25 ;
  - sub_questions : une question a plusieurs parties ("C'est quoi
    un SE, une memoire et un CPU ? et par quel algorithme...") decoupee en
    sous-questions autonomes, cherchees et rerankees chacune de son cote ;
    demandee seulement si looks_multipart() se declenche.

Aucun appel quand il n'y a ni historique ni expansion demandee. JSON
invalide : les champs sont recuperes dans la sortie refusee (_salvage). En
cas d'echec (reseau, rien de recuperable), repli sur la question telle quelle : la
recherche fonctionne toujours, en mode degrade ; l'erreur est conservee
dans le plan (visible dans la trace d'evaluation).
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
    rewritten: bool = False          # la question a ete reecrite grace a l'historique
    llm_called: bool = False
    error: Optional[str] = None
    salvaged: bool = False           # JSON invalide, champs recuperes (voir _salvage)
    sub_questions: list[str] = field(default_factory=list)  # >= 2, sinon vide
    intent: Optional[str] = None     # mode Tuteur seulement (INTENTS) ; None = pas demande ou illisible
    # Mode Tuteur : ce que l'eleve dit explicitement de lui, {"question", "value"} pris dans les choix fermes
    # du questionnaire (src/learner_store.py) ; None = rien
    profile_hint: Optional[dict] = None

    def to_dict(self) -> dict:
        return asdict(self)


def render_history(history) -> str:
    """
    Derniers tours de l'historique, en texte. Accepte des messages langchain
    (attribut type : human / ai) ou des dicts {"role": user|assistant}.
    Les reponses sont tronquees : seul le sujet compte pour resoudre une
    reference, pas la reponse complete.
    """
    lines = []
    for message in list(history)[-2 * HISTORY_TURNS:]:
        role = getattr(message, "type", None) or message.get("role")
        content = getattr(message, "content", None) or message.get("content", "")
        if role in ("human", "user"):
            lines.append(f"Etudiant : {content}")
        else:
            content = " ".join(content.split())
            lines.append(f"Assistant : {content[:HISTORY_ANSWER_CHARS]}"
                         f"{'...' if len(content) > HISTORY_ANSWER_CHARS else ''}")
    return "\n".join(lines)


_INTERROGATIVE = (r"(?:quel(?:le)?s?|comment|pourquoi|que|qu['’]|quand|o[uù]|combien|par quel(?:le)?s?|en quoi|"
                  r"what|how|why|which|who|when|where|"
                  r"qu[ée]|c[óo]mo|por qu[ée]|cu[áa]l(?:es)?|cu[áa]ndo|d[óo]nde|cu[áa]nt[oa]s?|qui[ée]n(?:es)?)")
# Interrogatifs arabes, apres la conjonction "و" collee ou non ("وما هو", "و كيف")
_ARABIC_INTERROGATIVE = r"(?:ما|ماذا|كيف|لماذا|متى|أين|هل|كم|أي|ما هو|ما هي)"
_MULTIPART = [
    re.compile(r"[?؟].*[?؟]", re.DOTALL),                              # deux points d'interrogation (dont arabe)
    # Une question puis une 2e demande sans "?" : "C'est quoi une memoire ? les
    # types de memoire etudies avec explication". Non decoupee, le reranker
    # note la phrase entiere sous le seuil de refus alors que les bonnes pages
    # sont trouvees.
    re.compile(r"[?؟]\s*\S+(?:\s+\S+){2,}"),
    re.compile(r"(?:^|\s)1\s*[).].*(?:^|\s)2\s*[).]", re.DOTALL),     # 1) ... 2)
    re.compile(rf"\s(?:et|and|y)\s+{_INTERROGATIVE}\b", re.IGNORECASE),  # "..., et quels sont", "and how", "y cómo"
    re.compile(rf"(?:^|[\s،,])و\s?{_ARABIC_INTERROGATIVE}(?=\s|$)"),      # "...، وما هو"
]


def looks_multipart(question: str) -> bool:
    """
    Detecteur sans LLM des questions a plusieurs parties : decide seulement
    s'il faut appeler le planificateur pour decouper. Mesure (jeu de 82
    questions) : 8/8 multipart detectees ; 14/74 autres declenchees, presque
    toutes de vraies questions doubles ("Quel role joue le SE et quelles sont
    ses trois fonctions ?") ; le planificateur ne decoupe pas les autres.
    """
    return any(pattern.search(question) for pattern in _MULTIPART)


# Ce que veut l'eleve en mode Tuteur (le routeur du Tuteur choisit sa politique d'apres elle)
INTENTS = ("question", "exercise", "help", "answer", "in_course", "memory")
_INTENT_FIELD = (
    '"intent": ce que veut l\'etudiant, UNE valeur parmi : "question" (comprendre une notion, une definition), '
    '"exercise" (il donne un exercice ou un enonce a resoudre), "help" (il est bloque ou demande une autre '
    'explication : plus simple, un exemple, un indice), "answer" (il repond a une question que le tuteur vient de '
    'lui poser), "in_course" (il demande seulement si une notion est dans son cours), "memory" (il demande ce que '
    "l'application sait de lui). Si le dernier message de l'assistant pose une question a l'etudiant et que CE "
    'message y repond (souvent court, sans point d\'interrogation : « Un arbre binaire. », « 42 secondes. »), c\'est '
    '"answer", meme si la reponse est fausse. Un nouvel enonce a resoudre est "exercise", pas "help". Pour '
    '"in_course", standalone_question est la notion seule, sans « est-ce dans mon cours » (ex. « le tri rapide »)'
)

_PROFILE_FIELD = (
    '"profile_hint": si, dans CE message, l\'etudiant dit explicitement une de ces choses sur lui, '
    '{"question": ..., "value": ...} ; sinon null. "level" : "middle_school" (college), "high_school" (lycee, '
    'terminale), "undergraduate" (licence, bac+1 a bac+3), "graduate_or_vocational" (master, bac+4 et plus, '
    'formation pro) ; "goal" : "exam_soon" (un examen bientot), "catch_up" (rattraper des bases) ; "length" : '
    '"short" (il demande des reponses plus courtes), "detailed" (il demande plus de details) ; "language" : '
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
    decompose : demander des sous-questions (question detectee multi-parties).
    tutor : mode Tuteur, le plan donne aussi l'intention de l'eleve ; appele a
    chaque message, le premier compris (il est souvent l'exercice lui-meme).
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
            temperature=0,   # reecriture stable d'une execution a l'autre
            max_retries=2,
        )
        data = _parse_plan(completion.content)
    except Exception as e:  # repli : la recherche doit fonctionner meme sans LLM
        data = _salvage(e)
        if data is None:
            logger.warning(f"planification de requete en echec, question brute utilisee : {e}")
            return QueryPlan(standalone_question=question, llm_called=True, error=f"{type(e).__name__}: {e}")
        logger.info("JSON de planification invalide, champs recuperes dans failed_generation")

    standalone = data.get("standalone_question")
    standalone = standalone.strip() if isinstance(standalone, str) and standalone.strip() else question
    passage = data.get("hypothetical_passage") if use_hyde else None
    return QueryPlan(
        standalone_question=standalone,
        language=data.get("language") if isinstance(data.get("language"), str) else None,
        queries=_clean_queries(data.get("queries"), standalone) if use_multi_query else [],
        hypothetical_passage=passage.strip() if isinstance(passage, str) and passage.strip() else None,
        rewritten=bool(history_text) and _normalized(standalone) != _normalized(question),
        llm_called=True,
        salvaged=bool(data.get("_salvaged")),
        sub_questions=_clean_sub_questions(data.get("sub_questions")) if decompose else [],
        intent=_clean_intent(data.get("intent")) if tutor else None,
        profile_hint=_clean_profile_hint(data.get("profile_hint")) if tutor else None,
    )


def _clean_profile_hint(raw) -> Optional[dict]:
    """A closed answer of the questionnaire that may be deduced; anything else = None."""
    from src.learner_store import DEDUCED_FROM_WORDS, QUESTIONS
    if not isinstance(raw, dict):
        return None
    question, value = raw.get("question"), raw.get("value")
    if question not in DEDUCED_FROM_WORDS or value not in QUESTIONS[question]:
        return None
    return {"question": question, "value": value}


def _clean_intent(raw) -> Optional[str]:
    """Une valeur de INTENTS ; toute autre reponse = None (le Tuteur la traite comme une question)."""
    value = raw.strip().lower() if isinstance(raw, str) else None
    return value if value in INTENTS else None


_JSON_STRING = r'"((?:[^"\\]|\\.)*)"'


def _decode(json_string_body: str) -> str:
    return json.loads(f'"{json_string_body}"', strict=False)


def _parse_plan(text: str) -> dict:
    """
    Sortie du planificateur. Avec le mode JSON, le fournisseur garantit un
    objet ; sans (modele qui ne le gere pas), le texte peut etre mal ferme :
    memes recuperations que pour une sortie refusee.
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
    Groq refuse une sortie JSON mal formee (400 json_validate_failed) mais
    la renvoie dans `failed_generation`. Mesure (A/B prompt du 31/10/2026) :
    gpt-oss-20b ferme parfois le long passage HyDE par '"]' ou '.}}' ; tout
    ce qui precede est valide. Sur followup_11, cela arrivait aux DEUX
    executions : question de suivi non reecrite -> mauvais passages -> refus
    a tort.
    """
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        return None
    generation = (body.get("error") or body).get("failed_generation")
    return _salvage_text(generation) if isinstance(generation, str) else None


def _salvage_text(generation: str) -> Optional[dict]:
    """
    Champs d'un JSON mal forme, recuperes chacun separement ; sans
    standalone_question recuperable, c'est un echec (None).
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
    """Pour comparer deux questions sans compter les espaces insecables ni la ponctuation."""
    return re.sub(r"[\W_]+", " ", text.lower()).strip()

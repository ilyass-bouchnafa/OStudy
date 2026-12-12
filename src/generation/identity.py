"""
src/generation/identity.py

"Who are you?", "who made you?", "are you ChatGPT?": answered by the code, the
same way in every answer mode.

A language model asked who it is answers with what its training says ("I am
ChatGPT"), whatever application it writes for. Here the answer is a fixed text:
OStudy, its author, and the model that writes the sentences, named as it is.

A message is recognised only when ALL of it asks this (greetings and link words
aside): "who are you in the poem?" or "who created UNIX?" goes on to the course.
What is phrased otherwise reaches the model, whose instructions carry
IDENTITY_RULE.
"""

import re
import unicodedata
from typing import Optional

from src.llm.client import model_for
from src.llm.local_mode import DERIVED_PREFIX
from src.llm.providers import PROVIDERS

AUTHOR = "Ilyass Bouchnafa"

IDENTITY_RULE = f"""<identity>
Only if the student asks who or what you are, who made you, or which model or company is behind you, reply in the first person, in the language of the student's message (translate the facts below, keep the two names in Latin letters), with these facts and nothing else about yourself:
- I am OStudy, a study application created by {AUTHOR}.
- An AI model writes my sentences. I do not know its name, its version or its maker: it is shown in the Settings, under Models. (Do not guess, confirm or deny a name.)
- I am not ChatGPT, and I am not a human.
</identity>"""

# Read on the text in lower case, without accents or punctuation (_plain)
_MADE_FR = (r"(?:cree|creer|construit|construits|fait|developpe|concu|programme|fabrique|code|invente|entraine|"
            r"realise|mis au point)e?s?")
_MADE_EN = r"(?:made|built|created|developed|designed|programmed|coded|trained|wrote|invented)"
_MADE_ES = r"(?:creo|hizo|construyo|desarrollo|programo|diseno|entreno|invento|ha (?:creado|hecho|desarrollado|programado))"
_MADE_AR = r"(?:صنع|صمم|طور|انشا|برمج|بني|بنا|خلق|ابتكر|درب)"
_PRODUCT = (r"(?:chat ?gpt|gpt ?[0-9a-z]*|open ?ai|gemini|claude|mistral|llama|copilot|deepseek|grok|bard|"
            r"شات جي بي تي|جي بي تي)")
_APP = {"fr": r"(?:ostudy|(?:cette|l) ?(?:appli|application|app)|ce site)",
        "en": r"(?:ostudy|th(?:is|e) (?:app|application|site|website|tool))",
        "es": r"(?:ostudy|esta (?:app|aplicacion)|este sitio)",
        "ar": r"(?:ostudy|هذا (?:التطبيق|الموقع))"}

_QUESTIONS = {
    "fr": [
        r"(?:tu es|t es|vous etes|c est) qui(?: toi| vous)?", r"qui (?:es tu|est tu|etes vous|tu es|t es|vous etes)",
        r"(?:tu es|t es|vous etes|c est) quoi(?: toi)?", r"qu (?:es tu|etes vous)",
        r"(?:comment )?(?:tu t appelles?|vous vous appelez)(?: comment)?",
        r"comment (?:t appelles? tu|vous appelez vous)",
        r"(?:quel est|c est quoi|donne(?: moi)?) (?:ton|votre) (?:nom|prenom)",
        rf"(?:c est )?qui (?:est ce )?(?:qui )?(?:t|ta|t a|t as|t ont|vous a|vous ont) {_MADE_FR}",
        rf"(?:par )?qui (?:as tu|tu as|avez vous|vous avez) ete {_MADE_FR}",
        rf"(?:tu as|t as|as tu|vous avez|avez vous) ete {_MADE_FR} par qui",
        r"(?:c est )?qui (?:est )?(?:ton|votre|tes|vos) (?:createur|developpeur|concepteur|auteur|fondateur|inventeur)s?",
        rf"(?:est ce que )?(?:tu es|es tu|t es|vous etes|etes vous)(?: un| une| le| base sur)* "
        rf"(?:{_PRODUCT}|ia|robot|bot|humain|intelligence artificielle)",
        r"(?:tu es|tu utilises|vous utilisez) quel(?:le)? (?:modele|ia|llm)(?: d ia| de langage)?",
        r"quel(?:le)? (?:modele|ia|llm)(?: d ia| de langage)? "
        r"(?:es tu|tu es|utilises tu|tu utilises|utilisez vous|vous utilisez)",
        rf"qui (?:a|ont) {_MADE_FR} {_APP['fr']}", rf"(?:c est quoi|qu est ce que?) {_APP['fr']}",
    ],
    "en": [
        r"(?:who|what)(?: exactly)? (?:are|r) (?:you|u)", r"what(?: is| s|s) your name",
        rf"who(?: has| have)? {_MADE_EN} (?:you|u|{_APP['en']})", rf"who (?:were|are) you {_MADE_EN} by",
        rf"by who(?:m)? (?:were|are) you {_MADE_EN}",
        r"who(?: is| s|s| are) (?:your|ur) (?:creator|developer|maker|author|owner|designer|founder)s?",
        rf"(?:are|r) (?:you|u)(?: a| an| the| really| actually| just| based on| powered by| using)* "
        rf"(?:{_PRODUCT}|ai|robot|bot|human|person|real person|language model)",
        r"(?:what|which) (?:ai |language )?(?:model|ai|llm) (?:are you(?: using| based on)?|do you use)",
        rf"what(?: is| s|s) {_APP['en']}",
    ],
    "es": [
        r"(?:tu )?(?:quien|que) (?:eres|es usted|sois)(?: tu)?", r"(?:como te llamas|como se llama usted)",
        r"cual es (?:tu|su) nombre", rf"quien(?:es)? (?:te|le|os) (?:han )?{_MADE_ES}",
        r"quien(?:es)? (?:es|son) (?:tu|tus|su) (?:creador|desarrollador|autor|inventor)(?:es)?",
        rf"eres(?: tu)?(?: un| una| el)? (?:{_PRODUCT}|ia|robot|bot|humano|inteligencia artificial)",
        r"que (?:modelo|ia)(?: de ia)? (?:eres|usas|utilizas)",
        rf"quien(?:es)? {_MADE_ES} {_APP['es']}", rf"que es {_APP['es']}",
    ],
    "ar": [
        r"(?:من|مين|ما|شكون) (?:تكون )?(?:انت|انتم|انتي|نتا|نتي|حضرتك)", r"(?:ما|ما هو|شنو|اش|ايش) (?:اسمك|سميتك)",
        rf"(?:من|مين|شكون)(?: هو| هم)?(?: الذي| اللي| لي)? (?:قام ب)?{_MADE_AR}(?:ك|وك|اك)",
        r"(?:من|مين|شكون) (?:اللي |لي )?(?:صاوبك|صايبك|دارك|قادك)",
        r"(?:من|مين)(?: هو)? (?:صانعك|مطورك|مبرمجك|مصممك|منشئك|خالقك)",
        rf"(?:هل |واش )?(?:انت|نتا) (?:{_PRODUCT}|روبوت|ذكاء اصطناعي|انسان|بشر)",
        rf"(?:من|مين) {_MADE_AR} {_APP['ar']}", rf"ما(?: هو)? {_APP['ar']}",
        r"(?:chkoun|chkon) (?:nta|nti|ntouma|(?:li |lli )?(?:sawbek|saybek|darek|9adek))", r"(?:nta|nti) (?:chkoun|chkon)",
    ],
}
# Said around the question: greetings, politeness, link words
_AROUND = (r"(?:bonjour|bonsoir|salut|coucou|slt|bjr|hey|hi|hello|hola|salam|buenos dias|buenas|السلام عليكم|سلام|مرحبا|اهلا|"
           r"s il (?:te|vous) plait|stp|svp|please|por favor|من فضلك|"
           r"dis moi|dites moi|peux tu me dire|tell me|can you tell me|dime|قل لي|اخبرني|"
           r"je veux savoir|en fait|au fait|donc|alors|et|ou|on|mais|toi|vous|exactement|vraiment|"
           r"and|or|so|but|exactly|really|y|o|pero|exactamente|و|او|ostudy)")

_WHOLE = {lang: re.compile("|".join(rf"(?:{p})" for p in patterns)) for lang, patterns in _QUESTIONS.items()}
_ANY = re.compile(r"(?:(?:" + "|".join([_AROUND, *(p.pattern for p in _WHOLE.values())]) + r")(?: |$))+")
# Arabic joins "and" to the next word: "من انت ومن صنعك"
_JOINED_AND = re.compile(r"(?:(?<= )|^)و(?=(?:من|مين|ما|هل|شكون) )")
_MAX_CHARS = 200

_ANSWERS = {
    "fr": "Je suis **OStudy**, un assistant d'étude créé par **{author}**. Je réponds à partir de tes cours, avec la "
          "page citée, et je t'aide à les comprendre et à les réviser.\n\nJe ne suis pas ChatGPT : OStudy est une "
          "application, et un modèle d'IA rédige ses phrases, en ce moment {model}.",
    "en": "I am **OStudy**, a study assistant created by **{author}**. I answer from your courses, with the page "
          "cited, and I help you understand and revise them.\n\nI am not ChatGPT: OStudy is an application, and an AI "
          "model writes its sentences, at the moment {model}.",
    "ar": "أنا **OStudy**، مساعد للدراسة أنشأه **{author}**. أجيب انطلاقًا من دروسك مع ذكر الصفحة، وأساعدك على فهمها "
          "ومراجعتها.\n\nلست ChatGPT: ‏OStudy تطبيق، ويكتب جمله نموذج ذكاء اصطناعي، وهو حاليًا {model}.",
    "es": "Soy **OStudy**, un asistente de estudio creado por **{author}**. Respondo a partir de tus cursos, con la "
          "página citada, y te ayudo a entenderlos y a repasarlos.\n\nNo soy ChatGPT: OStudy es una aplicación, y un "
          "modelo de IA escribe sus frases, en este momento {model}.",
}


def _plain(text: str) -> str:
    """Lower case, without accents (nor Arabic vowels and hamzas), any punctuation read as a space."""
    letters = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+|_", " ", letters.replace("ـ", "").replace("ى", "ي")).split())


def asked_in(message: str) -> Optional[str]:
    """The language of a message that only asks who the assistant is or who made it; None for any other message."""
    if len(message) > _MAX_CHARS:
        return None
    text = _JOINED_AND.sub("و ", _plain(message))
    if not _ANY.fullmatch(text):
        return None
    found = [(match.start(), -len(match.group()), lang) for lang, pattern in _WHOLE.items()
             for match in [re.search(rf"(?<!\w)(?:{pattern.pattern})(?!\w)", text)] if match]
    return min(found)[2] if found else None


def _model_name(role: str) -> str:
    """The model that writes this mode's answers, with its provider: "gpt-oss-20b (Groq)"."""
    ref = model_for(role)
    return f"{ref.model.split('/')[-1].removeprefix(DERIVED_PREFIX)} ({PROVIDERS[ref.provider].label})"


def identity_answer(language: str, role: str) -> str:
    return _ANSWERS[language].format(author=AUTHOR, model=_model_name(role))

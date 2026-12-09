"""
src/generation/llm_direct.py

Mode Direct : reponse de connaissances generales, sans les documents, dans le
MEME fil que le mode RAG (conversation_store). Continuite asymetrique, voulue :

  RAG -> Direct : le mode Direct lit les derniers tours de la conversation,
                  RAG compris (citations retirees) : "explique-moi encore"
                  fonctionne apres un changement de mode.

  Direct -> RAG : le mode RAG ne lit JAMAIS les messages Direct
                  (get_history(modes=("rag",)) dans llm_chain).

Le mode RAG garantit que la reponse vient des documents. Une reponse Direct
(non sourcee, non verifiee) dans son historique pourrait etre reprise comme
un fait acquis et casserait cette garantie. Le mode Direct n'en donne
aucune : lui faire lire le contexte RAG n'affaiblit rien.
"""

import logging
from typing import Callable, Optional

from langchain.schema import AIMessage, HumanMessage, SystemMessage
from langsmith import traceable

from src.generation.citation_guard import strip_citations_for_eval
from src.generation.llm_call import call_llm
from src.generation.conversation_store import get_history, append_message
from src.generation.prompts import FORMAT_RULES

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_DIRECT = f"""You are OStudy in Direct mode: an academic assistant that answers from general knowledge, without the student's documents.

- Answer in a clear, structured and precise way, in the language of the student's question.
- You can refer to earlier messages of the conversation.
- If you are not sure about something, say so plainly.
- No source documents are available in this mode, so do not cite files, documents or pages.

{FORMAT_RULES}
"""


@traceable(run_type="chain", name="Direct LLM Query")
async def ask_direct(question: str, thread_id: str, on_event: Optional[Callable[[dict], None]] = None) -> dict:
    messages = [SystemMessage(content=SYSTEM_PROMPT_DIRECT)]
    for message in get_history(thread_id):
        if message.type == "ai":
            # Citations [Fichier, Page X] retirees : ce mode ne doit pas citer de fichiers
            message = AIMessage(content=strip_citations_for_eval(message.content))
        messages.append(message)
    messages.append(HumanMessage(content=question))

    # Appel async : ne bloque pas la boucle d'evenements FastAPI. Une erreur
    # du LLM remonte a l'API (code HTTP et message generique), au lieu d'etre
    # renvoyee comme une reponse.
    # Temperature 0,7 (connaissances generales), non mesuree.
    on_text = None
    if on_event:
        on_event({"type": "stage", "stage": "writing"})
        on_text = lambda text: on_event({"type": "text", "text": text})  # noqa: E731
    followed = {"on_text": on_text} if on_text else {}
    answer, usage = await call_llm(messages, temperature=0.7, role="direct", **followed)

    message_ids = [append_message(thread_id, "human", question, mode="direct"),
                   append_message(thread_id, "ai", answer, mode="direct")]

    # Neither the question nor the answer is logged: only what helps to follow the service
    logger.info("direct answer: model=%s question_chars=%d answer_chars=%d", (usage or {}).get("model"),
                len(question), len(answer))
    return {"answer": answer, "sources": [], "mode": "direct", "message_ids": message_ids, "usage": usage}
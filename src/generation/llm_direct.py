"""
src/generation/llm_direct.py

Direct mode: answer from general knowledge, without the documents, in the SAME
thread as RAG mode (conversation_store). The continuity is asymmetric on
purpose:

  RAG -> Direct: Direct mode reads the last turns of the conversation, RAG
                 included (citations removed): "explain it again" works after a
                 change of mode.

  Direct -> RAG: RAG mode NEVER reads the Direct messages
                 (get_history(modes=("rag",)) in llm_chain).

RAG mode guarantees that the answer comes from the documents. A Direct answer
(unsourced, unverified) in its history could be taken up as an established fact
and would break that guarantee. Direct mode gives none: letting it read the RAG
context weakens nothing.
"""

import logging
from typing import Callable, Optional

from langchain.schema import AIMessage, HumanMessage, SystemMessage
from langsmith import traceable

from src.generation.citation_guard import strip_citations_for_eval
from src.generation.llm_call import call_llm
from src.generation.conversation_store import get_history, append_message
from src.generation.identity import IDENTITY_RULE, asked_in, identity_answer
from src.generation.prompts import FORMAT_RULES

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_DIRECT = f"""You are OStudy in Direct mode: an academic assistant that answers from general knowledge, without the student's documents.

- Answer in a clear, structured and precise way, in the language of the student's question.
- You can refer to earlier messages of the conversation.
- If you are not sure about something, say so plainly.
- No source documents are available in this mode, so do not cite files, documents or pages.

{FORMAT_RULES}

{IDENTITY_RULE}
"""


@traceable(run_type="chain", name="Direct LLM Query")
async def ask_direct(question: str, thread_id: str, on_event: Optional[Callable[[dict], None]] = None) -> dict:
    if who := asked_in(question):           # "who are you?": written by the code, no model call
        answer = identity_answer(who, "direct")
        message_ids = [append_message(thread_id, "human", question, mode="direct"),
                       append_message(thread_id, "ai", answer, mode="direct")]
        return {"answer": answer, "sources": [], "mode": "direct", "message_ids": message_ids, "usage": None}

    messages = [SystemMessage(content=SYSTEM_PROMPT_DIRECT)]
    for message in get_history(thread_id):
        if message.type == "ai":
            # Citations [File, Page X] removed: this mode must not cite files
            message = AIMessage(content=strip_citations_for_eval(message.content))
        messages.append(message)
    messages.append(HumanMessage(content=question))

    # Async call: does not block FastAPI's event loop. An LLM error goes up to the
    # API (HTTP status and generic message) instead of being returned as an answer.
    # Temperature 0.7 (general knowledge), not measured.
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
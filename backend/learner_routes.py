"""
backend/learner_routes.py

What OStudy knows about the student (src/learner_store.py): the welcome
questionnaire (read, answer, skip one, skip all), the memory page (see,
change, forget, confirm a deduction, export, erase everything) and the
switch that lets OStudy deduce answers from the conversations.
"""

import logging

from fastapi import APIRouter, HTTPException

from backend.schemas import (DeducingRequest, ErrorResponse, LearnerExport, MemoryLayers, NewNoteRequest, NoteRequest,
                             ProfileAnswerRequest,
                             ProfileQuestion, ProfileView, ProgressView, QuestionnaireView, SkipRequest)
from src import learner_store, student_memory
from src.generation.conversation_store import delete_turn
from src.ingestion import file_registry
from src.llm import client as llm
from src.llm.providers import PROVIDERS

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/learner", tags=["learner"])


@router.get("/questionnaire", response_model=QuestionnaireView)
def get_questionnaire():
    return learner_store.questionnaire()


@router.post("/questionnaire/shown", response_model=QuestionnaireView)
def questionnaire_shown():
    """Shown once (the welcome step, or the card of the first tutor message): kept on the server."""
    learner_store.mark_shown()
    return learner_store.questionnaire()


@router.post("/questionnaire/skip", response_model=QuestionnaireView)
def skip_question(req: SkipRequest):
    learner_store.skip(req.question)
    return learner_store.questionnaire()


@router.post("/questionnaire/skip-all", response_model=QuestionnaireView)
def skip_all():
    learner_store.skip_all()
    return learner_store.questionnaire()


@router.put("/answers", response_model=QuestionnaireView)
def answer(req: ProfileAnswerRequest):
    """The student's own answer, from the questionnaire or the memory page: it always wins over a deduction."""
    learner_store.declare(req.question, req.value)
    return learner_store.questionnaire()


@router.delete("/answers/{question}", response_model=ProfileView)
def forget(question: ProfileQuestion, with_message: bool = False):
    """
    Removed; a deduced value is never deduced again. with_message: the
    message it was deduced from goes too (that question and its answer).
    """
    evidence = next((i["evidence"] for i in learner_store.items()
                     if i["question"] == question and i["source"] == "inferred" and i["evidence"]), None)
    learner_store.forget(question)
    if with_message and evidence and evidence["thread_id"]:
        delete_turn(evidence["thread_id"], evidence["message_id"])
    return profile()


@router.post("/answers/{question}/confirm", response_model=ProfileView)
def confirm(question: ProfileQuestion):
    """A deduction the student kept ("OK"): it no longer expires."""
    learner_store.confirm(question)
    return profile()


@router.get("/profile", response_model=ProfileView)
def profile():
    return {"items": learner_store.items(), "deducing": learner_store.export()["deducing"]}


@router.put("/deducing", response_model=ProfileView, responses={409: {"model": ErrorResponse}})
def set_deducing(req: DeducingRequest):
    if not learner_store.set_inference(req.on):
        raise HTTPException(409, detail="Deducing stays off under 15 or when the age is not given.")
    return profile()


@router.get("/progress", response_model=ProgressView)
def progress():
    """
    "My progress": per document, its notions, the mastery of each and the
    answers it rests on. Documents indexed before the notions were kept are
    read once from the index first (the index unreachable: what is known).
    """
    indexed = [f for f in file_registry.list_files() if f["status"] == "indexed"]
    names = {f["drive_id"]: f["name"] for f in indexed}
    paths = {f["drive_id"]: f["path"] or f["name"] for f in indexed}
    missing = set(names) - learner_store.documents_with_notions()
    if missing:
        try:
            from src.retrieval import qdrant_store
            learner_store.record_notions(qdrant_store.get_file_chunks(missing))
        except Exception:
            logger.warning("Notions of %d documents not read from the index", len(missing), exc_info=True)
    documents = [{**d, "name": names[d["drive_id"]], "path": paths[d["drive_id"]]}
                 for d in learner_store.progress() if d["drive_id"] in names]
    return {"documents": documents}


@router.get("/memory", response_model=MemoryLayers)
def memory():
    """The memory in three layers: traces (L1), facts and notes concluded from them (L2), the profile (L3)."""
    layers = student_memory.layers()
    names = {f["drive_id"]: f["name"] for f in file_registry.list_files() if f["status"] == "indexed"}
    for entry in (*layers["traces"], *layers["facts"], *(n for period in layers["recent"] for n in period["notions"]),
                  *(n for group in layers["knowledge"].values() for n in group)):
        entry["document"] = names.get(entry.get("drive_id"))
    layers["reader"] = _reader()
    return layers


def _reader() -> dict | None:
    """None: no model can be read (no key yet)."""
    try:
        provider = PROVIDERS[llm.model_for("tutor").provider]
    except Exception:
        return None
    return {"provider": provider.label, "receives": provider.no_training}


def _change_note(change, *args) -> dict:
    try:
        change(*args)
    except learner_store.LearnerError as e:
        raise HTTPException(404, detail=str(e)) from e
    return memory()


@router.post("/notes", response_model=MemoryLayers, responses={409: {"model": ErrorResponse}})
def add_note(req: NewNoteRequest):
    """A sentence the student adds about themself: the tutor reads it, the model never changes it."""
    try:
        student_memory.write_note(req.category, req.text)
    except learner_store.LearnerError as e:
        raise HTTPException(409, detail=str(e)) from e
    return memory()


@router.put("/notes/{note_id}", response_model=MemoryLayers, responses={404: {"model": ErrorResponse}})
def edit_note(note_id: int, req: NoteRequest):
    """The student's words instead of the model's: it no longer changes this note."""
    return _change_note(student_memory.edit_note, note_id, req.text)


@router.post("/notes/{note_id}/confirm", response_model=MemoryLayers, responses={404: {"model": ErrorResponse}})
def confirm_note(note_id: int):
    return _change_note(student_memory.confirm_note, note_id)


@router.delete("/notes/{note_id}", response_model=MemoryLayers, responses={404: {"model": ErrorResponse}})
def forget_note(note_id: int):
    """Forgotten: the model never writes it again."""
    return _change_note(student_memory.forget_note, note_id)


@router.get("/export", response_model=LearnerExport)
def export():
    """Everything kept about the student, as JSON."""
    return learner_store.export()


@router.post("/erase", response_model=ProfileView)
def erase():
    """"Erase everything": the questionnaire will be asked again."""
    learner_store.erase_all()
    return profile()

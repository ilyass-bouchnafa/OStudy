"""
backend/learner_routes.py

What OStudy knows about the student (src/learner_store.py): the welcome
questionnaire (read, answer, skip one, skip all), the memory page (see,
change, forget, confirm a deduction, export, erase everything) and the
switch that lets OStudy deduce answers from the conversations.
"""

from fastapi import APIRouter, HTTPException

from backend.schemas import (DeducingRequest, ErrorResponse, LearnerExport, ProfileAnswerRequest, ProfileQuestion, ProfileView,
                             QuestionnaireView, SkipRequest)
from src import learner_store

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
def forget(question: ProfileQuestion):
    """Removed; a deduced value is never deduced again."""
    learner_store.forget(question)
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


@router.get("/export", response_model=LearnerExport)
def export():
    """Everything kept about the student, as JSON."""
    return learner_store.export()


@router.post("/erase", response_model=ProfileView)
def erase():
    """"Erase everything": the questionnaire will be asked again."""
    learner_store.erase_all()
    return profile()

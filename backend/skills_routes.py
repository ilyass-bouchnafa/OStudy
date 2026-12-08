"""
backend/skills_routes.py

Library of skills: built-in ones (activate / deactivate only) and the user's
own (create, edit, delete). Running a skill is POST /study, trying a draft
before saving it is POST /skills/try (backend/main.py).
"""

from fastapi import APIRouter, HTTPException

from backend.schemas import ErrorResponse, SkillActive, SkillDraft, SkillView
from src import skills

router = APIRouter(prefix="/skills", tags=["skills"])

_ERRORS = {404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}}


@router.get("", response_model=list[SkillView])
def list_skills():
    """Built-in skills first, then the user's; "active" ones are in the "@" list."""
    return skills.list_skills()


@router.post("", response_model=SkillView, status_code=201, responses=_ERRORS)
def create_skill(req: SkillDraft):
    try:
        return skills.create_skill(**req.model_dump())
    except skills.SkillError as e:
        raise HTTPException(422, detail=str(e)) from e


@router.put("/{skill_id}", response_model=SkillView, responses=_ERRORS)
def update_skill(skill_id: str, req: SkillDraft):
    try:
        updated = skills.update_skill(skill_id, **req.model_dump())
    except skills.SkillError as e:
        raise HTTPException(409 if skill_id in {s.id for s in skills.BUILTINS} else 422, detail=str(e)) from e
    if updated is None:
        raise HTTPException(404, detail="Unknown skill.")
    return updated


@router.delete("/{skill_id}", response_model=list[SkillView], responses=_ERRORS)
def delete_skill(skill_id: str):
    """The user's skills only: a built-in skill is deactivated instead (409). Returns the library."""
    try:
        deleted = skills.delete_skill(skill_id)
    except skills.SkillError as e:
        raise HTTPException(409, detail=str(e)) from e
    if not deleted:
        raise HTTPException(404, detail="Unknown skill.")
    return skills.list_skills()


@router.put("/{skill_id}/active", response_model=SkillView, responses=_ERRORS)
def set_skill_active(skill_id: str, req: SkillActive):
    """Active: in the "@" list. Inactive: kept in the library, ready to add back."""
    updated = skills.set_active(skill_id, req.active)
    if updated is None:
        raise HTTPException(404, detail="Unknown skill.")
    return updated

"""
backend/schemas.py

Request and response models of the API. Every route declares its response
model: FastAPI validates what the route returns, drops undeclared fields and
documents the exact shape in /docs.
"""

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from src.config import MAX_MESSAGE_CHARS

Mode = Literal["rag", "direct"]
FileStatus = Literal["indexed", "empty", "error", "excluded"]


# ─── Chat ────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    mode: Mode = "rag"
    thread_id: Optional[str] = Field(default=None, min_length=1, max_length=100)


class Source(BaseModel):
    """A passage cited by the answer."""
    file: str
    drive_id: Optional[str] = None
    path: str
    page: Union[int, str, None] = None
    section_title: Optional[str] = None
    total_pages: Union[int, str, None] = None
    format: Optional[str] = None
    score: float


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
    refused: bool = Field(description="Refused by the relevance gate or by the model (NO_ANSWER)")
    unsourced: bool = Field(description="Answer without any valid citation")
    message_ids: list[int] = Field(description="Stored [question, answer] ids, used to delete them")
    mode: Mode
    thread_id: str


# ─── Conversations ───────────────────────────────────────

class ClearRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)


class ClearResponse(BaseModel):
    status: Literal["cleared"]
    thread_id: str


class ThreadSummary(BaseModel):
    thread_id: str
    preview: str
    started_at: float


class HistoryMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    mode: Mode
    sources: list[Source] = []
    refused: bool = False
    unsourced: bool = False


class DeleteMessagesRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    ids: list[int] = Field(max_length=1000)


class DeleteMessagesResponse(BaseModel):
    deleted: int


# ─── Files and sync ──────────────────────────────────────

class FileEntry(BaseModel):
    drive_id: str
    name: str
    path: str
    format: Optional[str] = None
    status: FileStatus
    n_chunks: int
    last_error: Optional[str] = None


class FileAction(BaseModel):
    status: Literal["excluded", "restored"]
    drive_id: str


class UploadResponse(BaseModel):
    success: bool
    file_name: str
    drive_id: Optional[str] = None
    drive_link: Optional[str] = None
    chunks: int
    warning: Optional[str] = Field(default=None, description="Uploaded to Drive but not indexed")


class SyncResult(BaseModel):
    new: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    errors: list[str] = []
    already_running: bool = False


class SyncStatus(BaseModel):
    running: bool = Field(description="Scheduled sync thread started")
    syncing: bool = Field(description="A sync is running now")
    last_result: Optional[SyncResult] = None
    last_time: Optional[str] = None


class SyncStarted(BaseModel):
    started: bool
    already_running: bool


class Health(BaseModel):
    status: Literal["ok"]
    sync: SyncStatus
    indexed_files: int


# ─── Audio ───────────────────────────────────────────────

class Transcription(BaseModel):
    text: str
    language: Optional[str] = None
    language_probability: float


class ErrorResponse(BaseModel):
    detail: str

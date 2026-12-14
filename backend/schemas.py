"""
backend/schemas.py

Request and response models of the API. Every route declares its response
model: FastAPI validates what the route returns, drops undeclared fields and
documents the exact shape in /docs.
"""

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from src.config import MAX_MESSAGE_CHARS
from src.llm.providers import parse_model_ref

# rag = the course only (refuses otherwise); tutor = the course first, then a general explanation
Mode = Literal["rag", "tutor", "direct"]
# Messages written by a study tool (quiz, revision sheet, summary) are stored as "study"
MessageMode = Literal["rag", "tutor", "direct", "study"]
StudyKind = Literal["quiz", "sheet", "summary", "flashcards", "compare", "exam", "mindmap"]          # built-in skills that can be named by kind
Renderer = Literal["quiz", "sheet", "summary", "flashcards", "compare", "exam", "mindmap", "text"]   # how a skill's result is built and shown
FileStatus = Literal["indexed", "empty", "error", "excluded", "queued", "indexing"]


# ─── Chat ────────────────────────────────────────────────

# Quick-reply buttons under a tutor answer
TutorMove = Literal["simpler", "example", "next_hint", "test_me"]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    mode: Mode = "rag"
    thread_id: Optional[str] = Field(default=None, min_length=1, max_length=100)
    search_all: bool = Field(default=False, description="Ignore the conversation's scope for this question")
    explain_anyway: bool = Field(default=False, description="Tutor mode: a general explanation even when the "
                                                            "documents chosen for the conversation do not cover it")
    move: Optional[TutorMove] = Field(default=None, description="Tutor mode: a quick-reply button under the last "
                                                                "answer (message = the button's label)")
    in_course: bool = Field(default=False, description='Tutor mode: "is this in my course?", yes with the pages or no')
    model: Optional[str] = Field(default=None, max_length=200,
                                 description='"provider:model" this conversation imposes; tried first, '
                                             "the user's order after it")

    @field_validator("model")
    @classmethod
    def _provider_model(cls, value: Optional[str]) -> Optional[str]:
        return str(parse_model_ref(value)) if value and value.strip() else None


# ─── Scope of a conversation ─────────────────────────────

ScopeType = Literal["file", "folder"]


class ScopeItem(BaseModel):
    """A document (id = drive_id) or a folder (id = its path) chosen for a conversation."""
    type: ScopeType
    id: str = Field(min_length=1, max_length=1000)


class ScopeRef(ScopeItem):
    name: str


class ScopeEntry(ScopeRef):
    status: Literal["ready", "pending", "unavailable"] = Field(
        description="ready: searched; pending: still being indexed; unavailable: removed or without text")
    file_count: int


class ScopeRequest(BaseModel):
    items: list[ScopeItem] = Field(max_length=200, description="Empty: all documents")


class ScopeView(BaseModel):
    items: list[ScopeEntry]
    file_count: int = Field(description="Documents searched")
    searched_all: bool = Field(description="True when the search covers all documents")
    notice: Optional[str] = None


class AnswerScope(BaseModel):
    """The documents an answer was searched in (absent: all documents)."""
    items: list[ScopeRef]
    file_count: int
    searched_all: bool
    notice: Optional[str] = None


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
    excerpt: Optional[str] = Field(default=None, description="Text of the cited passage, highlighted by the viewer")
    ocr: bool = Field(default=False, description="Read by OCR from a scanned page: no text layer to highlight")


class Suggestion(BaseModel):
    """After a close refusal: one of the closest passages, to open and rephrase with its words."""
    title: str
    file: str
    drive_id: Optional[str] = None
    page: Union[int, str, None] = None
    total_pages: Union[int, str, None] = None
    format: Optional[str] = None
    excerpt: Optional[str] = None
    ocr: bool = False


Verdict = Literal["in_course", "partial", "not_in_course", "not_in_selection", "no_documents"]
TutorPolicy = Literal["course", "partial", "off_course", "outside_selection", "no_documents",
                      "hint", "check", "rephrase", "lookup", "quiz", "memory", "identity", "overview"]


class Segment(BaseModel):
    kind: Literal["course", "general", "ask"] = Field(
        description="course: from the course, cited; general: not from the course; ask: the question put to the student")
    text: str


class TutorState(BaseModel):
    """Tutor mode: the conversation's language and the exercise in progress (hint ladder, 1 to 5)."""
    language: Optional[str] = None
    topic: str = ""
    exercise_id: Optional[str] = None
    exercise: str = ""
    rung: int = 0
    attempts: int = 0
    awaiting_answer: bool = False
    solved: bool = False


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
    refused: bool = Field(description="Refused by the relevance gate or by the model (NO_ANSWER)")
    unsourced: bool = Field(description="Answer without any valid citation")
    message_ids: list[int] = Field(description="Stored [question, answer] ids, used to delete them")
    mode: Mode
    thread_id: str
    model: Optional[str] = Field(default=None, description='"provider:model" that wrote the answer (none if refused)')
    notice: Optional[str] = Field(default=None, description="Set when another provider answered (quota fallback)")
    truncated: bool = Field(default=False, description="The answer reached its length cap and was cut")
    scope: Optional[AnswerScope] = Field(default=None, description="Documents searched; absent: all documents")
    suggestions: list[Suggestion] = Field(default=[], description="Refused but close: the closest passages")
    verdict: Optional[Verdict] = Field(default=None, description="Tutor mode: where the answer comes from, decided by the code")
    policy: Optional[TutorPolicy] = Field(default=None, description="Tutor mode: how the answer was made")
    segments: Optional[list[Segment]] = Field(default=None, description="Tutor mode: the course and general blocks")
    tutor_state: Optional[TutorState] = Field(default=None, description="Tutor mode: the exercise in progress")
    suggest_test: bool = Field(default=False, description="Tutor mode: \"test me\" put forward (the notion looks "
                                                         "known, or an exam is near)")
    learned: Optional["Learned"] = Field(default=None, description="Tutor mode: what was just deduced about the "
                                                                    "student, to announce once (OK / change / forget)")
    study: Optional["Study"] = Field(default=None, description="Tutor mode, \"test me\": the quiz, without its answers")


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


Rating = Literal["up", "down"]


class Feedback(BaseModel):
    rating: Optional[Rating] = Field(description="None: the rating was removed")
    comment: Optional[str] = None


class FeedbackRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    rating: Optional[Rating] = Field(description="None removes the rating")
    comment: Optional[str] = Field(default=None, max_length=2000)


class QuizQuestion(BaseModel):
    question: str
    choices: list[str]
    answer: Optional[int] = Field(default=None, description="Index of the correct choice (a quiz checked by the "
                                                            "server: only once the question is answered)")
    explanation: str = ""
    source: Source
    picked: Optional[int] = Field(default=None, description="A quiz checked by the server: the student's first choice")
    correct: Optional[bool] = Field(default=None, description="A quiz checked by the server: was that choice right")
    hints: list[str] = Field(default=[], description="The hints the student asked for (/study/hint)")


class Flashcard(BaseModel):
    front: str = Field(description="Question or term")
    back: str = Field(description="Answer, stated by the cited page")
    source: Source


class TableCell(BaseModel):
    text: str
    source: Source


class TableRow(BaseModel):
    aspect: str
    cells: list[Optional[TableCell]] = Field(description="One per notion; None: not stated in the passages read")


class CompareTable(BaseModel):
    notions: list[str]
    rows: list[TableRow]


class ExamPoint(BaseModel):
    text: str = Field(description="One thing the question gives marks for")
    got: bool = Field(description="The student said it (their words were found in the answer)")


class ExamMistake(BaseModel):
    quote: str = Field(description="The student's words")
    why: str


class ExamCorrection(BaseModel):
    answer: str = Field(description="What the student wrote")
    verdict: Literal["correct", "partial", "incorrect"]
    score: int = Field(description="Points found, counted by the code")
    out_of: int = Field(description="0: nothing was answered")
    points: list[ExamPoint] = []
    mistakes: list[ExamMistake] = []
    advice: str = ""
    expected_wrong: bool = Field(default=False, description="The judge found an error in the generated solution")
    counted: bool = Field(default=False, description="It counts in the mastery of its notion")


class ExamQuestion(BaseModel):
    kind: Literal["question", "exercise"] = Field(
        default="question", description="exercise: a method of the course applied to a new case; its answer is worked out")
    question: str
    answer: str = Field(description="Expected answer, supported by the cited page (course or answer key)")
    source: Source
    from_exam: Optional[Source] = Field(default=None, description="The past exam question it is modelled on, if any")
    hints: list[str] = Field(default=[], description="The hints the student asked for (/study/hint)")
    attempt: Optional[ExamCorrection] = Field(default=None, description="The last answer the student wrote, corrected")


class MindMapNode(BaseModel):
    label: str
    source: Source
    children: list["MindMapNode"] = []


class MindMap(BaseModel):
    title: str
    branches: list[MindMapNode]


class SkillRef(BaseModel):
    id: str
    name: str


class Coverage(BaseModel):
    part: int = Field(ge=1, description="The part read, from 1")
    parts: int = Field(ge=1, description="Parts needed to read every page of the course or topic")
    pages_read: int
    pages_total: int
    spread: bool = Field(default=False, description="Each part spread across the course (an exam), else in order")
    depth: Optional[Literal["quick", "full"]] = Field(
        default=None, description="Summary, revision sheet, mind map: quick (passages across the course) or full")


class ExamSuggestion(BaseModel):
    drive_id: str
    name: str


class Study(BaseModel):
    kind: Renderer
    topic: Optional[str] = None
    skill: Optional[SkillRef] = Field(default=None, description="The skill that wrote it")
    questions: list[QuizQuestion] = Field(default=[], description="Quiz only")
    cards: list[Flashcard] = Field(default=[], description="Flashcards only")
    table: Optional[CompareTable] = Field(default=None, description="Compare only")
    exam_questions: list[ExamQuestion] = Field(default=[], description="Exam questions only")
    exam_files: list[str] = Field(default=[], description="Exam questions only: the past exams read")
    exam_suggestions: list[ExamSuggestion] = Field(
        default=[], description="Exam questions only: exams of this course outside the conversation's documents")
    mindmap: Optional[MindMap] = Field(default=None, description="Mind map only")
    passages_used: int = Field(description="Passages sent to the model")
    passages_total: int = Field(description="Passages available (more than used: spread over the documents)")
    coverage: Optional[Coverage] = Field(default=None, description="Which part of the course was read")
    count: Optional[int] = Field(default=None, description="Items asked (quiz, flashcards, exam), for the next part")
    marks: Optional[dict[str, Literal["knew", "review"]]] = Field(
        default=None, description="Flashcards: the student's mark on each card, by its index")
    graded: bool = Field(default=False, description="A quiz checked by the server (the tutor's \"test me\"): "
                                                    "answers sent to /study/answer")


class ReadingPlanRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    topic: Optional[str] = Field(default=None, max_length=4000, description="As for /study; None: the documents")


class ReadPiece(BaseModel):
    key: str = Field(description="Fingerprint of the piece's text")
    file: str
    pages: str = Field(description='"p. 3–17"')
    cached: bool = Field(description="Its notes are already taken")


class ReadingPlan(BaseModel):
    pieces: list[ReadPiece]
    pages_total: int


class ReadPieceRequest(ReadingPlanRequest):
    key: str = Field(min_length=1, max_length=64)


# ─── What OStudy knows about the student (src/learner_store.py) ──────────

ProfileQuestion = Literal["age", "level", "goal", "stuck", "length", "language"]
ProfileValue = Literal["under_15", "15_17", "18_plus",
                       "middle_school", "high_school", "undergraduate", "graduate_or_vocational",
                       "exam_soon", "follow_course", "catch_up",
                       "hint", "method", "worked_example",
                       "short", "balanced", "detailed",
                       "mine", "course", "mine_with_course_terms"]


class Learned(BaseModel):
    question: ProfileQuestion
    value: ProfileValue


class ProfileAnswerRequest(BaseModel):
    question: ProfileQuestion
    value: ProfileValue

    @model_validator(mode="after")
    def _value_of_its_question(self):
        from src.learner_store import QUESTIONS
        if self.value not in QUESTIONS[self.question]:
            raise ValueError(f"{self.value!r} is not an answer to {self.question!r}")
        return self


class SkipRequest(BaseModel):
    question: ProfileQuestion


class QuestionnaireView(BaseModel):
    version: int
    pending: list[ProfileQuestion] = Field(description="Questions still to ask, in order")
    shown: bool
    completed: bool


class Evidence(BaseModel):
    thread_id: Optional[str] = None
    message_id: int


class ProfileItem(BaseModel):
    question: ProfileQuestion
    value: ProfileValue
    source: Literal["declared", "inferred"]
    active: bool = Field(description="Used by the tutor (a deduction not confirmed expires after 6 months)")
    confirmed: bool
    evidence: Optional[Evidence] = Field(default=None, description="The message a deduction came from")
    created_at: float
    updated_at: float


class Deducing(BaseModel):
    allowed: bool = Field(description="OStudy deduces answers from the conversations")
    locked: bool = Field(description="The age keeps deducing off (under 15, or not given)")
    choice: Optional[bool] = Field(default=None, description="The student's own choice; None: the default of the age")


class DeducingRequest(BaseModel):
    on: bool


class ProfileView(BaseModel):
    items: list[ProfileItem]
    deducing: Deducing


class Forgotten(BaseModel):
    question: ProfileQuestion
    value: ProfileValue
    created_at: float


class MemoryTrace(BaseModel):
    ref: str = Field(description="Its name in the evidence of a note")
    kind: Literal["quiz", "flashcard", "question", "exercise", "hint", "check", "simpler", "lookup", "study", "exam"]
    correct: Optional[bool] = Field(description="quiz, check, exam: right or not; flashcard: knew it; None: does not apply")
    notion: Optional[str] = None
    detail: dict = Field(default_factory=dict, description="mode, verdict, rung of the hint, study tool")
    drive_id: Optional[str] = None
    document: Optional[str] = Field(None, description="The name of its document, when it is still indexed")
    page: Optional[int] = None
    thread_id: str
    message_id: int
    created_at: float


class MemoryFact(BaseModel):
    notion: str
    drive_id: Optional[str] = None
    document: Optional[str] = None
    state: Literal["mastered", "working", "weak"]
    mastery: float
    answers: int
    correct: int
    traces: int = Field(description="Traces (L1) behind this fact")
    updated_at: float


class NoteEvidence(BaseModel):
    ref: str
    thread_id: str
    message_id: int


NoteCategory = Literal["level", "difficulty", "explanation", "format", "about"]


class MemoryNote(BaseModel):
    """A sentence a model wrote from the traces (src/observer.py), or the student's own words (added, or edited)."""
    id: int
    category: NoteCategory
    text: str
    edited: bool = Field(description="Written again by the student: the model no longer changes it")
    confirmed: bool
    created_at: float
    updated_at: float
    evidence: list[NoteEvidence]


class NoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class NewNoteRequest(NoteRequest):
    category: NoteCategory = "about"


class RecentNotion(BaseModel):
    notion: str
    drive_id: Optional[str] = None
    document: Optional[str] = None
    traces: int


class RecentPeriod(BaseModel):
    period: Literal["week", "earlier"] = Field(description="The last 7 days, or the 3 weeks before them")
    traces: int
    days: int = Field(description="Days with some work")
    kinds: dict[str, int]
    notions: list[RecentNotion]


class KnownNotion(RecentNotion):
    answers: int
    correct: int


class KnowledgeSheet(BaseModel):
    familiar: list[KnownNotion]
    practicing: list[KnownNotion]
    unsure: list[KnownNotion]
    met: list[KnownNotion] = Field(description="Worked on, not tested enough to say")


class MemoryCounts(BaseModel):
    traces: int
    facts: int
    profile: int = Field(description="Sheets of the synthesis that hold something, out of 4")


class MemoryReader(BaseModel):
    """Who answers first in the tutor mode, and whether it receives what is kept about the student."""
    provider: str
    receives: bool = Field(description="Its terms say that it never trains on the data")


class MemoryLayers(BaseModel):
    """
    L1 traces, L2 what is concluded from them (facts computed by the code, notes
    a model wrote), L3 the synthesis: recent, knowledge, and the notes and
    answers sorted into a profile and preferences.
    """
    traces: list[MemoryTrace] = Field(description="The newest traces, 50 at most")
    facts: list[MemoryFact]
    notes: list[MemoryNote]
    profile: list[ProfileItem]
    recent: list[RecentPeriod]
    knowledge: KnowledgeSheet
    counts: MemoryCounts
    reader: Optional[MemoryReader] = None


class LearnerExport(BaseModel):
    questionnaire: QuestionnaireView
    answers: list[ProfileItem]
    forgotten: list[Forgotten] = Field(description="Deductions the student removed: never made again")
    progress: list[dict] = Field(description="Per document, the mastery of each notion")
    notes: list[MemoryNote] = Field(description="Written by the observer, or by the student once edited")
    forgotten_notes: list[str] = Field(description="Notes the student removed: never written again")
    traces: list[MemoryTrace]
    deducing: Deducing


class FlashcardMarkRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    message_id: int
    card: int = Field(ge=0)
    mark: Optional[Literal["knew", "review"]] = Field(description="None: the mark removed")


class FlashcardMarkResponse(BaseModel):
    card: int
    mark: Optional[Literal["knew", "review"]]


class NotionProgress(BaseModel):
    notion: str
    mastery: Optional[float] = Field(description="Bayesian Knowledge Tracing, once 2 answers checked by the server "
                                                 "rest on it; None before")
    answers: int = Field(description="Answers to the tutor's \"test me\" on this notion")
    correct: int
    cards_known: int
    cards_to_review: int


class DocumentProgress(BaseModel):
    drive_id: str
    name: str
    path: str = Field("", description="Its path in its source (\"SE/Chap2_SGF.pdf\"): the progress is shown by folder")
    notions: list[NotionProgress]


class ProgressView(BaseModel):
    documents: list[DocumentProgress]


class QuizAnswerRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    message_id: int
    question: int = Field(ge=0)
    choice: int = Field(ge=0)


class QuizAnswerResponse(BaseModel):
    question: int
    picked: int = Field(description="The student's first choice (a later one is not kept)")
    correct: bool
    answer: int
    explanation: str = ""


class HintRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    message_id: int
    question: int = Field(ge=0)


class HintResponse(BaseModel):
    question: int
    hints: list[str] = Field(description="The hints of this question so far, the newest last")
    more: bool = Field(description="Another one can be asked")


class ExamAnswerRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    message_id: int
    question: int = Field(ge=0)
    answer: str = Field(min_length=1, max_length=6000)
    answer_seen: bool = Field(default=False, description="The expected answer had been shown: not counted in the mastery")


class StudyRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    skill: Optional[str] = Field(default=None, max_length=40, description="Id of the skill to run")
    kind: Optional[StudyKind] = Field(default=None, description="A built-in skill, when skill is not given")
    topic: Optional[str] = Field(default=None, max_length=4000,
                                 description="What was typed after the tag: a topic, or a text to work on. "
                                             "None: the conversation's documents")
    count: Optional[int] = Field(default=None, ge=1, le=20,
                                 description="Quiz questions (5 by default, 10 at most), flashcards (12, 20 at most) "
                                             "or exam questions (6, 12 at most)")
    part: Optional[int] = Field(default=None, ge=1, le=500,
                                description="Which part of a course longer than one reading (1 by default)")
    depth: Optional[Literal["quick", "full"]] = Field(
        default=None, description="Summary, revision sheet, mind map: quick (the default) or full (every page, "
                                  "from the notes of /study/read)")

    @model_validator(mode="after")
    def _one_skill(self):
        if not (self.skill or self.kind):
            raise ValueError("skill (or kind) is required")
        return self


# ─── Skills ──────────────────────────────────────────────

InputMode = Literal["topic", "text"]
Length = Literal["short", "medium", "long"]


class SkillView(BaseModel):
    id: str
    name: str
    handle: str = Field(description='Called by "@handle"')
    description: str
    renderer: Renderer
    builtin: bool = Field(description="Built-in skills can be deactivated, not edited or deleted")
    active: bool = Field(description='In the "@" list; otherwise only in the library')
    instructions: Optional[str] = Field(default=None, description="The user's skills only")
    input_mode: Literal["topic", "text", "notions"] = Field(
        description='topic: a topic to search; text: a text to work on; notions: "A vs B" (built-in Compare)')
    length: Length
    keywords: list[str] = []


class SkillDraft(BaseModel):
    name: str = Field(max_length=100)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(max_length=5000)
    input_mode: InputMode = "topic"
    length: Length = "medium"


class SkillActive(BaseModel):
    active: bool


class SkillTry(SkillDraft):
    thread_id: str = Field(min_length=1, max_length=100)
    topic: Optional[str] = Field(default=None, max_length=4000)


class ExportSource(BaseModel):
    """A cited page, as listed at the end of an export (the other fields of a source are ignored)."""
    file: str
    page: Union[int, str, None] = None
    format: Optional[str] = None


class ExportRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=200_000, description="The result, in Markdown")
    sources: list[ExportSource] = Field(default=[], max_length=500, description="Listed at the end")


class StudyResponse(BaseModel):
    title: str = Field(description="What was asked, shown as the user's message")
    answer: str = Field(description="Markdown with resolved citations")
    sources: list[Source]
    study: Study
    message_ids: list[int]
    thread_id: str
    model: Optional[str] = None
    notice: Optional[str] = None
    scope: Optional[AnswerScope] = None


class HistoryMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    mode: MessageMode
    sources: list[Source] = []
    refused: bool = False
    unsourced: bool = False
    scope: Optional[AnswerScope] = None
    suggestions: list[Suggestion] = []
    feedback: Optional[Feedback] = None
    study: Optional[Study] = None
    verdict: Optional[Verdict] = None
    policy: Optional[TutorPolicy] = None
    segments: Optional[list[Segment]] = None
    tutor_state: Optional[TutorState] = None


class DeleteMessagesRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    ids: list[int] = Field(max_length=1000)


class DeleteMessagesResponse(BaseModel):
    deleted: int


# ─── Files and sync ──────────────────────────────────────

class CourseRef(BaseModel):
    type: Literal["folder", "file"]
    id: str
    name: str


class OcrProgress(BaseModel):
    file: Optional[str] = None
    page: int = Field(description="Page being read, counted among the pages to read")
    pages: int = Field(description="Pages without text to read")


class FileEntry(BaseModel):
    drive_id: str
    name: str
    path: str
    format: Optional[str] = None
    status: FileStatus
    n_chunks: int
    last_error: Optional[str] = None
    source_id: Optional[str] = Field(default=None, description="The source the file comes from (GET /sources)")
    exam: bool = Field(default=False, description="A past exam (marked by the user, else from its name or folder)")
    exam_marked: Optional[bool] = Field(default=None, description="The user's mark; None: from the name")
    exam_for: Optional[CourseRef] = Field(default=None, description="An exam's course: the folder it is filed in, "
                                                                     "or the one the user chose")
    exam_for_auto: bool = Field(default=False, description="exam_for is the folder it is filed in (not chosen)")
    exam_folder: Optional[str] = Field(default=None, description="An exam's own folder: its course unless chosen")
    ocr: Optional[OcrProgress] = Field(default=None, description="Being indexed: scanned pages read so far")


class ExamMark(BaseModel):
    exam: Optional[bool] = Field(description="True: a past exam; False: not one; None: from its name")


class ExamCourse(BaseModel):
    type: Literal["auto", "folder", "file", "none"] = Field(
        description="auto: the folder it is filed in; folder / file: id; none: no course")
    id: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _needs_id(self):
        if self.type in ("folder", "file") and not self.id:
            raise ValueError("a folder or a file needs its id")
        return self


class CourseSuggestion(BaseModel):
    suggestion: Optional[CourseRef] = Field(description="The folder whose words are closest to the exam's, if clear")


class SourceFileProgress(BaseModel):
    id: str
    name: str
    path: str
    state: Literal["waiting", "reading", "indexed", "empty", "unchanged", "error"]
    error: Optional[str] = None
    ocr: Optional[OcrProgress] = Field(default=None, description="Scanned pages of the file being read")


class SourceProgress(BaseModel):
    """The running sync for one source (and a few seconds after it ends)."""
    state: Literal["listing", "waiting", "reading", "done", "error"]
    total: int = Field(description="Files to read in this sync (new or changed)")
    done: int
    errors: int
    up_to_date: int = Field(description="Files left as they are")
    error: Optional[str] = Field(default=None, description="The source could not be read")
    files: list[SourceFileProgress] = Field(description="Being read, then the next ones waiting, then the last "
                                                        "ones done (most recent first)")
    more_waiting: int = Field(default=0, description="Files waiting that are not in the list")


class SourceInfo(BaseModel):
    """A folder documents are read from: the main Drive folder (.env), an added Drive folder, a folder of this PC."""
    id: str
    kind: Literal["drive", "local"]
    name: str = Field(description="Also the first folder of its files' paths (except the main Drive folder)")
    location: str = Field(description="Drive folder id, or the folder's path on the server's computer")
    main: bool = Field(default=False, description="The Drive folder set in .env: cannot be removed from the app")
    account: str = Field(default="main", description="The Google account a Drive folder is read with")
    account_email: Optional[str] = None
    files: int = Field(default=0, description="Indexed files")
    progress: Optional[SourceProgress] = Field(default=None, description="While a sync runs: what it is doing")


class DriveSourceRequest(BaseModel):
    link: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] = Field(
        description="The folder's Drive address, or its id")
    account: Optional[Annotated[str, StringConstraints(max_length=40)]] = Field(
        default=None, description="The Google account to read it with (GET /accounts); the main one by default")
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]] = None


class LocalSourceRequest(BaseModel):
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]] = None


class GoogleAccount(BaseModel):
    id: str
    email: Optional[str] = None
    main: bool = Field(description="The account of the Drive folder set in .env")
    state: Literal["connected", "not_authorized"]
    message: Optional[str] = None
    sources: list[str] = Field(default_factory=list, description="Names of the Drive folders read with it")


class GoogleAccounts(BaseModel):
    accounts: list[GoogleAccount]
    connecting: bool = Field(description="Google's page for another account waits for the student")
    connected: Optional[str] = Field(default=None, description="Address of the account just connected")
    error: Optional[str] = Field(default=None, description="Why the last connection did not finish")


class AccountRemoved(BaseModel):
    id: str


class DriveFolder(BaseModel):
    id: str
    name: str


class DriveFolders(BaseModel):
    folders: list[DriveFolder]


class FolderEntry(BaseModel):
    name: str
    path: str


class FolderBrowse(BaseModel):
    """The folders inside a folder of the server's computer, to choose a source."""
    path: str
    parent: Optional[str] = None
    folders: list[FolderEntry]
    documents: int = Field(description="Documents OStudy can read directly in this folder")


class SourceRemoved(BaseModel):
    id: str
    files: int = Field(description="Files removed from the index now")
    later: bool = Field(default=False, description="A sync is running: its files leave the index when it ends")


class FolderPicked(BaseModel):
    """The system's "choose a folder" window, opened on the server's computer."""
    available: bool = Field(description="False: no window can be opened there (Docker, remote server)")
    path: Optional[str] = Field(default=None, description="The chosen folder; None if the window was closed")


class FileAction(BaseModel):
    status: Literal["excluded", "restored"]
    drive_id: str


class ImportJob(BaseModel):
    """One imported file. queued / indexing: sent to Drive, indexed in the background (poll GET /imports)."""
    job_id: str
    file_name: str
    status: Literal["uploading", "queued", "indexing", "indexed", "empty", "duplicate", "error"]
    drive_id: Optional[str] = None
    chunks: int = 0
    duplicate_of: Optional[str] = Field(default=None, description="Path of the document with the same content")
    error: Optional[str] = None
    ocr: Optional[OcrProgress] = Field(default=None, description="Being indexed: scanned pages read so far")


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
    ocr: Optional[OcrProgress] = Field(default=None, description="Scanned pages being read now")


class SyncStarted(BaseModel):
    started: bool
    already_running: bool


class DriveStatus(BaseModel):
    """Read without any network call: the token on disk and the last refusal from Google."""
    state: Literal["connected", "not_authorized", "not_configured", "connecting"]
    message: Optional[str] = None


class DriveConnect(BaseModel):
    started: bool = Field(description="False: a Google consent page is already waiting")


class LlmQuota(BaseModel):
    """Daily limit of the answer model (requests: only from providers that say it, e.g. Groq)."""
    model: str
    provider: str
    exhausted: bool = Field(description="Its daily quota is used up (a 429 of the daily quota)")
    back_at: Optional[str] = Field(default=None, description="When it can answer again (ISO time)")
    backup: Optional[str] = Field(default=None, description="Provider and model answering meanwhile; None: none")
    requests_limit: Optional[int] = None
    requests_left: Optional[int] = None
    requests_reset_at: Optional[str] = None


class Health(BaseModel):
    status: Literal["ok"]
    # The rest only with a session: the state of the account's own workspace
    sync: Optional[SyncStatus] = None
    indexed_files: Optional[int] = None
    drive: Optional[DriveStatus] = None
    llm: Optional[LlmQuota] = None
    signed_in: bool = False


# ─── Audio ───────────────────────────────────────────────

class Transcription(BaseModel):
    text: str
    language: Optional[str] = None
    language_probability: float


class ErrorResponse(BaseModel):
    detail: str


# ─── Settings ────────────────────────────────────────────
# An API key is accepted in requests only; responses carry a masked hint.

ProviderName = Literal["groq", "openrouter", "nvidia", "cerebras", "sambanova", "gemini", "mistral", "github",
                       "ollama"]
UserRole = Literal["rag", "tutor", "planner", "direct"]
ApiKey = Annotated[str, StringConstraints(min_length=8, max_length=512, pattern=r"^\S+$")]


class ModelOption(BaseModel):
    id: str                      # "provider:model"
    model: str
    reasoning_effort: bool
    json_mode: bool
    context_window: int
    streaming: bool


class ProviderStatus(BaseModel):
    name: ProviderName
    label: str
    needs_key: bool
    key_setting: Optional[str] = None        # environment variable used as fallback
    key_source: Optional[Literal["settings", "env", "none"]] = None   # None: no key yet
    key_hint: Optional[str] = None           # "gsk_…a1B2", never the key itself
    models: list[ModelOption]
    signup_url: Optional[str] = Field(default=None, description="Where to create a key")
    offer: str = Field(default="", description="The free offer, data use included")
    price: Literal["free", "card", "paid", "local"] = Field(
        default="free", description="free plan, payment method asked, subscription, or this computer")


ReasoningLevel = Literal["low", "medium", "high"]


class RoleModel(BaseModel):
    role: UserRole
    label: str
    model: str                               # "provider:model" in use
    source: Literal["settings", "default"]   # default: .env, or the answer model
    reasoning: Optional[ReasoningLevel] = Field(default=None, description="Chosen in Settings; none: the default")
    reasoning_default: ReasoningLevel
    reasoning_supported: bool = Field(description="The model in use takes a reasoning level")


class AdvancedSetting(BaseModel):
    name: str
    value: Union[str, int, float, bool, None]
    note: str


class OllamaModel(BaseModel):
    model: str
    size_gb: float


class RecommendedModel(OllamaModel):
    note: str


class OllamaState(BaseModel):
    running: bool
    version: Optional[str] = None
    models: list[OllamaModel] = Field(description="Installed in Ollama")


class ModelDownload(BaseModel):
    model: str
    status: str
    completed: int = 0
    total: int = 0
    error: Optional[str] = None
    done: bool = False


class LocalModeView(BaseModel):
    """Local mode: every answer written by an Ollama model on this computer, no other provider called."""
    enabled: bool
    allowed: bool = Field(default=False, description="The user lets OStudy answer with this computer's models")
    model: Optional[str] = Field(default=None, description="The Ollama model chosen")
    served: Optional[str] = Field(default=None, description="The model made from it with the right context")
    context_tokens: int
    ollama: OllamaState
    recommended: list[RecommendedModel]
    pull: Optional[ModelDownload] = None


OllamaModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class LocalModeRequest(BaseModel):
    enabled: bool
    model: Optional[OllamaModelName] = Field(default=None, description="Needed to turn it on")


class ModelDownloadRequest(BaseModel):
    model: OllamaModelName


class LocalAllowRequest(BaseModel):
    allowed: bool


class LocalModelRequest(BaseModel):
    model: OllamaModelName


# off: Ollama is not running; not_allowed: the user has not let OStudy use this computer's models
ModelState = Literal["ready", "no_key", "retired", "off", "not_allowed"]


class ChainModel(BaseModel):
    """One provider of a model in the order: "provider:model", and whether it can answer now."""
    ref: str
    provider: ProviderName
    model: str
    state: ModelState


class ChainGroup(BaseModel):
    name: str
    refs: list[ChainModel]


class ChainView(BaseModel):
    groups: list[ChainGroup]
    saved: bool = Field(description="False: built from the older settings until the user saves an order")


class ChainGroupRequest(BaseModel):
    name: str = Field(default="", max_length=60)
    refs: list[Annotated[str, StringConstraints(min_length=3, max_length=200)]] = Field(min_length=1, max_length=20)


class ChainRequest(BaseModel):
    groups: list[ChainGroupRequest] = Field(max_length=50)


class ChainAddRequest(BaseModel):
    provider: ProviderName
    model: str = Field(min_length=1, max_length=200)
    name: Optional[str] = Field(default=None, max_length=60)


class ListedModel(BaseModel):
    id: str
    context_window: Optional[int] = None
    free: Optional[bool] = None              # OpenRouter says which models cost nothing
    known: bool = False                      # described in the app (reasoning level, JSON mode)


class ProviderModelsView(BaseModel):
    models: list[ListedModel]
    error: Optional[str] = None              # the list could not be read: the known models are given


class SettingsView(BaseModel):
    providers: list[ProviderStatus]
    chain: ChainView
    roles: list[RoleModel]
    fallback_order: list[ProviderName]
    fallback_models: dict[str, str] = Field(default={}, description="Backup provider -> model chosen when it "
                                                                    "does not offer the same model")
    advanced: list[AdvancedSetting]


class ApiKeyRequest(BaseModel):
    api_key: ApiKey


class KeyTestRequest(BaseModel):
    api_key: Optional[ApiKey] = None         # omitted: test the saved key
    model: Optional[str] = Field(default=None, min_length=1, max_length=200)


class KeyTestResult(BaseModel):
    ok: bool
    model: str
    message: str
    latency_ms: Optional[int] = None


class RoleModelsRequest(BaseModel):
    """Role -> "provider:model"; null or "" goes back to the default. Same for the reasoning level."""
    models: dict[UserRole, Optional[str]] = {}
    reasoning: dict[UserRole, Optional[ReasoningLevel]] = {}


class FallbackRequest(BaseModel):
    order: list[ProviderName] = Field(min_length=1, max_length=20)
    models: Optional[dict[ProviderName, Optional[str]]] = Field(
        default=None, description="Backup model per provider; null or '' is the same model, else its first")


class FallbackView(BaseModel):
    order: list[ProviderName]
    models: dict[str, str]


class UsageRow(BaseModel):
    day: str
    provider: str
    model: str
    requests: int
    input_tokens: int
    output_tokens: int
    fallbacks: int               # answers served here because another provider's quota was used up
    answers: int = 0             # calls that answered a question (Documents or Direct mode)
    answer_ms: int = 0           # their summed duration…
    answers_timed: int = 0       # …over this many of them (calls before durations were kept count 0)


class RateLimitRow(BaseModel):
    """Last quota state announced by the provider (Groq sends it with every answer)."""
    provider: str
    model: str
    observed_at: str
    limit_requests: Optional[int] = None       # per day on Groq
    remaining_requests: Optional[int] = None
    reset_requests: Optional[str] = None
    limit_tokens: Optional[int] = None         # per minute on Groq
    remaining_tokens: Optional[int] = None
    reset_tokens: Optional[str] = None


class SharedKeysView(BaseModel):
    """Today's use of the server's keys (.env) by an account other than the computer owner's."""
    used: int
    limit: int


class UsageView(BaseModel):
    days: list[UsageRow]
    rate_limits: list[RateLimitRow]
    shared_keys: Optional[SharedKeysView] = None     # None: the owner's account, or no limit


# ─── Document viewer ─────────────────────────────────────

class SlideParagraph(BaseModel):
    text: str
    level: int = 0


class SlideBlock(BaseModel):
    type: Literal["text", "table", "image"]
    paragraphs: list[SlideParagraph] = []
    rows: list[list[str]] = []
    src: Optional[str] = None                # data:image/... only
    alt: Optional[str] = None


class Slide(BaseModel):
    number: int
    title: Optional[str] = None
    blocks: list[SlideBlock]
    notes: Optional[str] = None


class DocumentView(BaseModel):
    """What the viewer shows. pdf: fetch /files/{id}/content; html: sanitized HTML (DOCX)."""
    kind: Literal["pdf", "html", "slides", "text"]
    name: str
    format: str
    html: Optional[str] = None
    slides: Optional[list[Slide]] = None
    text: Optional[str] = None
    markdown: bool = False
    truncated: bool = False
    omitted_images: int = 0


# ─── Accounts ────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)
    name: Optional[str] = Field(None, max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)


class AccountView(BaseModel):
    email: str
    name: Optional[str] = None
    password: bool              # signs in with a password
    google: bool                # signs in with Google
    computer_owner: bool        # the first account: the computer's folders, the Drive folder of .env
    email_verified: bool = False
    photo: bool = False         # GET /auth/me/photo gives it


class ProfileRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=80)


class PasswordChangeRequest(BaseModel):
    current: Optional[str] = Field(None, max_length=200, description="Not asked of an account without a password")
    new: str = Field(..., max_length=200)


class SessionView(BaseModel):
    id: str
    device: str                 # "Firefox on Windows"
    created_at: float
    last_used: float
    current: bool               # the session asking


class SessionsView(BaseModel):
    sessions: list[SessionView]


class SessionsEnded(BaseModel):
    ended: int


MailLanguage = Literal["en", "fr", "es", "ar"]


class MailRequest(BaseModel):
    lang: MailLanguage = "en"


class ResetRequest(BaseModel):
    email: str = Field(..., max_length=254)
    lang: MailLanguage = "en"


class TokenRequest(BaseModel):
    token: str = Field(..., max_length=200)


class NewPasswordRequest(BaseModel):
    token: str = Field(..., max_length=200)
    password: str = Field(..., max_length=200)


class MailSent(BaseModel):
    sent: bool


class DeleteAccountRequest(BaseModel):
    confirmation: str = Field(..., max_length=254, description="The password, or the address for a Google account")


class AuthMethods(BaseModel):
    password: bool
    google: bool                # "Continue with Google" is set up on this server
    mail: bool = False          # e-mails can be sent (address check, forgotten password)
    first: bool                 # no account yet: the page opens on "Create account"


class SignedOut(BaseModel):
    signed_out: bool


# ChatResponse names Study and Learned before they are defined
ChatResponse.model_rebuild()

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="frontend/public/brand/ostudy-logo-large-blanc.svg">
    <img src="frontend/public/brand/ostudy-logo-large.svg" alt="OStudy — أستاذي" width="320">
  </picture>
</p>

<p align="center">
  <strong>A tutor that answers from your own courses and shows the page.</strong><br>
  OStudy reads your lecture notes, slides and PDFs, answers from them, cites the exact file and page,<br>
  and says so when the answer is not there.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-0b7c84" alt="Python 3.11">
  <img src="https://img.shields.io/badge/FastAPI-API-0b7c84" alt="FastAPI">
  <img src="https://img.shields.io/badge/React-18-0b7c84" alt="React 18">
  <img src="https://img.shields.io/badge/Qdrant-1.20-0b7c84" alt="Qdrant 1.20">
  <img src="https://img.shields.io/badge/Status-Beta-e8a33d" alt="Status: beta">
  <img src="https://img.shields.io/badge/License-MIT-101c2e" alt="MIT License">
</p>

<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#measured-results">Results</a> ·
  <a href="#how-an-answer-is-made">How it works</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#limits">Limits</a> ·
  <a href="#contact">Contact</a>
</p>

![A question answered from the course: the cited page is open beside the conversation, with the passage highlighted](site/assets/guide/source.webp)

> **OStudy is in beta.** It works end to end and is tested on real courses, but it is still under active development: features, interface and results may change between versions. Feedback and bug reports are very welcome.

**أستاذي** (*ustādhī*) means "my teacher" in Arabic. OStudy runs on your computer, with the AI provider you choose or a local model. The interface speaks English, French, Arabic and Spanish.

## What it does

### Answers with their pages

Every number in an answer is a page of your course. Click it and the document opens beside the conversation, at the cited page, with the passage highlighted.

![An answer with numbered citations and its two sources](site/assets/guide/answer.webp)

### Three ways to answer

| Mode | What it does |
|---|---|
| **Tutor** (default) | Your course first, with its pages. What the course does not say is explained apart, in a labelled box. |
| **Course only** | Only what your documents say. When they do not cover the question, OStudy refuses instead of guessing. |
| **Direct** | General knowledge, without documents and without sources. |

![A tutor answer in two parts: what the course says, then a general explanation shown apart](site/assets/guide/tutor.webp)

### Hints before the solution

Paste an exercise: the tutor gives one hint at a time, and asks for your attempt before the full solution. Send your attempt and it tells you what is right, what is missing and what to try next.

![The first hint of an exercise, instead of its solution](site/assets/guide/exercise.webp)

### Study tools made from your own pages

Type `@` in the question box: quiz, flashcards (with an export for Anki), mind map, revision sheet, summary, comparison and exam questions in the style of your past exams. You can also write your own tools.

| Quiz | Flashcards | Mind map |
|---|---|---|
| ![A corrected quiz](site/assets/guide/quiz.webp) | ![Flashcards](site/assets/guide/flashcards.webp) | ![A mind map of CPU scheduling](site/assets/guide/mindmap.webp) |

### It adapts, and you stay in control

OStudy remembers your level, your goal and what your answers say about each notion. You can read, change, export or erase all of it. Under 15, or while the age is not given, nothing is deduced from the conversations.

| My progress | What OStudy knows about you | Dark theme |
|---|---|---|
| ![Progress for each notion of a chapter](site/assets/guide/progress.webp) | ![Everything the tutor knows about the student](site/assets/guide/memory.webp) | ![The same conversation in the dark theme](site/assets/guide/dark.webp) |

### And also

- **Sources**: Google Drive folders (several accounts), folders of the computer read in place, or files dropped in the window. PDF, Word, PowerPoint, text, Markdown, Google Docs and Slides.
- **Scanned PDFs** read by OCR on the computer (Latin script).
- **Conversations limited** to chosen documents or folders.
- **Nine AI providers** behind one client (Groq, OpenRouter, NVIDIA, Cerebras, SambaNova, Gemini, Mistral, GitHub Models, Ollama), with a backup chain when a daily limit is reached. The answer says when another model took over.
- **Local mode**: every answer written by an Ollama model on the computer.
- **Accounts**: each one has its own documents, conversations and settings. API keys are stored encrypted.
- **Voice input** (Whisper, local) and **export** to Word, PDF or Markdown.

The app has its own illustrated guide, on its home page (`site/guide.html`).

## Measured results

Course only mode, full pipeline, on a fixed set of 82 questions ([run](evaluation/runs/2026-12-02_1155_no_expansion_judge.json)). "Before" is the same system before the retrieval and prompt work ([run](evaluation/runs/2026-10-27_0054_baseline_judge.json)).

| Metric | Before | After |
|---|---|---|
| Expected pages among the passages given to the model (Recall@10 after reranking) | 0.893 | **0.960** |
| Claims supported by the passages (faithfulness, LLM judge) | 0.943 | **0.963** |
| Refusal F1 on questions the courses do not cover | 0.688 | **0.833** |
| Answerable questions refused by mistake | 14.1% | **4.2%** |
| Citations to a passage the model was not given | 0% | **0%** |
| Sentences without a citation | 50% | **37%** |
| Complete answer, p50 / p95 | 16.1 s / 31.5 s | **3.3 s / 7.6 s** |

Correctness against the reference answers is 0.971 after. The figure from before (0.984) is not comparable: most of the questions in two parts were refused, so they were not judged.

Read these numbers with their limits: the test set was written with a language model from the courses and has not been reviewed by hand, each figure comes from a single run, and the judge belongs to the same model family as the generator. The method, the rejected experiments and every run are in [`evaluation/`](evaluation/README.md).

## How an answer is made

The model writes the sentences. The code decides what it may read, and checks what it cites.

```mermaid
flowchart LR
    Q([Question]) --> P[Plan<br/>complete a follow-up,<br/>split a double question]
    P --> S[Search<br/>dense e5 + BM25,<br/>fused by rank]
    S --> R[Rerank<br/>cross-encoder,<br/>30 to at most 10]
    R --> G{Best score<br/>high enough?}
    G -- no --> N([Not in your documents])
    G -- yes --> W[Write<br/>from labelled<br/>passages]
    W --> C[Check<br/>labels become<br/>file and page]
    C --> A([Answer])
```

In Tutor mode, a question the course does not cover is not refused: it gets a general explanation, labelled as not from the course.

A few decisions behind it:

- **Refusing is decided by the code**, from a reranker score calibrated on the test set, not by the model. It is stable from one run to the next and costs no model call. The threshold must be calibrated again when the reranker changes.
- **Citations are labels, not text.** The model writes `[C1]`; the code turns it into a file and a page, and removes any label it did not give.
- **Rank fusion runs in the client.** Qdrant ordered ties differently from one call to the next, which made evaluations impossible to reproduce.
- **Each part of a double question is searched on its own.** Recall@10 on those questions went from 0.615 to 0.896.
- **Multi-query and HyDE were measured, then turned off.** The reranker absorbed their gain, for one more model call per question.
- **Document text is data, never instructions.** Passages that give orders to the assistant are filtered, and links absent from the documents are removed from answers.

```mermaid
flowchart TB
    UI["Interface<br/>React"] -- "REST, streamed answers" --> API["API<br/>FastAPI"]
    API --> GEN["Generation<br/>course, tutor, direct, study tools"]
    API --> RET["Retrieval<br/>plan, hybrid search, rerank"]
    API --> ING["Ingestion<br/>sync, extraction, OCR, chunking"]
    GEN --> LLM["AI provider<br/>or Ollama"]
    RET --> QD[("Qdrant<br/>dense + sparse vectors")]
    ING --> QD
    ING --> SRC["Google Drive<br/>local folders"]
    API --> DB[("SQLite<br/>conversations, accounts, settings")]
```

| Layer | Choice |
|---|---|
| Interface | React 18, react-markdown, pdf.js |
| API | FastAPI, Pydantic, SQLite |
| Default model | `openai/gpt-oss-20b` on Groq |
| Embeddings | `intfloat/multilingual-e5-small` |
| Sparse search | BM25 weights, hashed tokens, IDF by Qdrant |
| Reranker | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` |
| OCR, voice | RapidOCR, Whisper, both local |
| Quality | pytest, Jest, ruff, retrieval gate in CI |

## Getting started

You need [Docker](https://www.docker.com/), Python 3.11, and either a free key from one AI provider (for example [Groq](https://console.groq.com)) or [Ollama](https://ollama.com).

```bash
git clone https://github.com/ilyass-bouchnafa/driverag.git
cd driverag
python -m venv venv
source venv/bin/activate              # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                  # add one provider key here, or later in Settings
python scripts/build_site.py          # the home page and the guide
```

### Google Drive (optional)

Skip this step to use only folders of your computer. Files dropped in the window are saved in Google Drive, so they need it.

1. In the [Google Cloud Console](https://console.cloud.google.com/), enable the **Google Drive API**.
2. Create **OAuth 2.0 credentials** of type *Desktop application* and save them as `credentials/credentials.json`.
3. Put the ID of your course folder in `GOOGLE_DRIVE_FOLDER_ID` (`.env`).
4. Authorize once: `python -m src.ingestion.auth`.

OStudy asks to read Drive, and to write only the files it creates itself.

### With Docker

```bash
docker compose up -d --build          # then open http://localhost:8080
```

The models for search, OCR and voice are downloaded on first use. Folders of your computer must be mounted to be visible: see the comment in [`docker-compose.yml`](docker-compose.yml). Ports are bound to `127.0.0.1`.

### For development

You also need Node.js 18 or later, and FFmpeg for voice input.

```bash
docker compose up -d qdrant
uvicorn backend.main:app --reload --port 8000     # API, schema on /docs
cd frontend && npm install && npm start           # interface on http://localhost:3000
```

The first account created on a computer owns it: only that account can add folders of the computer.

### Tests

```bash
pip install -r requirements-dev.txt
pytest                                # no API key needed: the models are replaced by fakes
ruff check .
python -m evaluation.gate             # search quality on a small public corpus
cd frontend && npm test -- --watchAll=false
```

CI runs all four at each push, with the interface build.

## Project structure

```
backend/        API: chat, study tools, documents, accounts, learner, settings
src/
  ingestion/    Drive and local folders, extraction, OCR, chunking, sync
  retrieval/    query planner, hybrid search, reranking, second chance
  generation/   course, tutor and direct answers, study tools, citation checks
  llm/          providers, backup chain, local mode
frontend/       React interface (four languages, light and dark themes)
site/           home page, guide, about, contact, privacy (static, no framework)
evaluation/     test sets, runner, metrics, judge, runs
scripts/        site build, backup
tests/          Python tests
```

Useful commands: `python scripts/backup.py` copies the databases and the index. The copy holds the key that decrypts your API keys: keep it private.

## Privacy

The index, the conversations and the settings stay on your computer. To write an answer, the question and the passages found are sent to the provider you chose. In local mode, no text is sent to an AI provider.

## Limits

- **An answer can misread a page.** The citation is there so that you can check.
- **Languages.** The 82 questions are in French (74) and English (8). Arabic and Spanish work, but are not measured, and search is weaker on some of their questions.
- **Tutor mode** has its own test set of 92 items, but no complete run yet: its scores are not published here. A hint can sometimes say more than it should.
- **OCR** reads Latin script only, about 7 s per page, and not the pictures inside Word or PowerPoint files.
- **Small corpus.** The measurements come from 23 documents of one student. Nothing here shows how the system behaves on a much larger library.
- **Reranking on CPU** takes most of the time of an answer.

## License

[MIT](LICENSE). Built by [Ilyass Bouchnafa](https://github.com/ilyass-bouchnafa).

## Contact

Questions, ideas or a bug: [ilyass.bouchnafa33@gmail.com](mailto:ilyass.bouchnafa33@gmail.com) · [LinkedIn](https://www.linkedin.com/in/ilyass-b-394949364/) · or open an issue.

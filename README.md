# MeetingMind

Turn a meeting recording and its agenda into a report you can check against the original discussion. Review the summary, inspect slides captured from the video, and check proposed action items before sharing the minutes.

[Try the demo](#try-the-demo) · [Local setup](#local-setup) · [Email automation](automation/n8n/README.md) · [API](#api) · [Full project notes](https://github.com/VaasuDhawale/Meeting-Mind-/blob/b458c5e5eca274c0a4603cd0d780f12ae17e88cb/README.md)

![Executive summary from a sample MeetingMind report](docs/screenshots/01_model_executive_summary.png)

## Try the demo

After [starting both services](#local-setup), open the [dashboard](http://127.0.0.1:5173) and run the faculty demo. It uses a generated video and a sample agenda, so you can explore the report without uploading a private recording.

1. Read the executive summary and pick a decision to verify.
2. Compare the decision with its supporting text. Check the recording if the wording or speaker is unclear.
3. Review the task owner and deadline before exporting an editable DOCX or a PDF for distribution.

<details>
<summary>View the sample action items and decisions</summary>

![Sample actions and decisions with supporting evidence](docs/screenshots/04_action_items_decisions.png)

</details>

## How it works

```mermaid
flowchart TD
    A["Audio or video"] --> B["Audio preparation with FFmpeg"]
    A --> C["OpenCV keyframes for video"]
    B --> D["Speech recognition"]
    E["Optional agenda or slides"] --> F["Document text"]
    D --> G["Topic and action extraction"]
    F --> G
    G --> H["Session report"]
    C --> H
    H --> I["Dashboard and downloads"]
```

| Stage | Implementation |
| --- | --- |
| Input | Upload one recording, such as MP4, WAV or MP3. Add a PDF, PPTX or plain text document for context. |
| [Media analysis](backend/app/services/media_service.py) | FFmpeg extracts audio from video. OpenCV captures frames for visual review. |
| [Transcription](backend/app/services/transcription_service.py) | Faster Whisper runs locally on CPU. The service also supports OpenAI and AssemblyAI. Timestamp availability depends on the transcription method. |
| [Meeting analysis](backend/app/services/nlp_ai_service.py) | The local pipeline uses TF-IDF and TextRank to identify important terms and sentences. The service also supports OpenAI and Gemini. |
| [Session storage](backend/app/db/session.py) | FastAPI uses SQLAlchemy with SQLite by default. Media and report files live in local storage. |
| Review and export | The React and TypeScript dashboard displays results. The API offers PDF, DOCX, Markdown, JSON and text downloads. |

**Check the source before sharing.** A planned task in an agenda can appear in the analysis even if nobody agreed to it during the meeting. Confirm assignments and dates against the recording. The sample demo includes agenda text, so its report cannot establish speech recognition accuracy.

## Local setup

These Windows PowerShell instructions use Python 3.12, Node.js 22.12+ with npm, Git and FFmpeg. Verify that `ffmpeg -version` works before starting.

### 1. Start the backend

```powershell
git clone https://github.com/VaasuDhawale/Meeting-Mind-.git
Set-Location Meeting-Mind-
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

To use OpenAI, install `".[dev,openai]"` instead. Your OpenAI account also needs credit, because its free tier does not include the models used here. The first local transcription may download model weights. If you set up this environment with an earlier version of these steps, run `pip uninstall opencv-python` first, because it clashes with the headless build listed in [the package manifest](backend/pyproject.toml).

Check [API health](http://127.0.0.1:8000/api/v1/health). In development, [Swagger UI](http://127.0.0.1:8000/docs) lists the available requests.

### 2. Start the dashboard

Open a second PowerShell terminal at the root of the cloned repository.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the dashboard](http://127.0.0.1:5173). [Vite](frontend/vite.config.ts) forwards `/api` and `/static` requests to the backend on port 8000.

### 3. Send the minutes by email (optional)

With n8n, a reviewer gets the draft minutes by email when an analysis finishes. The participants get the PDF report only after the reviewer approves it. A web form for submitting recordings is included.

This is off by default. The [n8n guide](automation/n8n/README.md) sets it up with a test inbox on your computer. The results page then shows whether n8n received the meeting.

### Configuration and privacy

- **Configuration** — With the commands above, [the settings module](backend/app/config.py) reads `backend/.env`. Use the defaults for the local demo. Keep credentials out of Git.
- **Network access** — Configured cloud providers can receive meeting content. The speech recognition fallback can also call Google if SpeechRecognition is installed. Review the selected processing path before using sensitive recordings. If you turn on the email automation, n8n receives the title, summary, decisions and tasks of every new analysis.
- **File access** — [The API](backend/app/main.py) serves only the extracted video frames, under `/static/keyframes`. It has no login, so keep this development setup on loopback and use sample material for demonstrations.

## API

The [session routes](backend/app/api/v1/sessions.py) use the prefix `/api/v1/sessions`. To run the demo directly from PowerShell, use the following request.

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/sessions/demo"
```

| Method and path after the prefix | Purpose |
| --- | --- |
| `POST /analyze` | Send multipart form data with required `file` and optional `document`, `title` and `provider`. |
| `GET /{session_id}` | Retrieve a session by its ID. |
| `POST /{session_id}/notify` | Send a meeting to n8n again. The reviewer can get a second email. |
| `GET /{session_id}/pdf` or `/docx` | Download the formatted report. |
| `GET /{session_id}/json`, `/markdown` or `/txt` | Export the report for further processing. |
| `GET /{session_id}/transcript-pdf` or `/transcript-txt` | Download the transcript separately. |

## Testing

The [original evaluation](https://github.com/VaasuDhawale/Meeting-Mind-/blob/b458c5e5eca274c0a4603cd0d780f12ae17e88cb/README.md) recorded 18 passing backend tests and one warning on Windows with Python 3.14.5. That run measured automated checks, not transcript accuracy or report quality.

Run these checks from the repository root after installing dependencies.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -v
Pop-Location
npm.cmd --prefix frontend run build
```

The tests use a temporary database and folder, so your own meetings stay unchanged.

For an end-to-end check, run the demo, open the exported PDF and DOCX, and compare one decision with the displayed report. Repeat with a short recording whose contents you know to check transcription separately.

## Project background

MeetingMind is a final-year Problem-Based Learning project. The [original project documentation](https://github.com/VaasuDhawale/Meeting-Mind-/blob/b458c5e5eca274c0a4603cd0d780f12ae17e88cb/README.md) includes the design rationale, evaluation notes and original licensing statement.

Maintained by [Pranav Dhawale](https://github.com/VaasuDhawale).

## Current media constraints

The backend defaults to 500 MiB per media upload and 50 MiB per document.
Set `MAX_VIDEO_SIZE_MB` and `MAX_DOCUMENT_SIZE_MB` in the environment or `.env` to change these limits.

Audio and video analysis require `ffprobe` on PATH. The server rejects media exceeding `MAX_MEDIA_DURATION_SECONDS` (default 7200 seconds). Longer recordings are not tested.
Verify `ffprobe -version` before starting the backend.
If duration cannot be determined, the API returns 422 instead of inventing a duration.

On a PC with 16 CPU threads, the local engine needed 7 minutes for a small two-hour test video. A Full HD video takes a few minutes more.
OpenAI and Gemini get the whole transcript with its times and the document text, up to 400,000 characters. Two hours of speech have about 120,000.
Long recordings were only tested with simulated cloud services, not with the real ones.

The analyze route runs in the request, not as a durable background job. The dashboard waits for up to 60 minutes.
Resumable uploads, quality modes and segment retry are not implemented.

"""The PDF and Word reports call a recording what the analysis found, not what a word suggests."""

from pathlib import Path

import docx
import pdfplumber
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1 import sessions
from app.config import settings
from app.main import app
from app.services import nlp_ai_service
from app.services.docx_service import generate_meeting_docx_report
from app.services.nlp_ai_service import sanitize_llm_intelligence_result
from app.services.pdf_service import generate_meeting_pdf_report

LESSON = "Lecture / Educational Session"
# The label, the heading in the PDF and the heading in the Word report
EXPECTED = {
    "business_meeting": ("Business Meeting", "Meeting Overview", "2. Meeting & Session Overview"),
    "educational_video": (LESSON, "Session Overview", "2. Lecture & Subject Overview"),
    "informational_video": ("Informational Session", "Session Overview", "2. Session Overview"),
}


@pytest.fixture(autouse=True)
def temporary_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "reports_dir", str(tmp_path))


def read_pdf(path):
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() for page in pdf.pages).split("\n")


def read_word(path):
    return [paragraph.text for paragraph in docx.Document(path).paragraphs]


def labels(pdf, word):
    """The labels that both reports print below the title."""
    [pdf_label] = [line.removeprefix("Type: ") for line in pdf if line.startswith("Type: ")]
    [word_label] = [line.split(" • ")[1] for line in word if line.startswith("Executive Report • ")]
    return pdf_label, word_label


def create_reports(**session):
    data = {
        "title": "Recording 12",
        "summary": "A short recording.",
        "transcript": "Hello everyone.",
        "key_discussion_points": [{"point": "The start"}],
        "open_questions": [{"question": "What comes next?"}],
        "important_moments": [{"title": "The start"}],
        **session,
    }
    return (
        read_pdf(generate_meeting_pdf_report(dict(data), "test")),
        read_word(generate_meeting_docx_report(dict(data), "test")),
    )


@pytest.mark.parametrize("session_type", EXPECTED)
def test_both_reports_print_the_type_that_the_analysis_found(session_type):
    label, pdf_heading, word_heading = EXPECTED[session_type]
    # "organ", "learn", "course", "api" and "question" used to decide, even inside other words
    pdf, word = create_reports(
        session_type=session_type,
        title="Reorganization of the Learning Group",
        summary="Of course the rapid implementation in scikit-learn raised a question.",
    )
    assert labels(pdf, word) == (label, label)
    assert pdf_heading in pdf
    assert word_heading in word


@pytest.mark.parametrize("title, label", [
    ("Interview with Asha", "Interview / Q&A Session"),
    ("Q&A with the founders", "Interview / Q&A Session"),
    ("API walkthrough", "Technical Walkthrough"),
    ("Login page demo", "Technical Walkthrough"),
    ("Democracy in the City", "Informational Session"),
])
def test_the_title_can_name_a_recording_that_is_no_meeting_or_lesson(title, label):
    for session_type, expected in (
        ("informational_video", label),
        ("business_meeting", "Business Meeting"),  # it does not overrule the analysis
    ):
        reports = create_reports(session_type=session_type, title=title)
        assert labels(*reports) == (expected, expected)


def test_meetings_saved_without_a_type_are_classified_again():
    for title, transcript, label in (  # the old analysis did not store it
        ("Recording 12", "Of course Priya will organize it by Friday.", "Business Meeting"),
        ("Daily Life of Human Organs", "The kidney is awake.", LESSON),
        ("Recording 12", "It is raining today.", "Informational Session"),
    ):
        assert labels(*create_reports(title=title, transcript=transcript)) == (label, label)


def test_only_an_analyzed_meeting_says_that_it_has_no_tasks():
    row = "— None recorded. — —"
    assert row in create_reports(session_type="business_meeting")[0]
    assert row not in create_reports(session_type="educational_video")[0]
    # The analysis of an older meeting may have missed its tasks
    assert row not in create_reports(title="Team Meeting")[0]


@pytest.mark.parametrize("answer, local_type, session_type", [
    ("educational_video", "business_meeting", "educational_video"),
    ("lecture", "business_meeting", "educational_video"),
    ("Tutorial", "business_meeting", "educational_video"),
    ("business_meeting", "educational_video", "business_meeting"),
    ("Business Meeting", "educational_video", "business_meeting"),
    # Neither of the two: the tasks that the model found must stay
    ("presentation", "educational_video", "informational_video"),
    ("educational_video|business_meeting", "educational_video", "informational_video"),
    # The local rule decides only without an answer
    ("", "educational_video", "educational_video"),
    (None, "business_meeting", "business_meeting"),
])
def test_type_names_from_cloud_models(answer, local_type, session_type):
    report = {"session_type": answer, "action_items": [{"task": "Send the slides"}]}
    result = sanitize_llm_intelligence_result(report, local_type)
    assert result["session_type"] == session_type
    assert len(result["action_items"]) == (session_type != "educational_video")


@pytest.mark.asyncio
async def test_the_type_is_saved_and_used_for_new_files(monkeypatch, tmp_path):
    async def transcribe(*args, **kwargs):
        return {"text": "Priya will fix the login page by Friday.", "segments": []}

    async def openai(*args):  # does not agree with the local rule
        return {"session_type": "lecture", "summary": "How to describe a task."}

    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(sessions, "probe_duration_seconds", lambda path: 8.0)
    monkeypatch.setattr(sessions, "transcribe_audio", transcribe)
    monkeypatch.setattr(nlp_ai_service, "run_openai_pipeline", openai)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/sessions/analyze",
            files={"file": ("recording 12.wav", b"audio", "audio/wav")},
            data={"provider": "openai", "api_key": "key"},
        )
        session = response.json()
        url, files = f"/api/v1/sessions/{session['id']}", []
        for _ in range(2):  # the second time, both files are missing and are created again
            for kind, read in (("pdf", read_pdf), ("docx", read_word)):
                assert (await client.get(f"{url}/{kind}")).status_code == 200
                path = Path(settings.reports_dir) / f"report_{session['id']}.{kind}"
                files.append(read(path))
                path.unlink()
        await client.delete(url)
    assert session["session_type"] == "educational_video"
    assert labels(*files[:2]) == labels(*files[2:]) == (LESSON, LESSON)

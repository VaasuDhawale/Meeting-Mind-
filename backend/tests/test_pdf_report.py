"""The PDF prints everything the analysis found, however long the meeting was."""

import pdfplumber
import pytest
from PIL import Image

from app.config import settings
from app.services.pdf_service import generate_meeting_pdf_report

TABLE_HEADER = "Owner Task Deadline Status"
HEADINGS = {
    "Decisions", "Action Items", TABLE_HEADER, "Open Questions", "Risks / Blockers",
    "Important Moments", "Topics / Mind Map", "Meeting Screenshots",
}


@pytest.fixture
def pdf_pages(tmp_path, monkeypatch):
    """Build the PDF of a meeting with this many tasks and return the lines of each page."""
    monkeypatch.setattr(settings, "reports_dir", str(tmp_path))
    screenshot = tmp_path / "screenshot.jpg"
    Image.new("RGB", (1280, 720), "navy").save(screenshot)

    def build(tasks, decisions=2, moments=6, topics=6, screenshots=0):
        meeting = {
            "title": "Weekly Sync",
            "session_type": "business_meeting",
            "summary": "The team reviewed the plan.",
            "meeting_overview": "The meeting covered the budget, hosting and testing. " * 10,
            "key_discussion_points": [{"point": f"Point {i:02}"} for i in range(9)],
            "decisions": [{"decision": f"Decision {i:02}"} for i in range(decisions)],
            "action_items": [
                {"task": f"Task {i:02}", "owner": "Priya Sharma", "deadline": "By Friday"}
                for i in range(tasks)
            ],
            "open_questions": [{"question": f"Question {i:02}?"} for i in range(3)],
            "risks_blockers": [{"risk": f"Risk {i:02}"} for i in range(3)],
            "important_moments": [{"title": f"Moment {i:02}"} for i in range(moments)],
            "topics_mind_map": [f"Topic {i:02}" for i in range(topics)],
            "video_analysis": {"keyframes": [{"path": str(screenshot)}] * screenshots},
            "transcript_lines": [{"formatted": "00:00 Welcome to the weekly sync."}],
        }
        with pdfplumber.open(generate_meeting_pdf_report(meeting, "test")) as pdf:
            # The last line is the page number
            return [page.extract_text().split("\n")[:-1] for page in pdf.pages]

    return build


def test_every_item_is_printed_once(pdf_pages):
    text = " ".join(line for page in pdf_pages(tasks=40, decisions=12) for line in page)
    for name, count in {
        "Point": 9, "Decision": 12, "Task": 40, "Question": 3, "Risk": 3, "Moment": 6, "Topic": 6,
    }.items():
        assert [text.count(f"{name} {i:02}") for i in range(count)] == [1] * count, name


def test_task_table_repeats_its_header_on_every_page(pdf_pages):
    pages = [page for page in pdf_pages(tasks=60) if any("By Friday" in line for line in page)]
    assert len(pages) > 1
    assert all(TABLE_HEADER in page for page in pages)


def test_no_page_is_empty_or_ends_with_a_heading(pdf_pages):
    for tasks in range(10, 46):
        pages = pdf_pages(tasks)
        assert all(pages), f"empty page with {tasks} tasks"
        assert not {page[-1] for page in pages} & HEADINGS, f"lonely heading with {tasks} tasks"


def test_short_meeting_keeps_its_first_page_apart(pdf_pages):
    first, second, transcript = pdf_pages(tasks=2)
    assert first[-1].startswith("Moment 02")
    assert second[0].startswith("Moment 03")
    assert transcript[0] == "Evidence Transcript"


def test_transcript_follows_directly_when_there_is_no_second_page(pdf_pages):
    first, transcript = pdf_pages(tasks=2, moments=3, topics=0)
    assert first[-1].startswith("Moment 02")
    assert transcript[0] == "Evidence Transcript"


def test_long_meeting_continues_without_a_gap(pdf_pages):
    first, second, transcript = pdf_pages(tasks=25)
    assert "By Friday" in first[-1]
    assert any("Moment 02" in line for line in second)
    assert any("Topic 05" in line for line in second)
    assert transcript[0] == "Evidence Transcript"


def test_first_screenshot_stays_with_its_heading(pdf_pages):
    pages = pdf_pages(tasks=25, screenshots=1)
    [page] = [page for page in pages if "Meeting Screenshots" in page]
    assert page[-1].startswith("Evidence timestamp")

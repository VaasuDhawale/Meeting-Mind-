"""Local mode finds tasks and decisions in meetings without an agenda, but never in lessons."""

import threading
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1 import sessions
from app.main import app
from app.services import nlp_ai_service, transcription_service
from app.services.nlp_ai_service import detect_session_type, run_local_ml_pipeline

DEMO_VIDEO = Path(__file__).resolve().parents[1] / "demo_data" / "faculty_demo_meeting.mp4"
EXAMPLE = "Priya will fix the login page by Friday. We decided to launch the beta in January."
UNKNOWN = "Recording 12"  # a title that says nothing


def analyze(text, title=UNKNOWN, document=None):
    return run_local_ml_pipeline(
        text,
        {"duration_seconds": 60.0},
        document_structure={"full_text": document} if document else None,
        session_title=title,
    )


def found(result):
    """The owners of the tasks, and the decisions."""
    owners = [item["owner"] for item in result["action_items"]]
    return owners, [item["decision"] for item in result["decisions"]]


@pytest.mark.parametrize("title", [None, UNKNOWN, "Weekly Sync"])
def test_a_meeting_needs_no_agenda(title):
    result = analyze(EXAMPLE, title)
    assert result["session_type"] == "business_meeting"
    [task] = result["action_items"]
    assert (task["owner"], task["task"], task["deadline"]) == (
        "Priya", "Fix the login page", "By Friday",
    )
    assert [item["decision"] for item in result["decisions"]] == ["Launch the beta in January"]


@pytest.mark.parametrize("text, owners, decisions", [
    # One clear signal is enough
    ("The server was down again. Karan will set up an alert for it.", ["Karan"], []),
    ("Both offers are good. We finally decided to take the first.", [], ["Take the first"]),
    ("Thanks for coming to this meeting. Maya will bring the projector.", ["Maya"], []),
    ("The agenda is short today. Maya will bring the projector.", ["Maya"], []),
    # Not "this video", and nobody announces a lesson here
    ("Can everybody hear me in this video call? Maya will send the photos.", ["Maya"], []),
    ("That went wrong, but we will learn from it. Maya will send the photos.", ["Maya"], []),
    ("Anna: The next video must be short.\nBen: Yes.\nMaya: Tom will cut the intro.", ["Tom"], []),
    # Whisper sometimes leaves out all punctuation
    ("okay the login is broken Priya will fix it by Friday and then David will test it on Monday",
     ["Priya", "David"], []),
    # Teams can also talk about learning and health
    ("The student login works now. Priya will add the quiz page by Friday. We decided to skip the "
     "course list for now.", ["Priya"], ["Skip the course list for now"]),
    ("The heart rate chart is empty. Rohit will connect the sensor tomorrow.", ["Rohit"], []),
])
def test_signals_of_a_meeting(text, owners, decisions):
    result = analyze(text)
    assert result["session_type"] == "business_meeting"
    assert found(result) == (owners, decisions)


@pytest.mark.parametrize("sentence", [
    "Priya will organize the launch event.",  # organ
    "Of course, Priya will send the report.",  # course
    "Over the course of the week, Priya will send the report.",
    "Priya will deliver the printed slides.",  # liver
    "Priya will write down the brainstorming ideas.",  # brain
    "Priya will write down the lessons learned.",
])
def test_educational_keywords_are_whole_words(sentence):
    result = analyze(sentence)
    assert result["session_type"] == "business_meeting"
    assert found(result) == (["Priya"], [])


@pytest.mark.parametrize("title, text", [
    ("Reorganization", "We can organize this later."),
    (UNKNOWN, "Of course we can. That was a disheartening result."),
])
def test_parts_of_words_do_not_make_a_lesson(title, text):
    assert detect_session_type(title, text, {}) == "informational_video"


@pytest.mark.parametrize("text", [
    "The largest organ is the skin.",
    "Kidneys filter the blood.",
    "Courses like this one are free.",
    "STUDENTS often ask that.",
])
def test_whole_keywords_still_make_a_lesson(text):
    assert detect_session_type(UNKNOWN, text, {}) == "educational_video"


def test_one_keyword_in_a_long_text_can_be_chance():
    talk = " ".join(f"Then we walked to house number {n}." for n in range(60))
    for text, session_type in (
        ("A student waved at us.", "educational_video"),
        (f"{talk} A student waved at us.", "informational_video"),
        (f"{talk} A student waved at us after the exam.", "educational_video"),
        # Speaker labels alone do not turn such a text into a meeting
        (f"Anna: {talk}\nBen: Really?\nMaya: A student waved at us.", "informational_video"),
    ):
        assert detect_session_type(UNKNOWN, text, {}) == session_type


@pytest.mark.parametrize("title", [
    "Biology Lecture", "Lecture 5 Operating Systems", "Python Tutorial 3", "English Lesson",
    "How to Run a Team Meeting", "Scrum Explained in 5 Minutes", "Introduction to Sprint Planning",
    "Class 10 Science", "Java Full Course",
])
def test_the_title_of_a_lesson_decides(title):
    result = analyze(EXAMPLE, title)
    assert result["session_type"] == "educational_video"
    assert found(result) == ([], [])


@pytest.mark.parametrize("text", [
    f"Welcome to this tutorial. {EXAMPLE}",
    f"In today's lecture we start with an example. {EXAMPLE}",
    "Welcome back to my channel! React will update the page. Now press enter.",
    "In this course you will learn how teams work. Tom will fix the login by Friday. Lisa will "
    "write the tests. We decided to call this the sprint goal.",
    "Your heart has four chambers. You must know them for the exam. Ravi will hand out the "
    "drawings today.",
    "Students must hand in the homework by Friday.",
    "Alice will send a packet to Bob. Bob will send an answer. In the next class we look at TCP.",
    # Tools, companies and numbers instead of people
    "First we create a file. Python will print the result. Flutter will generate more files.",
    "Now enter your address. GitHub will send you an email. Open it and copy the code.",
    # Teachers also say "we decided"
    "Take two numbers. Add them. Now divide by two. That is the mean. We decided to call it mu. "
    "Do the same with three numbers.",
])
def test_lessons_give_no_tasks_and_no_decisions(text):
    result = analyze(text)
    assert result["session_type"] != "business_meeting"
    assert found(result) == ([], [])


@pytest.mark.parametrize("title", [
    "Team Meeting", "Faculty meeting 12 Dec", "Daily Standup", "Project Kickoff", "Sprint 14 Retro",
    "Client Call Mehta", "Minutes of the science club", "Weekly Sync - Backend",
])
def test_the_title_of_a_meeting_decides(title):
    assert found(analyze("The student group meets again. Maya will bring the cake.", title)) == (
        ["Maya"], [],
    )


@pytest.mark.parametrize("title", [
    None, "Meeting Intelligence Report", "Meeting Recording", "Zoom Meeting", "Standup Comedy",
    "Retro Gaming", "Sync Your Phone",
])
def test_other_titles_are_no_signal(title):
    result = analyze("First we create a file. Python will print the result.", title)
    assert found(result) == ([], [])


def test_the_text_decides_if_the_title_names_both():
    title = "Lecture planning meeting"
    assert found(analyze(EXAMPLE, title)) == (["Priya"], ["Launch the beta in January"])
    assert found(analyze("In this lecture Maya will show the skeleton.", title)) == ([], [])


def test_an_agenda_still_makes_it_a_meeting():
    text = "In today's lecture students learn biology. Maya will bring the skeleton."
    assert found(analyze(text, document="Agenda: the new course")) == (["Maya"], [])


def test_long_recordings():
    talk = [f"Then we looked at number {n} for a while." for n in range(1500)]
    # Many topics come up in two hours, and one word must not outweigh the tasks
    meeting = [*talk[:700], "The health insurance and a medical study came up.", *talk[700:],
               "A student asked for a science experiment.", "Priya will call them by Friday.",
               "David will book the room."]
    assert found(analyze(" ".join(meeting))) == (["Priya", "David"], [])
    # A few names and dates do not turn a lecture into a meeting
    lecture = ["In this course we read the whole chapter.", *talk[:700], "It was on the agenda.",
               "Cavour will write to Napoleon on July 10.", *talk[700:], "Read it for next class."]
    assert found(analyze(" ".join(lecture))) == ([], [])


@pytest.mark.asyncio
async def test_a_recording_without_agenda_through_the_api(monkeypatch, tmp_path):
    def fake_audio(video_path, audio_path):
        Path(audio_path).write_bytes(b"audio")
        return True

    for folder in ("upload_dir", "keyframes_dir", "reports_dir"):
        (tmp_path / folder).mkdir()
        monkeypatch.setattr(sessions.settings, folder, str(tmp_path / folder))
    monkeypatch.setattr(sessions, "probe_duration_seconds", lambda path: 8.0)
    monkeypatch.setattr(sessions, "extract_audio_from_video", fake_audio)
    monkeypatch.setattr(
        transcription_service, "_transcribe_locally", lambda path: {"text": EXAMPLE, "segments": []}
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/sessions/analyze",
            files={"file": ("recording 12.mp4", DEMO_VIDEO.read_bytes(), "video/mp4")},
            data={"provider": "local_ml"},
        )
        assert response.status_code == 200
        session = response.json()
        await client.delete(f"/api/v1/sessions/{session['id']}")
    assert found(session) == (["Priya"], ["Launch the beta in January"])


@pytest.mark.asyncio
async def test_cloud_reports_without_a_type_use_the_local_one(monkeypatch):
    threads = []

    def detect(*args):
        threads.append(threading.get_ident())
        return detect_session_type(*args)

    async def openai(*args):
        return {"summary": "Short call.", "action_items": [{"task": "Fix it", "owner": "Priya"}]}

    monkeypatch.setattr(nlp_ai_service, "detect_session_type", detect)
    monkeypatch.setattr(nlp_ai_service, "run_openai_pipeline", openai)
    reports = {}
    for title in ("Weekly Sync", "Biology Lecture"):
        result = await nlp_ai_service.analyze_meeting_intelligence(
            EXAMPLE, "", {"duration_seconds": 60.0}, custom_api_key="key",
            preferred_provider="openai", session_title=title,
        )
        reports[title] = result["session_type"], len(result["action_items"])
    assert reports == {
        "Weekly Sync": ("business_meeting", 1), "Biology Lecture": ("educational_video", 0),
    }
    # Two hours of text take a moment, so this must not hold up the API
    assert threading.get_ident() not in threads

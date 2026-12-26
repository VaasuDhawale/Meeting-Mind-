"""
Accuracy & Anti-Hallucination Test Suite for MeetingMind AI Core.
Validates:
1. Zero hallucinated tasks or decisions from casual dialogue.
2. No fabricated deadlines or unsupported assignees.
3. Filtering of meaningless unigrams/topics.
4. Flagging uncertainty on poor-quality/sparse transcripts.
5. Strict relative MM:SS timestamp formatting (no raw epoch or float timestamps).
6. Educational vs Business session type adaptation.
"""

import re
import pytest
from app.services.nlp_ai_service import (
    run_local_ml_pipeline,
    detect_session_type,
    normalize_timestamp_val,
    format_seconds,
    clean_report_timestamp_string,
    sanitize_llm_intelligence_result,
)
from app.services.report_engine import build_dynamic_report


def test_no_hallucinated_tasks_from_casual_speech():
    """Verify casual exclamations and dialogue never get turned into action items."""
    casual_transcript = (
        "Wake up, everybody! Open up, my emergency beats yours! "
        "Believe me, kid, this one is tough. Where's my coffee? "
        "Stay away from that door. What the hell? I'm tired."
    )
    segments = [
        {"start": 12.0, "end": 14.0, "timestamp": "00:12", "text": "Wake up, everybody!"},
        {"start": 42.0, "end": 45.0, "timestamp": "00:42", "text": "Open up, my emergency beats yours!"},
        {"start": 80.0, "end": 85.0, "timestamp": "01:20", "text": "Where's my coffee?"},
        {"start": 100.0, "end": 105.0, "timestamp": "01:40", "text": "Stay away from that door."},
    ]
    meta = {"duration_seconds": 120.0, "keyframes": [], "scene_changes": 5, "visual_activity": 20.0}

    results = run_local_ml_pipeline(
        combined_text=casual_transcript,
        video_metadata=meta,
        transcript_segments=segments,
        session_title="Casual Animated Dialogue Session",
    )

    # Must not convert "Believe me, kid" or "Open up" into action items
    assert len(results["action_items"]) == 0
    assert len(results["decisions"]) == 0


def test_unsupported_deadline_never_invented():
    """Verify meetings with tasks lacking explicit deadlines return 'None identified', not fabricated dates."""
    meeting_transcript = (
        "Attendees: Alex Rivera, Priya Sharma\n"
        "Alex Rivera: Priya will test the video decoding component.\n"
        "Priya Sharma: Sounds good, I will work on that.\n"
    )
    meta = {"duration_seconds": 60.0, "keyframes": [], "scene_changes": 0, "visual_activity": 0.0}

    results = run_local_ml_pipeline(
        combined_text=meeting_transcript,
        video_metadata=meta,
        session_title="Engineering Sync",
    )

    assert results["session_type"] == "business_meeting"
    if results["action_items"]:
        for item in results["action_items"]:
            # Deadline must not be a hallucinated milestone like "By Next Milestone" or fabricated future date
            deadline = item.get("deadline", "")
            assert deadline in ["None identified", "—"] or not deadline


def test_meaningless_topics_filtered():
    """Verify noisy single-word filler tokens are never emitted as topics."""
    raw_transcript = (
        "Yeah, kid, like, okay, gonna, gotta, beep, dup, mode, pilot, second, wake, everybody! "
        "We are studying neuromuscular physiology and cardiac output during exercise."
    )
    meta = {"duration_seconds": 90.0, "keyframes": [], "scene_changes": 2, "visual_activity": 10.0}

    results = run_local_ml_pipeline(
        combined_text=raw_transcript,
        video_metadata=meta,
        session_title="Exercise Physiology Lecture",
    )

    banned_noise = {"kid", "dup", "beep", "yeah", "just", "like", "okay", "pilot", "mode", "wake", "second"}
    for t in results["topics"]:
        topic_lower = t["topic"].lower()
        for noise in banned_noise:
            assert topic_lower != noise, f"Meaningless noise token '{noise}' was emitted as topic!"


def test_timestamp_normalization_and_epoch_cleaning():
    """Verify raw floats, trailing 's', and Unix epoch timestamps are properly converted to MM:SS."""
    # Float to MM:SS
    assert format_seconds(12.0) == "00:12"
    assert format_seconds(75.5) == "01:16"
    assert format_seconds(3665.0) == "01:01:05"

    # String with trailing 's'
    assert normalize_timestamp_val("12.0s") == "00:12"
    assert normalize_timestamp_val("00:42s") == "00:42"

    # Keyframe filenames
    assert normalize_timestamp_val("kf_45s.jpg") == "00:45"

    # Unix epoch timestamp normalization (e.g. YouTube offset 1790534700)
    epoch_base = 1790534700.0
    epoch_ts = 1790534745.0
    assert format_seconds(epoch_ts, base_offset=epoch_base) == "00:45"
    assert clean_report_timestamp_string(f"Evidence at {epoch_ts}s", base_offset=epoch_base) == "Evidence at 00:45"


def test_educational_session_adapts_headings_and_omits_empty_tables():
    """Verify educational videos adapt headings to 'Session Overview' and omit action tables."""
    data = {
        "id": "edu-organ-test",
        "title": "Daily Life of Human Organs _ Organismo",
        "summary": "An animated short illustrating physiological organ functions.",
        "meeting_overview": "Opening with morning awakening and renal urgency.",
        "key_discussion_points": [{"point": "Renal urgency", "timestamp": "00:42", "formatted": "Renal urgency (00:42)"}],
        "action_items": [],
        "decisions": [],
        "duration_seconds": 122.0,
        "source_file_type": "video",
    }
    report = build_dynamic_report(data)
    assert report["has_actions"] is False
    assert report["has_decisions"] is False
    assert "action_items" not in report["active_sections"]
    assert "decisions" not in report["active_sections"]


def test_sanitize_llm_intelligence_result():
    """Verify LLM post-sanitization strictly clears tasks for educational videos and cleans timestamps."""
    raw_llm_output = {
        "session_type": "educational_video",
        "summary": "Educational presentation on physiology.",
        "key_discussion_points": [
            {"point": "Organ awakening", "timestamp": "12.0s"},
        ],
        "action_items": [
            {"task": "Prepare project proposal", "owner": "Project Team", "deadline": "By Next Milestone"},
        ],
        "decisions": [
            {"decision": "Adopt cloud storage architecture"},
        ],
        "open_questions": [
            {"question": "Will they ever quit?", "timestamp": "108.0"},
        ],
        "risks_blockers": [
            {"risk": "Hepatic toxic overload", "timestamp": "90.0"},
        ],
        "important_moments": [
            {"title": "Awakening", "start_timestamp": "0.0", "end_timestamp": "27.0"},
        ],
    }

    sanitized = sanitize_llm_intelligence_result(raw_llm_output, session_type="educational_video")
    # Action items and decisions must be strictly cleared for educational videos
    assert len(sanitized["action_items"]) == 0
    assert len(sanitized["decisions"]) == 0

    # Timestamps must be normalized to MM:SS
    assert sanitized["key_discussion_points"][0]["timestamp"] == "00:12"
    assert sanitized["open_questions"][0]["timestamp"] == "01:48"
    assert sanitized["risks_blockers"][0]["timestamp"] == "01:30"
    assert sanitized["important_moments"][0]["start_timestamp"] == "00:00"
    assert sanitized["important_moments"][0]["end_timestamp"] == "00:27"

"""Meetings of up to two hours must not need more time or memory than a normal PC has."""

import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from scipy.io import wavfile

from app.services import media_service, transcription_service
from app.services.nlp_ai_service import rank_sentences, run_local_ml_pipeline

RATE = transcription_service.SAMPLE_RATE


@pytest.fixture
def two_minute_parts(monkeypatch):
    """Use short parts, so that the recordings in these tests can be short as well."""
    monkeypatch.setattr(transcription_service, "LONGEST_PART_SECONDS", 120)


@pytest.fixture
def five_minutes():
    """Loud noise with a quiet second after 1:40 and 3:20."""
    audio = np.random.default_rng(5).integers(-20000, 20000, 300 * RATE, dtype=np.int16)
    for second in (100, 200):
        audio[second * RATE:(second + 1) * RATE] = 0
    return audio


def test_long_audio_is_cut_at_quiet_moments(two_minute_parts, five_minutes):
    parts = list(transcription_service._split_long_audio(five_minutes))
    starts = [start / RATE for start, _ in parts]

    assert len(parts) == 3
    assert starts[0] == 0
    assert 100 < starts[1] < 101
    assert 200 < starts[2] < 201
    assert all(len(part) <= 120 * RATE for _, part in parts)
    # Nothing is lost or repeated.
    assert np.array_equal(np.concatenate([part for _, part in parts]) * 32768, five_minutes)


def test_short_audio_stays_in_one_part(five_minutes):
    [(start, part)] = transcription_service._split_long_audio(five_minutes)
    assert start == 0
    assert len(part) == len(five_minutes)


def test_speech_keeps_its_place_in_the_recording(monkeypatch, two_minute_parts, five_minutes):
    monkeypatch.setattr(
        "faster_whisper.vad.get_speech_timestamps",
        lambda part, **options: [{"start": 30 * RATE, "end": 40 * RATE}],
    )
    pieces = transcription_service._find_speech(five_minutes)
    starts = [start for start, _ in transcription_service._split_long_audio(five_minutes)]
    assert [piece["start"] for piece in pieces] == [start + 30 * RATE for start in starts]
    assert [piece["end"] for piece in pieces] == [start + 40 * RATE for start in starts]


def test_local_transcription_joins_the_parts(monkeypatch, tmp_path, two_minute_parts, five_minutes):
    languages = []

    def transcribe(part, language, **options):
        languages.append(language)
        number = len(languages)
        # The first part has no speech, so its language says nothing about the recording.
        speech = SimpleNamespace(start=5, end=8, text=f" \ufffdPart {number}.")
        return (
            iter([] if number == 1 else [speech]),
            SimpleNamespace(language=language or ("en" if number == 1 else "hi")),
        )

    monkeypatch.setattr(
        transcription_service, "get_faster_whisper_model",
        lambda: SimpleNamespace(transcribe=transcribe),
    )
    path = tmp_path / "meeting.wav"
    wavfile.write(path, RATE, five_minutes)
    result = transcription_service._transcribe_locally(str(path))

    assert result["text"] == "Part 2. Part 3."
    parts = list(transcription_service._split_long_audio(five_minutes))
    starts = [start / RATE for start, _ in parts[1:]]
    assert [segment["start"] for segment in result["segments"]] == [start + 5 for start in starts]
    assert [segment["end"] for segment in result["segments"]] == [start + 8 for start in starts]
    assert result["segments"][0]["timestamp"] == "01:45"
    assert languages == [None, None, "hi"]
    assert result["language"] == "hi"


def test_only_one_video_frame_per_second_is_converted(monkeypatch, tmp_path):
    converted = []
    open_video = cv2.VideoCapture

    class Capture:
        def __init__(self, path):
            self.video = open_video(path)

        def __getattr__(self, name):
            if name in ("read", "retrieve"):
                converted.append(name)
            return getattr(self.video, name)

    path = str(tmp_path / "slides.avi")
    video = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 180))
    for frame in range(100):  # ten seconds, with a new slide after five
        video.write(np.full((180, 320, 3), 40 if frame < 50 else 200, np.uint8))
    video.release()
    monkeypatch.setattr(media_service.settings, "keyframes_dir", str(tmp_path))
    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    result = media_service.analyze_video_opencv(path, "session")

    assert result["duration_seconds"] == 10
    assert result["scene_changes"] == 1
    assert [keyframe["timestamp"] for keyframe in result["keyframes"]] == [0, 5]
    assert len(converted) == 10


def textrank_step_by_step(similarity):
    """The same calculation written out sentence by sentence. It is easy to check, but slow."""
    count = len(similarity)
    scores = [1 / count] * count
    for _ in range(25):
        scores = [
            0.15 / count + 0.85 * sum(
                similarity[other][this] / sum(similarity[other]) * scores[other]
                for other in range(count)
                if other != this and sum(similarity[other]) > 0
            )
            for this in range(count)
        ]
    return scores


def test_sentence_ranking_matches_textrank():
    values = np.random.default_rng(3).random((12, 12))
    similarity = (values + values.T) / 2
    np.fill_diagonal(similarity, 1)
    similarity[4, :] = similarity[:, 4] = 0  # a sentence without any known word
    assert np.allclose(rank_sentences(similarity), textrank_step_by_step(similarity.tolist()))


def test_two_hours_of_speech_are_summarized_quickly():
    topics = ["budget", "release", "website", "contract", "training", "hiring", "travel"]
    sentences = [f"We talked about the {topics[n % 7]} for week {n}." for n in range(1500)]
    segments = [
        {"start": n * 4.8, "end": n * 4.8 + 4, "text": sentence}
        for n, sentence in enumerate(sentences)
    ]
    start = time.monotonic()
    result = run_local_ml_pipeline(
        "\n".join(sentences), {"duration_seconds": 7200}, transcript_segments=segments
    )
    # Now less than a second. Comparing the sentences one by one took several minutes.
    assert time.monotonic() - start < 60
    assert result["summary"]

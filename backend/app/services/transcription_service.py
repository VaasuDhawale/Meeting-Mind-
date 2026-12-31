"""
Transcription Service: Multi-provider speech-to-text with Faster-Whisper (Local Neural Model),
OpenAI, AssemblyAI, and SpeechRecognition fallback.
Extracts full text and timestamped segments for rich evidence citation and screenshot alignment.
"""

import asyncio
import io
import os
import re
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
import httpx
import numpy as np
import structlog
from app.config import settings
from app.services.assembly_segments import assembly_words_to_segments
from app.services.file_stream import stream_file_chunks
from app.services.provider_keys import select_api_key

logger = structlog.get_logger()

SAMPLE_RATE = 16000

# This model returns no timestamps. Speech is sent in short pieces instead, and each piece
# keeps its own start time. This also stays below the 25 MB limit for one file.
OPENAI_MODEL = "gpt-transcribe"
OPENAI_PIECE_SECONDS = 15
OPENAI_PARALLEL_REQUESTS = 8

# Speech recognition needs about 4 GB of memory for one hour of audio in one part.
LONGEST_PART_SECONDS = 600

# Global model cache to avoid reloading weights repeatedly
_faster_whisper_model = None

# Local transcription uses one shared model and most of the CPU, so jobs take turns.
# Waiting jobs queue on the event loop and do not hold a worker thread.
_local_transcription_lock = asyncio.Lock()


def format_seconds(seconds: float | int | str | None, base_offset: float = 0.0) -> str:
    """Format seconds or epoch timestamp into video-relative MM:SS or HH:MM:SS."""
    if seconds is None or seconds == "":
        return "00:00"
    try:
        s_val = str(seconds).strip().rstrip("s")
        if re.match(r"^\d{1,2}:\d{2}(?::\d{2})?$", s_val):
            return s_val
        val = float(s_val)
        if val > 100000:
            val = max(0.0, val - base_offset) if base_offset > 0 else 0.0
        secs = int(max(0.0, round(val)))
        h = secs // 3600
        m = (secs % 3600) // 60
        s = secs % 60
        if h > 0:
            return f"{h:02d}:{m:02d}:{s:02d}"
        return f"{m:02d}:{s:02d}"
    except (ValueError, TypeError):
        return "00:00"


def get_faster_whisper_model():
    """Lazy load faster-whisper model (preferring base for accuracy, falling back to tiny)."""
    global _faster_whisper_model
    if _faster_whisper_model is None:
        try:
            from faster_whisper import WhisperModel
            try:
                logger.info("Initializing Faster-Whisper local model (base int8)")
                _faster_whisper_model = WhisperModel("base", device="cpu", compute_type="int8")
            except Exception as e_base:
                logger.info("Base model unavailable, falling back to tiny int8", error=str(e_base))
                _faster_whisper_model = WhisperModel("tiny", device="cpu", compute_type="int8")
        except Exception as exc:
            logger.warning("Failed to load Faster-Whisper model", error=str(exc))
            return None
    return _faster_whisper_model


def _decode_audio(audio_path: str) -> np.ndarray:
    """Read a recording of any supported format as 16-bit mono samples."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", audio_path]
    command += ["-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    return np.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout, np.int16)


def _split_long_audio(audio: np.ndarray) -> Iterator[tuple[int, np.ndarray]]:
    """Yield parts of up to ten minutes as numbers from -1 to 1, each with its first sample."""
    longest = LONGEST_PART_SECONDS * SAMPLE_RATE
    minute, block = 60 * SAMPLE_RATE, SAMPLE_RATE // 2
    start = 0
    while len(audio) - start > longest:
        # Cut in the quietest half second of the last minute, so that no word is split.
        last_minute = audio[start + longest - minute:start + longest].astype(np.float32)
        loudness = np.abs(last_minute).reshape(-1, block).mean(axis=1)
        end = start + longest - minute + int(loudness.argmin()) * block + block // 2
        yield start, audio[start:end].astype(np.float32) / 32768
        start = end
    yield start, audio[start:].astype(np.float32) / 32768


def _find_speech(audio: np.ndarray) -> list[dict[str, int]]:
    """Group speech into pieces of up to 15 seconds, cut at pauses where possible."""
    from faster_whisper.vad import get_speech_timestamps

    pieces: list[dict[str, int]] = []
    for offset, part in _split_long_audio(audio):
        for speech in get_speech_timestamps(
            part, min_silence_duration_ms=500, max_speech_duration_s=OPENAI_PIECE_SECONDS
        ):
            start, end = offset + speech["start"], offset + speech["end"]
            if pieces and end - pieces[-1]["start"] <= OPENAI_PIECE_SECONDS * SAMPLE_RATE:
                pieces[-1]["end"] = end
            else:
                pieces.append({"start": start, "end": end})
    return pieces


def _transcribe_with_openai(audio_path: str, api_key: str) -> dict[str, Any] | None:
    """Call the OpenAI transcription API. This blocks, so run it in a worker thread."""
    from openai import OpenAI
    from scipy.io import wavfile

    client = OpenAI(api_key=api_key)
    audio = _decode_audio(audio_path)
    pieces = _find_speech(audio)

    def transcribe(piece: dict[str, int]) -> Any:
        wav = io.BytesIO()
        wavfile.write(wav, SAMPLE_RATE, audio[piece["start"]:piece["end"]])
        return client.audio.transcriptions.create(
            model=OPENAI_MODEL, file=("speech.wav", wav.getvalue())
        )

    # The answers keep the order of the pieces. After an error, waiting pieces are not sent.
    with ThreadPoolExecutor(max_workers=OPENAI_PARALLEL_REQUESTS) as pool:
        answers = list(pool.map(transcribe, pieces))

    segments = []
    for piece, answer in zip(pieces, answers, strict=True):
        text = answer.text.strip()
        if text:
            start = piece["start"] / SAMPLE_RATE
            segments.append({
                "start": round(start, 2),
                "end": round(piece["end"] / SAMPLE_RATE, 2),
                "timestamp": format_seconds(start),
                "text": text,
            })

    if segments:
        languages = [language.code for answer in answers for language in answer.languages or []]
        return {
            "text": " ".join(segment["text"] for segment in segments),
            "segments": segments,
            "provider": f"OpenAI ({OPENAI_MODEL})",
            "language": languages[0] if languages else "en",
            "quality_note": None,
        }
    return None


def _transcribe_locally(audio_path: str) -> dict[str, Any]:
    """Try Faster-Whisper, then SpeechRecognition. This blocks, so run it in a worker thread."""
    # 1. Faster-Whisper Local Neural Model (High performance, zero cost, exact timestamps)
    try:
        model = get_faster_whisper_model()
        if model is not None:
            logger.info("Transcribing with Faster-Whisper local neural model", audio_path=audio_path)
            segments = []
            text_parts = []
            last_text = ""
            language = None
            for first_sample, part in _split_long_audio(_decode_audio(audio_path)):
                part_start = first_sample / SAMPLE_RATE
                # A numpy array bypasses PyAV version incompatibilities
                segments_gen, info = model.transcribe(
                    part,
                    language=language,
                    beam_size=5,
                    vad_filter=True,
                    vad_parameters=dict(min_silence_duration_ms=400),
                    condition_on_previous_text=False,
                    temperature=[0.0, 0.2],
                )
                for seg in segments_gen:
                    # Whisper sometimes writes a broken character where a section starts.
                    clean_seg_text = seg.text.replace("\ufffd", "").strip()
                    # Exclude hallucinated repetitive loops or empty single-char strings
                    if clean_seg_text and len(clean_seg_text) > 1 and clean_seg_text != last_text:
                        st = part_start + float(seg.start)
                        et = part_start + float(seg.end)
                        segments.append({
                            "start": round(st, 2),
                            "end": round(et, 2),
                            "timestamp": format_seconds(st),
                            "text": clean_seg_text,
                        })
                        text_parts.append(clean_seg_text)
                        last_text = clean_seg_text
                if segments:
                    language = info.language  # the first speech decides for the whole recording

            full_text = " ".join(text_parts).strip()
            if full_text:
                word_count = len(full_text.split())
                quality_note = None
                if word_count < 25:
                    quality_note = "Limited speech detected in audio stream. Dialogue consists of brief exclamations or character vocalizations."
                logger.info(
                    "Faster-Whisper transcription completed",
                    segments_count=len(segments),
                    words_count=word_count,
                    language=language,
                )
                return {
                    "text": full_text,
                    "segments": segments,
                    "provider": "Faster-Whisper (Local Neural Model)",
                    "language": language,
                    "quality_note": quality_note,
                }
    except Exception as exc:
        logger.warning("Faster-Whisper transcription encountered an error", error=str(exc))

    # 2. SpeechRecognition Fallback (chunked for long audio)
    logger.info("Using SpeechRecognition engine fallback")
    try:
        import speech_recognition as sr
        recognizer = sr.Recognizer()
        with sr.AudioFile(audio_path) as source:
            dur = source.DURATION or 60.0
            segments = []
            text_parts = []
            # Process in 15-second chunks for better timestamp granularity
            chunk_len = 15.0
            curr_offset = 0.0
            while curr_offset < dur:
                audio_data = recognizer.record(source, duration=min(chunk_len, dur - curr_offset))
                chunk_start = curr_offset
                curr_offset += chunk_len
                try:
                    chunk_text = recognizer.recognize_google(audio_data)
                    if chunk_text and chunk_text.strip():
                        st = max(0.0, chunk_start)
                        et = min(curr_offset, dur)
                        segments.append({
                            "start": round(st, 2),
                            "end": round(et, 2),
                            "timestamp": format_seconds(st),
                            "text": chunk_text.strip(),
                        })
                        text_parts.append(chunk_text.strip())
                except Exception:
                    pass

            full_text = " ".join(text_parts).strip()
            if full_text:
                return {
                    "text": full_text,
                    "segments": segments,
                    "provider": "SpeechRecognition (Acoustic Chunks)",
                    "language": "en",
                    "quality_note": "Acoustic chunked fallback recognition.",
                }
    except Exception as exc:
        logger.warning("Local speech recognition fallback encountered an issue", error=str(exc))

    return {
        "text": "",
        "segments": [],
        "provider": "Local Audio Processor",
        "language": "en",
        "quality_note": "No intelligible speech detected in vocal stream.",
    }


async def transcribe_audio(
    audio_path: str,
    custom_api_key: str | None = None,
    preferred_provider: str | None = None,
) -> dict[str, Any]:
    """
    Transcribe audio using the primary configured provider or local neural Whisper fallback.
    Returns:
    {
        "text": str,
        "segments": [{"start": float, "end": float, "timestamp": str, "text": str}],
        "provider": str,
        "language": str,
        "quality_note": str | None
    }
    """
    openai_key = select_api_key("openai", preferred_provider, custom_api_key, settings.openai_api_key)
    assemblyai_key = select_api_key("assemblyai", preferred_provider, custom_api_key, settings.assemblyai_api_key)

    # 1. OpenAI API
    if openai_key:
        try:
            logger.info("Transcribing audio using OpenAI", model=OPENAI_MODEL)
            result = await asyncio.to_thread(_transcribe_with_openai, audio_path, openai_key)
            if result:
                return result
        except Exception as exc:
            logger.warning("OpenAI transcription failed, falling back", error=str(exc))

    # 2. AssemblyAI API
    if assemblyai_key:
        try:
            logger.info("Transcribing audio using AssemblyAI")
            headers = {"authorization": assemblyai_key}
            async with httpx.AsyncClient(timeout=60.0) as http_client:
                with open(audio_path, "rb") as f:
                    upload_resp = await http_client.post(
                        "https://api.assemblyai.com/v2/upload",
                        headers={**headers, "Content-Length": str(os.fstat(f.fileno()).st_size)},
                        content=stream_file_chunks(f),
                    )
                if upload_resp.status_code == 200:
                    audio_url = upload_resp.json().get("upload_url")
                    trans_req = await http_client.post(
                        "https://api.assemblyai.com/v2/transcript",
                        headers=headers,
                        json={"audio_url": audio_url, "speaker_labels": True},
                    )
                    trans_id = trans_req.json().get("id")
                    # Two hours of audio can take more than a minute, so wait for up to ten.
                    for _ in range(300):
                        await asyncio.sleep(2)
                        status_resp = await http_client.get(
                            f"https://api.assemblyai.com/v2/transcript/{trans_id}",
                            headers=headers,
                        )
                        data = status_resp.json()
                        if data.get("status") == "completed":
                            segments = assembly_words_to_segments(data.get("words", []), format_seconds)
                            return {
                                "text": data.get("text", "").strip(),
                                "segments": segments,
                                "provider": "AssemblyAI",
                                "language": data.get("language_code", "en"),
                                "quality_note": None,
                            }
                        elif data.get("status") == "error":
                            break
        except Exception as exc:
            logger.warning("AssemblyAI transcription failed, falling back", error=str(exc))

    # 3. Local transcription, one job at a time
    async with _local_transcription_lock:
        return await asyncio.to_thread(_transcribe_locally, audio_path)

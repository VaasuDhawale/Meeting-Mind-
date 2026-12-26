from app.services.assembly_segments import assembly_words_to_segments

def test_keeps_final_short_group():
    words = [{"text": str(i), "start": i * 1000, "end": i * 1000 + 500} for i in range(17)]
    segments = assembly_words_to_segments(words, str)
    assert [s["text"] for s in segments] == [" ".join(map(str, range(15))), "15 16"]
    assert segments[-1]["start"] == 15
    assert segments[-1]["end"] == 16.5

def test_speaker_boundaries_are_preserved():
    words = [{"text": "a", "speaker": "A"}, {"text": "b", "speaker": "B"}]
    segments = assembly_words_to_segments(words, str)
    assert [s["speaker"] for s in segments] == ["A", "B"]
    assert [s["text"] for s in segments] == ["a", "b"]

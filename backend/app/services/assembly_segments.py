def assembly_words_to_segments(words, format_time, max_words=15):
    """Group timestamped words without losing the final group or speaker changes."""
    segments = []
    group = []
    speaker = None
    def flush():
        if not group:
            return
        start = float(group[0].get("start", 0)) / 1000
        end = float(group[-1].get("end", 0)) / 1000
        segment = {
            "start": round(start, 2),
            "end": round(end, 2),
            "timestamp": format_time(start),
            "text": " ".join(str(w.get("text", "")).strip() for w in group),
        }
        if speaker is not None:
            segment["speaker"] = speaker
        segments.append(segment)
        group.clear()
    for word in words:
        if not str(word.get("text", "")).strip():
            continue
        current_speaker = word.get("speaker")
        if group and (current_speaker != speaker or len(group) >= max_words):
            flush()
        if not group:
            speaker = current_speaker
        group.append(word)
    flush()
    return segments

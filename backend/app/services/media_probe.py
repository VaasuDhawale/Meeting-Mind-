import math
import subprocess

def probe_duration_seconds(path):
    """Read duration without decoding the entire media file."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", "-i", str(path)],
            capture_output=True, text=True, check=True, timeout=30,
        )
        duration = float(result.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Unable to determine media duration with ffprobe") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid media duration")
    return duration

"""Bounded, atomic persistence of parsed multipart uploads."""
import errno
import os
import shutil
import tempfile
from pathlib import Path
from fastapi import HTTPException, UploadFile

async def save_upload_file(upload_file: UploadFile, destination_path: str, max_size_mb: int) -> int:
    """Copy in bounded chunks; retain no partial destination on failure."""
    destination = Path(destination_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    maximum = max_size_mb * 1024 * 1024
    expected = getattr(upload_file, "size", None)
    if expected is not None and expected > maximum:
        raise HTTPException(status_code=413, detail=f"File exceeds maximum allowed size of {max_size_mb} MB.")
    if expected is not None and expected > shutil.disk_usage(destination.parent).free:
        raise HTTPException(status_code=507, detail="Insufficient disk space for upload.")
    partial = None
    total = 0
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix=".upload-", suffix=".part", delete=False) as output:
            partial = Path(output.name)
            while chunk := await upload_file.read(1024  * 1024):
                total += len(chunk)
                if total > maximum:
                    raise HTTPException(status_code=413, detail=f"File exceeds maximum allowed size of {max_size_mb} MB.")
                output.write(chunk)
        if expected is not None and total != expected:
            raise HTTPException(status_code=400, detail="Upload size does not match received bytes.")
        os.replace(partial, destination)
        partial = None
        return total
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise HTTPException(status_code=507, detail="Insufficient disk space for upload.") from exc
        raise
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)

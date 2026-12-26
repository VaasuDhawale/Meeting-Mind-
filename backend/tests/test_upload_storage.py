import asyncio
import io
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from app.services import upload_storage


def test_success(tmp_path):
    target = tmp_path / 'source'
    target.write_bytes(b'old')
    upload = UploadFile(file=io.BytesIO(b'abc'), size=3)
    assert asyncio.run(upload_storage.save_upload_file(upload, str(target), 1)) == 3
    assert target.read_bytes() == b'abc'
    assert not list(tmp_path.glob('.upload-*'))


def test_limit_during_copy_preserves_target(tmp_path):
    target = tmp_path / 'source'
    target.write_bytes(b'old')
    upload = UploadFile(file=io.BytesIO(bytes(1048577)), size=None)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_storage.save_upload_file(upload, str(target), 1))
    assert exc.value.status_code == 413
    assert target.read_bytes() == b'old'
    assert not list(tmp_path.glob('.upload-*'))


def test_mismatched_size_cleans_partial(tmp_path):
    target = tmp_path / 'source'
    upload = UploadFile(file=io.BytesIO(b'abc'), size=4)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_storage.save_upload_file(upload, str(target), 1))
    assert exc.value.status_code == 400
    assert not target.exists()
    assert not list(tmp_path.glob('.upload-*'))


def test_disk_preflight(tmp_path, monkeypatch):
    monkeypatch.setattr(upload_storage.shutil, 'disk_usage', lambda _: SimpleNamespace(free=2))
    upload = UploadFile(file=io.BytesIO(b'abc'), size=3)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_storage.save_upload_file(upload, str(tmp_path / 'source'), 1))
    assert exc.value.status_code == 507
    assert not list(tmp_path.iterdir())


def test_cancel_cleans_partial(tmp_path):
    class Interrupted:
        size = None
        calls = 0
        async def read(self, size):
            self.calls += 1
            if self.calls == 1:
                return b'abc'
            raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(upload_storage.save_upload_file(Interrupted(), str(tmp_path / 'source'), 1))
    assert not list(tmp_path.iterdir())

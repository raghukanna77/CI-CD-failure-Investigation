"""Local and S3-compatible log storage tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import LogStorageError
from app.storage.logs import (
    LocalLogStorage,
    S3LogStorage,
    build_log_storage,
    validate_storage_key,
)


def test_local_storage_round_trip_and_permissions(tmp_path: Path) -> None:
    storage = LocalLogStorage(tmp_path / "logs")
    key = "repo/job/artifact.log"

    storage.save(key, b"hello\n")
    assert storage.read(key) == b"hello\n"

    stored = tmp_path / "logs" / key
    assert stored.is_file()
    assert os.stat(stored).st_mode & 0o777 == 0o600

    storage.delete(key)
    assert not stored.exists()
    storage.delete(key)  # idempotent


def test_local_storage_rejects_traversal_and_absolute_keys(tmp_path: Path) -> None:
    storage = LocalLogStorage(tmp_path / "logs")

    for key in ("../escape.log", "logs/../../escape.log", "/etc/passwd", "logs//x.log"):
        with pytest.raises(ValueError):
            storage.save(key, b"x")

    assert not (tmp_path / "escape.log").exists()


def test_local_storage_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "logs"
    outside = tmp_path / "outside"
    outside.mkdir()
    root.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)

    storage = LocalLogStorage(root)
    with pytest.raises(ValueError):
        storage.save("link/escape.log", b"x")
    assert not (outside / "escape.log").exists()


def test_local_storage_missing_file_maps_to_storage_error(tmp_path: Path) -> None:
    storage = LocalLogStorage(tmp_path / "logs")
    with pytest.raises(LogStorageError):
        storage.read("logs/missing.log")


def test_storage_key_validation() -> None:
    assert validate_storage_key("repo/a/b.log") == "repo/a/b.log"
    for key in ("", "/abs.log", "logs/../x", "logs//x", "logs/", "bad key"):
        with pytest.raises(ValueError):
            validate_storage_key(key)


class _FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False

    def read(self) -> bytes:
        return self._data

    def close(self) -> None:
        self.closed = True


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_calls: list[dict] = []
        self.deleted: list[str] = []
        self.last_body: _FakeBody | None = None

    def put_object(self, **kwargs) -> None:
        self.put_calls.append(kwargs)
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        self.last_body = _FakeBody(self.objects[Key])
        return {"Body": self.last_body}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.deleted.append(Key)
        self.objects.pop(Key, None)


def test_s3_storage_uses_prefix_and_encryption() -> None:
    client = _FakeS3Client()
    storage = S3LogStorage(client, bucket="bucket", prefix="logs")

    storage.save("repo/job/a.log", b"content")
    assert client.put_calls[0]["Key"] == "logs/repo/job/a.log"
    assert client.put_calls[0]["ServerSideEncryption"] == "AES256"
    assert client.put_calls[0]["ContentType"].startswith("text/plain")
    assert storage.read("repo/job/a.log") == b"content"
    assert client.last_body is not None and client.last_body.closed is True

    storage.delete("repo/job/a.log")
    assert client.deleted == ["logs/repo/job/a.log"]


def test_s3_storage_can_disable_encryption() -> None:
    client = _FakeS3Client()
    storage = S3LogStorage(client, bucket="bucket", prefix="", server_side_encryption=False)

    storage.save("a.log", b"content")
    assert "ServerSideEncryption" not in client.put_calls[0]


def test_s3_storage_maps_failures_to_storage_error() -> None:
    class BrokenClient:
        def get_object(self, **kwargs):
            raise RuntimeError("boom")

    storage = S3LogStorage(BrokenClient(), bucket="bucket", prefix="logs")
    with pytest.raises(LogStorageError):
        storage.read("a.log")


def test_build_log_storage_defaults_to_local(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:p@localhost:5432/db",
        log_storage_local_root=tmp_path / "logs",
    )

    storage = build_log_storage(settings)

    assert isinstance(storage, LocalLogStorage)
    assert storage.root == (tmp_path / "logs").resolve()


def test_build_s3_storage_requires_bucket() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            log_storage_backend="s3",
        )

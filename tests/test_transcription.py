from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from astrakeys_core import transcription


def test_transcription_rejects_missing_source_before_backend_selection(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        transcription,
        "pick_backend",
        lambda _choice: pytest.fail("backend selection should not run"),
    )

    with pytest.raises(FileNotFoundError, match="Медиафайл не найден"):
        transcription.transcribe_audio(tmp_path / "missing.wav")


def test_auto_device_uses_cpu_when_torch_has_no_cuda(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    assert transcription.pick_device("auto") == "cpu"


def test_explicit_cuda_requires_available_device(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    with pytest.raises(RuntimeError, match="CUDA"):
        transcription.pick_device("cuda")


def test_explicit_cuda_is_kept_when_available(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: True)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    assert transcription.pick_device("cuda") == "cuda"


def test_checkpoint_download_uses_unique_atomic_temp_file(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 8)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "ef797c8118f02dfb649607dd5d3f8c7623048c9c063d532cc95c5ed7a898a64f",
    )

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            assert chunk_size == 1024 * 1024
            yield b"1234"
            yield b"5678"

    monkeypatch.setattr(transcription.requests, "get", lambda *args, **kwargs: Response())
    messages = []
    transcription._download_bytedance_checkpoint(messages.append)

    assert checkpoint.read_bytes() == b"12345678"
    assert not list(tmp_path.glob("*.part"))
    assert messages


def test_checkpoint_download_rejects_content_length_mismatch(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 4)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b"1234"

    monkeypatch.setattr(transcription.requests, "get", lambda *args, **kwargs: Response())

    with pytest.raises(RuntimeError, match="Content-Length"):
        transcription._download_bytedance_checkpoint(lambda _message: None)

    assert not checkpoint.exists()
    assert not list(tmp_path.glob("*.part"))



def test_existing_checkpoint_is_reverified_by_checksum(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"12345678")
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "0" * 64,
    )
    transcription._VERIFIED_BD_CHECKPOINT = None

    assert not transcription._has_valid_bytedance_checkpoint(checkpoint)


def test_checkpoint_redownloads_invalid_existing_model(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"bad-cache")
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 8)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "ef797c8118f02dfb649607dd5d3f8c7623048c9c063d532cc95c5ed7a898a64f",
    )
    transcription._VERIFIED_BD_CHECKPOINT = None

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b"12345678"

    monkeypatch.setattr(
        transcription.requests,
        "get",
        lambda *args, **kwargs: Response(),
    )
    transcription._download_bytedance_checkpoint(lambda _message: None)

    assert checkpoint.read_bytes() == b"12345678"
    assert transcription._has_valid_bytedance_checkpoint(checkpoint)
    assert not list(tmp_path.glob("*.part"))

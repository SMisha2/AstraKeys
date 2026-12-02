"""Optional audio/video-to-MIDI transcription adapters from AstraConv.

The MIDI conversion engine itself has no neural-network dependency. Audio
transcription is enabled only when a supported backend is installed.
"""

from __future__ import annotations

import contextlib
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import requests

from .converter import read_midi

BD_CKPT = (
    Path.home()
    / "piano_transcription_inference_data"
    / "note_F1=0.9677_pedal_F1=0.9186.pth"
)
BD_URL = (
    "https://zenodo.org/record/4034264/files/"
    "CRNN_note_F1%3D0.9677_pedal_F1%3D0.9186.pth?download=1"
)
BD_MIN_BYTES = 160 * 1024 * 1024

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"
}
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"
}


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def available_transcription_backends() -> tuple[str, ...]:
    """Return optional neural backends available in the current runtime."""
    found = []
    if _module_available("transkun") or shutil.which("transkun"):
        found.append("transkun")
    if _module_available("piano_transcription_inference"):
        found.append("bytedance")
    return tuple(found)


def pick_backend(choice: str) -> str:
    available = available_transcription_backends()
    if choice == "auto":
        if "transkun" in available:
            return "transkun"
        if "bytedance" in available:
            return "bytedance"
        raise RuntimeError(
            "Распознавание аудио не установлено. Для работы нужен один из "
            "дополнительных backend: Transkun или ByteDance "
            "(piano_transcription_inference). MIDI-файлы конвертируются без них."
        )
    if choice not in {"transkun", "bytedance"}:
        raise ValueError(f"Неизвестный backend распознавания: {choice}")
    if choice not in available:
        package = (
            "Transkun"
            if choice == "transkun"
            else "piano_transcription_inference"
        )
        raise RuntimeError(
            f"{package} не установлен в текущей сборке. "
            "Используйте MIDI-файл или установите backend в исходной Python-версии."
        )
    return choice


def pick_device(choice: str) -> str:
    if choice not in {"auto", "cpu", "cuda"}:
        raise ValueError(f"Неизвестное устройство: {choice}")
    if choice == "cpu":
        return "cpu"
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
    except (ImportError, OSError, RuntimeError):
        cuda_available = False

    if choice == "cuda" and not cuda_available:
        raise RuntimeError(
            "CUDA выбрана вручную, но PyTorch не обнаружил доступную CUDA-видеокарту. "
            "Выберите CPU или установите совместимую сборку PyTorch."
        )
    return "cuda" if cuda_available else "cpu"


def find_ffmpeg() -> str:
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    if _module_available("imageio_ffmpeg"):
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    raise RuntimeError(
        "FFmpeg не найден. Установите FFmpeg или пакет imageio-ffmpeg."
    )


def extract_audio(source: str | Path, destination: str | Path) -> None:
    command = [
        find_ffmpeg(),
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "2",
        "-ar",
        "44100",
        "-c:a",
        "pcm_s16le",
        str(destination),
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=3600,
        check=False,
    )
    if completed.returncode != 0 or not Path(destination).is_file():
        details = (completed.stderr or "").strip()
        raise RuntimeError(
            "FFmpeg не смог извлечь аудио."
            + (f"\n{details}" if details else "")
        )


def _download_bytedance_checkpoint(log: Callable[[str], None]) -> None:
    BD_CKPT.parent.mkdir(parents=True, exist_ok=True)
    if BD_CKPT.is_file():
        existing_size = BD_CKPT.stat().st_size
        if BD_MIN_BYTES <= existing_size <= 512 * 1024 * 1024:
            return

    # Unique partial files keep concurrent AstraKeys instances from colliding.
    with tempfile.NamedTemporaryFile(
        prefix="astrakeys-bytedance-",
        suffix=".part",
        dir=BD_CKPT.parent,
        delete=False,
    ) as temporary_file:
        temporary = Path(temporary_file.name)

    log("Скачиваю модель ByteDance (~165 МБ), это требуется только один раз…")
    total = 0
    try:
        with requests.get(
            BD_URL,
            stream=True,
            timeout=(20, 120),
            headers={"User-Agent": "AstraKeys/1.x"},
        ) as response:
            response.raise_for_status()
            raw_length = response.headers.get("content-length")
            try:
                expected_size = int(raw_length) if raw_length else None
            except (TypeError, ValueError):
                expected_size = None
            if expected_size is not None and expected_size > 512 * 1024 * 1024:
                raise RuntimeError("Размер модели превышает безопасный лимит.")

            with temporary.open("wb") as target:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > 512 * 1024 * 1024:
                        raise RuntimeError("Размер модели превышает безопасный лимит.")
                    target.write(chunk)

        if expected_size is not None and total != expected_size:
            raise RuntimeError(
                f"Размер скачанной модели не совпадает с Content-Length "
                f"({total} вместо {expected_size} байт)."
            )
        if total < BD_MIN_BYTES:
            raise RuntimeError(
                f"Скачанная модель слишком мала ({total} байт); файл повреждён."
            )
        temporary.replace(BD_CKPT)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def transcribe_audio(
    source: str | Path,
    backend_choice: str = "auto",
    device_choice: str = "auto",
    log: Callable[[str], None] | None = None,
) -> list[tuple[float, float, int, int]]:
    """Transcribe an audio/video file into MIDI notes using an optional backend."""
    report = log or (lambda _message: None)
    source_path = Path(source).expanduser()
    if not source_path.is_file():
        raise FileNotFoundError(f"Медиафайл не найден: {source_path}")
    backend = pick_backend(backend_choice)
    device = pick_device(device_choice)

    with tempfile.TemporaryDirectory(prefix="astrakeys-transcribe-") as directory:
        work_dir = Path(directory)
        wav_path = work_dir / "audio.wav"
        midi_path = work_dir / "transcribed.mid"

        report("Извлекаю аудио через FFmpeg…")
        extract_audio(source_path, wav_path)

        if backend == "transkun":
            executable = shutil.which("transkun")
            if not executable:
                raise RuntimeError(
                    "Команда transkun не найдена в PATH. "
                    "Переустановите Transkun или выберите ByteDance."
                )
            report(f"Распознаю ноты через Transkun ({device})…")
            completed = subprocess.run(
                [executable, str(wav_path), str(midi_path), "--device", device],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=3600,
            )
            if completed.returncode != 0 or not midi_path.is_file():
                details = (completed.stderr or completed.stdout or "").strip()
                if len(details) > 3000:
                    details = details[-3000:]
                raise RuntimeError(
                    f"Transkun завершился с кодом {completed.returncode}."
                    + (f"\n{details}" if details else "")
                )
        else:
            _download_bytedance_checkpoint(report)
            try:
                from piano_transcription_inference import (
                    PianoTranscription,
                    load_audio,
                    sample_rate,
                )
            except ImportError as exc:
                raise RuntimeError(
                    "Не удалось загрузить piano_transcription_inference."
                ) from exc

            report(f"Распознаю ноты через ByteDance ({device})…")
            with contextlib.redirect_stdout(sys.stderr):
                audio, _sample_rate = load_audio(
                    str(wav_path), sr=sample_rate, mono=True
                )
                PianoTranscription(
                    device=device,
                    checkpoint_path=str(BD_CKPT),
                ).transcribe(audio, str(midi_path))

        if not midi_path.is_file():
            raise RuntimeError("Нейросеть не создала MIDI-файл.")
        report("Преобразую результат распознавания в ноты…")
        return read_midi(midi_path, include_drums=True)

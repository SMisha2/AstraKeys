"""Optional real-time audio output adapter for AstraKeys desktop builds."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from astrakeys_core.audio import synthesize_audio_block

logger = logging.getLogger("AstraKeys.audio")

try:
    import numpy as _numpy
    import sounddevice as _sounddevice
except Exception:  # noqa: BLE001 - audio is an optional runtime capability
    _numpy = None
    _sounddevice = None

AUDIO_AVAILABLE = _numpy is not None and _sounddevice is not None
_DEFAULT = object()


class AudioNotePlayer:
    """Small polyphonic ADSR audio-output service backed by sounddevice."""

    SAMPLE_RATE = 44100
    BLOCK_SIZE = 256
    MAX_VOICES = 32

    def __init__(
        self,
        volume: float = 0.7,
        *,
        sounddevice_module: Any = _DEFAULT,
        numpy_module: Any = _DEFAULT,
        synthesize_block: Callable[..., Any] = synthesize_audio_block,
    ):
        self._sounddevice = (
            _sounddevice if sounddevice_module is _DEFAULT else sounddevice_module
        )
        self._numpy = _numpy if numpy_module is _DEFAULT else numpy_module
        self._synthesize_block = synthesize_block
        self.ok = self._sounddevice is not None and self._numpy is not None
        self.sample_rate = self.SAMPLE_RATE
        self.volume = max(0.0, min(1.0, float(volume)))
        self._voices_lock = threading.Lock()
        self._voices: dict[int, dict[str, Any]] = {}
        self._frame = 0
        self._stream = None
        self._stream_lock = threading.Lock()

    def _ensure_stream(self) -> bool:
        if not self.ok:
            return False
        if self._stream is not None:
            return True
        with self._stream_lock:
            if self._stream is not None:
                return True
            try:
                self._stream = self._sounddevice.OutputStream(
                    samplerate=self.sample_rate,
                    channels=2,
                    dtype="float32",
                    blocksize=self.BLOCK_SIZE,
                    callback=self._callback,
                )
                self._stream.start()
                return True
            except Exception:
                logger.exception("Audio stream initialization failed")
                self.ok = False
                return False

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))

    def note_on(self, note: int | None, velocity: int = 100) -> None:
        if not self.ok or note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        if not self._ensure_stream():
            return

        frequency = 440.0 * (2.0 ** ((note_number - 69) / 12.0))
        normalized_velocity = max(0.0, min(127.0, float(velocity))) / 127.0
        with self._voices_lock:
            if len(self._voices) >= self.MAX_VOICES and note_number not in self._voices:
                oldest = min(
                    self._voices.items(),
                    key=lambda item: item[1]["start_frame"],
                )[0]
                self._voices.pop(oldest, None)
            self._voices[note_number] = {
                "freq": frequency,
                "start_frame": self._frame,
                "release_frame": None,
                "velocity": normalized_velocity,
            }

    def note_off(self, note: int | None) -> None:
        if not self.ok or note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        with self._voices_lock:
            voice = self._voices.get(note_number)
            if voice and voice["release_frame"] is None:
                voice["release_frame"] = self._frame

    def all_notes_off(self) -> None:
        if not self.ok:
            return
        with self._voices_lock:
            for voice in self._voices.values():
                if voice["release_frame"] is None:
                    voice["release_frame"] = self._frame

    def close(self) -> None:
        with self._stream_lock:
            stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            logger.debug("Audio stream stop failed", exc_info=True)
        try:
            stream.close()
        except Exception:
            logger.debug("Audio stream close failed", exc_info=True)

    def _callback(self, outdata, frames, time_info, status) -> None:
        del time_info, status
        try:
            if not self.ok or self._numpy is None:
                outdata.fill(0.0)
                return
            with self._voices_lock:
                current_frame = self._frame
                voices_snapshot = dict(self._voices)

            stereo, remove_notes = self._synthesize_block(
                voices_snapshot,
                current_frame,
                frames,
                self.sample_rate,
                self.volume,
                self._numpy,
            )
            with self._voices_lock:
                for note in remove_notes:
                    self._voices.pop(note, None)
                self._frame += frames

            if stereo is None:
                outdata.fill(0.0)
            else:
                outdata[:, :] = stereo
        except Exception:
            logger.exception("Audio callback failed")
            try:
                outdata.fill(0.0)
            except Exception:  # noqa: BLE001 - output buffer may already be invalid
                logger.debug("Could not clear audio output buffer", exc_info=True)

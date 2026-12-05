"""MIDI output device service for AstraKeys desktop editions."""

from __future__ import annotations

import logging
import logging
import threading
from typing import Any


_DEFAULT = object()
logger = logging.getLogger("AstraKeys.midi")
logger = logging.getLogger("AstraKeys.midi")


class MidiOutputService:
    """Owns the MIDI output port and balances overlapping note-on/off events."""

    def __init__(self, *, mido_module: Any = _DEFAULT):
        if mido_module is _DEFAULT:
            try:
                import mido as mido_module
            except Exception:  # noqa: BLE001 - MIDI output is optional
                mido_module = None

        self._mido = mido_module
        self._port = None
        self._port_name = ""
        self._note_counts: dict[int, int] = {}
        self._lock = threading.RLock()

    @property
    def available(self) -> bool:
        return self._mido is not None

    @property
    def port(self):
        return self._port

    @property
    def port_name(self) -> str:
        return self._port_name

    @port_name.setter
    def port_name(self, value: str) -> None:
        self._port_name = str(value or "").strip()

    def list_ports(self) -> list[str]:
        if not self.available:
            return []
        try:
            return list(self._mido.get_output_names())
        except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
            logger.debug("Could not enumerate MIDI output devices: %s", exc)
            return []

    def open_port(self, port_name: str) -> tuple[bool, str | None]:
        if not self.available:
            return False, "mido not installed"
        normalized_name = str(port_name or "").strip()
        if not normalized_name:
            return False, "MIDI output port name is empty"

        try:
            with self._lock:
                self._close_locked()
                self._port = self._mido.open_output(normalized_name)
                self._port_name = normalized_name
            return True, None
        except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
            logger.warning("Could not open MIDI output %r: %s", normalized_name, exc)
            with self._lock:
                self._port = None
                self._port_name = ""
                self._note_counts.clear()
            return False, str(exc)

    def _send_note_off_locked(self, note: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("note_off", note=int(note), velocity=0)
            )
        except Exception as exc:  # noqa: BLE001 - device can disappear during release
            logger.debug("Could not release MIDI note %s: %s", note, exc)

    def _close_locked(self) -> None:
        if self._port is not None:
            for note in tuple(self._note_counts):
                self._send_note_off_locked(note)
            try:
                self._port.close()
            except Exception as exc:  # noqa: BLE001 - device can disappear during close
                logger.debug("Could not close MIDI output port: %s", exc)
        self._port = None
        self._port_name = ""
        self._note_counts.clear()

    def close_port(self) -> None:
        with self._lock:
            self._close_locked()

    def note_on(self, note: int | None, velocity: int = 100) -> None:
        if note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        with self._lock:
            if self._port is None:
                return
            count = self._note_counts.get(note_number, 0)
            if count == 0:
                self._port.send(
                    self._mido.Message(
                        "note_on",
                        note=note_number,
                        velocity=max(0, min(127, int(velocity))),
                    )
                )
            self._note_counts[note_number] = count + 1

    def note_off(self, note: int | None) -> None:
        if note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        with self._lock:
            if self._port is None:
                return
            count = self._note_counts.get(note_number, 0)
            if count <= 1:
                self._send_note_off_locked(note_number)
                self._note_counts.pop(note_number, None)
            else:
                self._note_counts[note_number] = count - 1

    def all_notes_off(self) -> None:
        with self._lock:
            if self._port is None:
                self._note_counts.clear()
                return
            for note in tuple(self._note_counts):
                self._send_note_off_locked(note)
            self._note_counts.clear()

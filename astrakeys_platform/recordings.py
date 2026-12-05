"""Persistent recording index store for AstraKeys desktop editions."""

from __future__ import annotations

import logging
import math
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from astrakeys_core.recordings import _safe_archive_filename, atomic_write_json

logger = logging.getLogger("AstraKeys.recordings")


class RecordingIndexStore:
    """Load, normalize and atomically persist the recording library index.

    The store keeps the existing list-of-dicts representation because the GUI
    and recording editor intentionally share and mutate entries. Validation
    and on-disk recovery remain encapsulated here.
    """

    MAX_ENTRIES = 10_000

    def __init__(self, index_path: str | Path):
        self.path = Path(index_path)
        self.entries: list[dict[str, Any]] = []

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            self.entries = []
            return self.entries

        try:
            with self.path.open("r", encoding="utf-8") as source:
                loaded = __import__("json").load(source)
            if not isinstance(loaded, list):
                raise ValueError("Recording index must be a list.")

            normalized: list[dict[str, Any]] = []
            seen_files: set[str] = set()
            for item in loaded[: self.MAX_ENTRIES]:
                if not isinstance(item, dict):
                    continue
                try:
                    json_file = _safe_archive_filename(
                        str(item.get("json_file") or ""), ".json"
                    )
                except ValueError:
                    logger.warning(
                        "Ignoring recording index entry with unsafe JSON filename."
                    )
                    continue

                if json_file.casefold() in seen_files:
                    continue
                seen_files.add(json_file.casefold())

                midi_file = item.get("midi_file")
                if midi_file:
                    try:
                        midi_file = _safe_archive_filename(str(midi_file), ".mid")
                    except ValueError:
                        midi_file = None

                duration = item.get("duration", 0.0)
                try:
                    duration = float(duration)
                except (TypeError, ValueError, OverflowError):
                    duration = 0.0
                if not math.isfinite(duration) or duration < 0:
                    duration = 0.0

                normalized.append(
                    {
                        **item,
                        "name": (
                            str(item.get("name") or "Untitled").strip()[:120]
                            or "Untitled"
                        ),
                        "json_file": json_file,
                        "midi_file": midi_file,
                        "date": str(item.get("date") or "")[:64],
                        "favorite": bool(item.get("favorite", False)),
                        "duration": duration,
                    }
                )

            self.entries = normalized
        except Exception as exc:  # noqa: BLE001 - malformed user data must be recoverable
            logger.error("Load recordings index error: %s", exc)
            self.entries = []
            if self.path.is_file():
                backup = (
                    str(self.path)
                    + ".corrupt-"
                    + datetime.now().strftime("%Y%m%d_%H%M%S")
                    + ".bak"
                )
                try:
                    shutil.copy2(self.path, backup)
                    logger.warning(
                        "Backed up the unreadable recording index to %s",
                        backup,
                    )
                except OSError:
                    logger.exception(
                        "Could not back up the unreadable recordings index."
                    )

        return self.entries

    def save(self) -> bool:
        try:
            atomic_write_json(self.path, self.entries)
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Save recordings index error: %s", exc)
            return False

    def unique_name(self, desired_name: object) -> str:
        existing = {
            str(entry.get("name", "")).casefold()
            for entry in self.entries
            if isinstance(entry, dict)
        }
        candidate = str(desired_name or "Untitled").strip() or "Untitled"
        if candidate.casefold() not in existing:
            return candidate

        suffix = 2
        while f"{candidate} ({suffix})".casefold() in existing:
            suffix += 1
        return f"{candidate} ({suffix})"

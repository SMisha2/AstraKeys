"""Transactional recording file storage for AstraKeys."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from astrakeys_core.recording_editor import normalize_recording_events
from astrakeys_core.recordings import _safe_archive_filename, atomic_write_json

logger = logging.getLogger("AstraKeys.recording_files")


class RecordingFileStore:
    """Persist JSON recordings and optional MIDI sidecars as one transaction."""

    def __init__(self, recordings_dir: str | Path, index_store: Any):
        self.directory = Path(recordings_dir)
        self.index_store = index_store

    def save(
        self,
        name: object,
        events: object,
        *,
        metadata: Mapping[str, Any] | None = None,
        midi_exporter: Callable[[list[dict[str, Any]], str], bool] | None = None,
    ) -> str | None:
        try:
            normalized = normalize_recording_events(events)
        except (TypeError, ValueError) as exc:
            logger.error("Invalid recording events: %s", exc)
            return None
        if not normalized:
            return None

        final_name = self.index_store.unique_name(name)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now()
            stamp = timestamp.strftime("%Y%m%d_%H%M%S_%f")
            safe = re.sub(r"[^\w\-]", "_", final_name).strip("_")[:100] or "Recording"
            json_path = self.directory / f"{safe}_{stamp}.json"
            midi_path = self.directory / f"{safe}_{stamp}.mid"
            data = {
                "song_name": final_name,
                "start_time": timestamp.isoformat(),
                **dict(metadata or {}),
                "events": normalized,
            }
            atomic_write_json(json_path, data)
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Save recording error: %s", exc)
            return None

        midi_name = None
        midi_temp = str(midi_path) + ".tmp"
        if midi_exporter is not None and midi_exporter(normalized, midi_temp):
            try:
                os.replace(midi_temp, midi_path)
                midi_name = midi_path.name
            except OSError as exc:
                logger.warning("Could not finalize MIDI sidecar: %s", exc)
        self._remove_temp_file(midi_temp)

        entry = {
            "name": final_name,
            "json_file": json_path.name,
            "midi_file": midi_name,
            "date": timestamp.isoformat(),
            "favorite": False,
            "duration": round(max(event["time"] for event in normalized), 2),
        }
        self.index_store.entries.append(entry)
        if not self.index_store.save():
            self.index_store.entries.pop()
            for path in (json_path, midi_path):
                self._remove_temp_file(path)
            return None
        return final_name

    def update(
        self,
        json_filename: object,
        events: object,
        *,
        midi_exporter: Callable[[list[dict[str, Any]], str], bool] | None = None,
    ) -> bool:
        """Replace an existing recording; roll back JSON, MIDI and index on failure."""
        json_path: Path | None = None
        json_temp: Path | None = None
        midi_path: Path | None = None
        midi_temp: Path | None = None
        old_data: dict[str, Any] | None = None
        old_midi_bytes: bytes | None = None
        entry: dict[str, Any] | None = None
        old_entry: dict[str, Any] | None = None
        midi_touched = False
        json_touched = False

        try:
            safe_json = _safe_archive_filename(str(json_filename), ".json")
            normalized = normalize_recording_events(events)
            if not normalized:
                return False

            json_path = self.directory / safe_json
            if not json_path.is_file():
                return False

            entry = next(
                (
                    item for item in self.index_store.entries
                    if item.get("json_file") == safe_json
                ),
                None,
            )
            if entry is None:
                return False

            with json_path.open("r", encoding="utf-8") as source:
                old_data = json.load(source)
            if not isinstance(old_data, dict):
                return False

            midi_filename = entry.get("midi_file")
            if midi_filename:
                midi_filename = _safe_archive_filename(str(midi_filename), ".mid")
            elif midi_exporter is not None:
                midi_filename = f"{json_path.stem}.mid"

            midi_path = self.directory / midi_filename if midi_filename else None
            # If no MIDI encoder is available, detach stale MIDI only after
            # the JSON and index have committed successfully.
            can_update_midi = bool(midi_exporter is not None and midi_path is not None)
            midi_temp = Path(str(midi_path) + ".editing.tmp") if can_update_midi and midi_path else None
            json_temp = Path(str(json_path) + ".editing.tmp")

            if midi_path is not None and midi_path.is_file():
                old_midi_bytes = midi_path.read_bytes()

            if midi_temp is not None and midi_path is not None:
                if not midi_exporter(normalized, str(midi_temp)):
                    return False

            updated_data = dict(old_data)
            updated_data["events"] = normalized
            updated_data["edited_at"] = datetime.now().isoformat()
            updated_data["song_name"] = str(
                entry.get("name") or old_data.get("song_name") or "Recording"
            )
            old_entry = dict(entry)

            atomic_write_json(json_temp, updated_data)
            if midi_temp is not None and midi_path is not None:
                os.replace(midi_temp, midi_path)
                midi_touched = True
            os.replace(json_temp, json_path)
            json_touched = True

            if midi_path is not None:
                entry["midi_file"] = midi_path.name if can_update_midi else None
            entry["duration"] = round(
                max(event["time"] for event in normalized), 2
            )
            entry["date"] = datetime.now().isoformat()
            if self.index_store.save():
                if midi_path is not None and not can_update_midi:
                    self._remove_temp_file(midi_path)
                return True

            raise OSError("Could not save the recordings index.")

        except Exception as exc:  # noqa: BLE001 - file transaction must attempt rollback
            logger.exception(
                "Could not update recording %s: %s", json_filename, exc
            )
            if entry is not None and old_entry is not None:
                for field in list(entry):
                    if field not in old_entry:
                        entry.pop(field, None)
                entry.update(old_entry)

            if json_touched and json_path is not None and old_data is not None:
                try:
                    atomic_write_json(json_path, old_data)
                except Exception:  # noqa: BLE001 - report rollback failure and continue
                    logger.exception("Could not roll back recording JSON.")

            if midi_touched and midi_path is not None:
                try:
                    if old_midi_bytes is None:
                        midi_path.unlink(missing_ok=True)
                    else:
                        restore_temp = Path(str(midi_path) + ".rollback.tmp")
                        with restore_temp.open("wb") as target:
                            target.write(old_midi_bytes)
                            target.flush()
                            os.fsync(target.fileno())
                        os.replace(restore_temp, midi_path)
                except Exception:  # noqa: BLE001 - report rollback failure and continue
                    logger.exception("Could not roll back recording MIDI.")
            return False

        finally:
            for temporary in (json_temp, midi_temp):
                if temporary is not None:
                    self._remove_temp_file(temporary)

    @staticmethod
    def _remove_temp_file(path: str | Path) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as exc:
            logger.debug("Could not remove temporary recording file %s: %s", path, exc)

"""Safe import helpers for AstraKeys recording archives.

The importer reads the archive in place and never calls ZipFile.extract/extractall.
"""

import json
import math
import os
import stat
import zipfile


def _safe_archive_filename(value, extension):
    if not isinstance(value, str) or not value or len(value) > 180:
        raise ValueError("Invalid recording filename in archive")
    if value in (".", "..") or "/" in value or "\\" in value or ":" in value:
        raise ValueError("Archive paths are not allowed")
    if os.path.basename(value) != value or not value.lower().endswith(extension):
        raise ValueError("Unexpected recording file type in archive")
    return value


def _read_recordings_archive(file_path):
    """Read and validate a recordings ZIP without extracting arbitrary paths."""
    max_entries = 2000
    max_file_size = 50 * 1024 * 1024
    max_total_size = 250 * 1024 * 1024
    max_index_size = 4 * 1024 * 1024

    with zipfile.ZipFile(file_path, "r") as archive:
        infos = archive.infolist()
        if len(infos) > max_entries:
            raise ValueError("Archive contains too many files")

        total_size = 0
        members = {}
        index_info = None
        for info in infos:
            raw_name = info.filename
            normalized = raw_name.replace("\\", "/")
            parts = normalized.rstrip("/").split("/")
            if (
                normalized.startswith("/")
                or "\\" in raw_name
                or ":" in normalized
                or any(part in ("", ".", "..") for part in parts)
            ):
                raise ValueError("Archive contains an unsafe path")
            if info.flag_bits & 0x1:
                raise ValueError("Encrypted ZIP entries are not supported")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError("Symbolic links are not allowed in archives")
            if info.is_dir():
                continue

            total_size += info.file_size
            if info.file_size > max_file_size or total_size > max_total_size:
                raise ValueError("Archive is too large")
            if info.compress_size and info.file_size / info.compress_size > 500:
                raise ValueError("Archive compression ratio is suspicious")

            if normalized == "recordings_index.json":
                if index_info is not None:
                    raise ValueError("Archive contains duplicate recording indexes")
                if info.file_size > max_index_size:
                    raise ValueError("Recording index is too large")
                index_info = info
            elif normalized.startswith("recordings/"):
                leaf = normalized[len("recordings/"):]
                if not leaf or "/" in leaf:
                    raise ValueError("Nested paths are not allowed in recordings")
                if not (leaf.lower().endswith(".json") or leaf.lower().endswith(".mid")):
                    raise ValueError("Only JSON and MIDI recording files are allowed")
                if normalized in members:
                    raise ValueError("Archive contains duplicate filenames")
                members[normalized] = info

        if index_info is None:
            raise ValueError("This ZIP does not contain recordings_index.json")

        try:
            index_data = json.loads(archive.read(index_info).decode("utf-8"))
        except Exception as exc:
            raise ValueError("Recording index is invalid") from exc
        if not isinstance(index_data, list) or len(index_data) > 1000:
            raise ValueError("Recording index has an invalid format")

        result = []
        seen_json = set()
        for raw_entry in index_data:
            if not isinstance(raw_entry, dict):
                continue
            json_name = _safe_archive_filename(raw_entry.get("json_file"), ".json")
            if json_name.casefold() in seen_json:
                raise ValueError("Recording index contains duplicate JSON files")
            seen_json.add(json_name.casefold())

            json_info = members.get("recordings/" + json_name)
            if json_info is None:
                raise ValueError(f"Recording file is missing: {json_name}")
            raw_json = archive.read(json_info)
            try:
                recording_data = json.loads(raw_json.decode("utf-8"))
            except Exception as exc:
                raise ValueError(f"Recording file is invalid: {json_name}") from exc
            if not isinstance(recording_data, dict):
                raise TypeError(f"Recording must be a JSON object: {json_name}")
            if not isinstance(recording_data.get("events"), list):
                raise TypeError(f"Recording events must be a list: {json_name}")
            if len(recording_data["events"]) > 2_000_000:
                raise ValueError(f"Recording contains too many events: {json_name}")

            midi_name = raw_entry.get("midi_file")
            midi_bytes = None
            if midi_name:
                midi_name = _safe_archive_filename(midi_name, ".mid")
                midi_info = members.get("recordings/" + midi_name)
                if midi_info is not None:
                    midi_bytes = archive.read(midi_info)
                else:
                    midi_name = None

            display_name = str(raw_entry.get("name") or "Untitled").strip()[:120] or "Untitled"
            try:
                duration = float(raw_entry.get("duration", 0) or 0)
                if not math.isfinite(duration) or duration < 0:
                    duration = 0.0
            except (TypeError, ValueError):
                duration = 0.0

            result.append({
                "name": display_name,
                "date": str(raw_entry.get("date") or "")[:64],
                "favorite": bool(raw_entry.get("favorite", False)),
                "duration": duration,
                "json_original": json_name,
                "json_bytes": raw_json,
                "midi_original": midi_name,
                "midi_bytes": midi_bytes,
            })

        if not result:
            raise ValueError("The archive contains no recordings")
        return result


def _allocate_import_filename(original, used_names):
    stem, extension = os.path.splitext(original)
    candidate = original
    suffix = 2
    while candidate.casefold() in used_names:
        candidate = f"{stem}_import{suffix}{extension}"
        suffix += 1
    used_names.add(candidate.casefold())
    return candidate

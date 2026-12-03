"""Safe import helpers for AstraKeys recording archives.

The importer reads the archive in place and never calls ZipFile.extract/extractall.
"""

import json
import math
import os
import stat
import tempfile
import zipfile


def _safe_archive_filename(value, extension):
    if not isinstance(value, str) or not value or len(value) > 180:
        raise ValueError("Invalid recording filename in archive")
    if value in (".", "..") or "/" in value or "\\" in value or ":" in value:
        raise ValueError("Archive paths are not allowed")
    if os.path.basename(value) != value or not value.lower().endswith(extension):
        raise ValueError("Unexpected recording file type in archive")
    return value



def atomic_write_json(file_path, data):
    """Write JSON to a unique sibling temp file and atomically replace the old file."""
    destination = os.path.abspath(os.fspath(file_path))
    directory = os.path.dirname(destination)
    os.makedirs(directory, exist_ok=True)
    file_descriptor, temporary = tempfile.mkstemp(
        prefix=f".{os.path.basename(destination)}.",
        suffix=".tmp",
        dir=directory,
    )
    try:
        with os.fdopen(
            file_descriptor, "w", encoding="utf-8", newline="\n"
        ) as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        return True
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise


def write_recordings_archive(file_path, index_path, recordings_dir):
    """Create a safe ZIP containing only files referenced by the recordings index."""
    max_entries = 2100
    max_file_size = 50 * 1024 * 1024
    max_total_size = 250 * 1024 * 1024
    max_index_size = 4 * 1024 * 1024

    if not os.path.isfile(index_path) or os.path.islink(index_path):
        raise FileNotFoundError("The recordings index is missing or unsafe.")
    if os.path.getsize(index_path) > max_index_size:
        raise ValueError("The recordings index is too large.")

    with open(index_path, "r", encoding="utf-8") as source:
        index_data = json.load(source)
    if not isinstance(index_data, list) or not index_data:
        raise ValueError("There are no recordings to export.")
    if len(index_data) > 1000:
        raise ValueError("The recordings index contains too many entries.")

    members: list[tuple[str, str, int]] = []
    used_names = set()
    total_size = os.path.getsize(index_path)

    for entry in index_data:
        if not isinstance(entry, dict):
            raise TypeError("The recordings index contains an invalid entry.")
        json_name = _safe_archive_filename(entry.get("json_file"), ".json")
        if json_name.casefold() in used_names:
            raise ValueError("The recordings index contains duplicate filenames.")
        used_names.add(json_name.casefold())

        json_path = os.path.join(recordings_dir, json_name)
        if not os.path.isfile(json_path) or os.path.islink(json_path):
            raise FileNotFoundError(f"Recording file is missing or unsafe: {json_name}")
        json_size = os.path.getsize(json_path)
        if json_size > max_file_size:
            raise ValueError(f"Recording file is too large: {json_name}")
        total_size += json_size
        members.append((json_path, f"recordings/{json_name}", json_size))

        midi_name = entry.get("midi_file")
        if midi_name:
            midi_name = _safe_archive_filename(midi_name, ".mid")
            if midi_name.casefold() not in used_names:
                used_names.add(midi_name.casefold())
                midi_path = os.path.join(recordings_dir, midi_name)
                if os.path.isfile(midi_path) and not os.path.islink(midi_path):
                    midi_size = os.path.getsize(midi_path)
                    if midi_size > max_file_size:
                        raise ValueError(f"MIDI file is too large: {midi_name}")
                    total_size += midi_size
                    members.append((
                        midi_path,
                        f"recordings/{midi_name}",
                        midi_size,
                    ))

        if total_size > max_total_size:
            raise ValueError("The recordings archive would be too large.")

    if len(members) + 1 > max_entries:
        raise ValueError("The recordings archive would contain too many files.")

    destination = os.path.abspath(os.fspath(file_path))
    destination_dir = os.path.dirname(destination)
    os.makedirs(destination_dir, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(destination)}.",
        suffix=".tmp",
        dir=destination_dir,
    )
    os.close(file_descriptor)
    try:
        with zipfile.ZipFile(temporary_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(index_path, "recordings_index.json")
            for source_path, archive_name, _size in members:
                archive.write(source_path, archive_name)

        # Flush the completed central directory before replacing a previous export.
        with open(temporary_path, "rb+") as completed_archive:
            os.fsync(completed_archive.fileno())
        os.replace(temporary_path, destination)
    except Exception:
        try:
            os.remove(temporary_path)
        except OSError:
            pass
        raise


def _read_recordings_archive(file_path):
    """Read and validate a recordings ZIP without extracting arbitrary paths."""
    max_entries = 2100
    max_file_size = 50 * 1024 * 1024
    max_total_size = 250 * 1024 * 1024
    max_index_size = 4 * 1024 * 1024

    with zipfile.ZipFile(file_path, "r") as archive:
        infos = archive.infolist()
        if len(infos) > max_entries:
            raise ValueError("Archive contains too many files")

        total_size = 0
        members = {}
        seen_archive_paths = set()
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

            folded_name = normalized.casefold()
            if folded_name in seen_archive_paths:
                raise ValueError("Archive contains duplicate filenames")
            seen_archive_paths.add(folded_name)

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
            raw_events = recording_data.get("events")
            if not isinstance(raw_events, list):
                raise TypeError(f"Recording events must be a list: {json_name}")
            if len(raw_events) > 2_000_000:
                raise ValueError(f"Recording contains too many events: {json_name}")

            try:
                from .recording_editor import reconstruct_legacy_recording_events

                normalized_events = reconstruct_legacy_recording_events(raw_events)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Recording events are invalid: {json_name}") from exc
            if not normalized_events:
                raise ValueError(f"Recording contains no playable events: {json_name}")
            recording_data["events"] = normalized_events
            try:
                raw_json = json.dumps(
                    recording_data,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                ).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Recording metadata is invalid: {json_name}") from exc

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

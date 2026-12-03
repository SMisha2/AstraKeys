"""Bulk playlist import and preloaded song-library helpers."""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath

from .converter import ConversionOptions, convert_midi_file

MIDI_EXTENSIONS = {".mid", ".midi", ".kar"}
SUPPORTED_EXTENSIONS = MIDI_EXTENSIONS | {".txt", ".json", ".zip"}
MAX_IMPORT_SONGS = 20_000
MAX_IMPORT_ENTRY_BYTES = 16 * 1024 * 1024
MAX_IMPORT_TOTAL_BYTES = 256 * 1024 * 1024
MAX_IMPORT_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_IMPORT_ARCHIVE_ENTRIES = 25_000


def _decode_text(data: bytes) -> str:
    return data.decode("utf-8-sig").strip()


def _json_songs(data: bytes, fallback_name: str) -> list[tuple[str, str]]:
    payload = json.loads(data.decode("utf-8-sig"))
    if isinstance(payload, dict):
        if "content" in payload or "song" in payload:
            items = [payload]
        else:
            items = payload.get("songs", payload.get("playlist", []))
    elif isinstance(payload, list):
        items = payload
    else:
        raise TypeError("JSON playlist must be a list or an object containing songs.")

    if not isinstance(items, list):
        raise TypeError("JSON playlist songs must be a list.")

    result: list[tuple[str, str]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or f"{fallback_name} {index}").strip()
        content = item.get("content") or item.get("song") or ""
        if isinstance(content, str) and content.strip():
            result.append((name or f"{fallback_name} {index}", content.strip()))
    return result


def _convert_midi_bytes(data: bytes, suffix: str, options: ConversionOptions) -> str:
    with tempfile.NamedTemporaryFile(
        prefix="astrakeys-import-",
        suffix=suffix if suffix in MIDI_EXTENSIONS else ".mid",
        delete=False,
    ) as temporary:
        temporary.write(data)
        temporary_path = Path(temporary.name)

    try:
        return convert_midi_file(temporary_path, options).text
    finally:
        temporary_path.unlink(missing_ok=True)


def _songs_from_bytes(
    name: str,
    suffix: str,
    data: bytes,
    options: ConversionOptions,
) -> list[tuple[str, str]]:
    if suffix == ".txt":
        content = _decode_text(data)
        return [(name, content)] if content else []
    if suffix == ".json":
        return _json_songs(data, name)
    if suffix in MIDI_EXTENSIONS:
        content = _convert_midi_bytes(data, suffix, options)
        return [(name, content)] if content.strip() else []
    return []


def load_playlist_sources(
    sources: Iterable[str | Path],
    *,
    options: ConversionOptions | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> tuple[list[tuple[str, str]], list[str]]:
    """Load TXT/JSON/MIDI songs and ZIP collections without extracting archives.

    MIDI and KAR tracks are converted with the standard AstraKeys converter
    defaults. Archives are read in place and never extracted to disk.
    """
    conversion_options = options or ConversionOptions()
    conversion_options.validate()
    files: list[Path] = []
    for source in sources:
        path = Path(source)
        if path.is_dir():
            files.extend(
                sorted(
                    (item for item in path.rglob("*") if item.is_file()),
                    key=lambda item: str(item).casefold(),
                )
            )
        else:
            files.append(path)

    errors: list[str] = []
    jobs: list[tuple[Path, str | None, str, str, int]] = []
    archives: dict[Path, zipfile.ZipFile] = {}
    total_bytes = 0

    try:
        for path in files:
            suffix = path.suffix.casefold()
            if suffix == ".zip":
                try:
                    archive_size_on_disk = path.stat().st_size
                except OSError as exc:
                    errors.append(f"{path.name}: {exc}")
                    continue
                if archive_size_on_disk > MAX_IMPORT_ARCHIVE_BYTES:
                    errors.append(
                        f"{path.name}: ZIP превышает лимит "
                        f"{MAX_IMPORT_ARCHIVE_BYTES // (1024 * 1024)} МБ."
                    )
                    continue

                try:
                    archive = zipfile.ZipFile(path, "r")
                except (OSError, zipfile.BadZipFile) as exc:
                    errors.append(f"{path.name}: не удалось открыть ZIP ({exc})")
                    continue

                try:
                    infos = archive.infolist()
                except (OSError, zipfile.BadZipFile) as exc:
                    errors.append(f"{path.name}: повреждён список файлов ZIP ({exc})")
                    archive.close()
                    continue
                if len(infos) > MAX_IMPORT_ARCHIVE_ENTRIES:
                    errors.append(
                        f"{path.name}: в ZIP слишком много элементов "
                        f"(лимит {MAX_IMPORT_ARCHIVE_ENTRIES:,})."
                    )
                    archive.close()
                    continue

                eligible = []
                seen_member_names = set()
                invalid_archive_reason = None
                for info in infos:
                    if info.is_dir():
                        continue
                    raw_name = info.filename
                    normalized = raw_name.replace("\\", "/")
                    member_suffix = PurePosixPath(normalized).suffix.casefold()
                    if member_suffix not in (MIDI_EXTENSIONS | {".txt", ".json"}):
                        continue
                    parts = normalized.rstrip("/").split("/")
                    if (
                        normalized.startswith("/")
                        or "\\" in raw_name
                        or ":" in normalized
                        or any(part in ("", ".", "..") for part in parts)
                    ):
                        invalid_archive_reason = (
                            f"ZIP содержит небезопасный путь: {raw_name}"
                        )
                        break
                    folded_name = normalized.casefold()
                    if folded_name in seen_member_names:
                        invalid_archive_reason = (
                            f"ZIP содержит повторяющееся имя файла: {raw_name}"
                        )
                        break
                    seen_member_names.add(folded_name)
                    if info.file_size < 0:
                        invalid_archive_reason = (
                            f"ZIP содержит некорректный размер файла: {raw_name}"
                        )
                        break
                    eligible.append(info)

                if invalid_archive_reason:
                    errors.append(f"{path.name}: {invalid_archive_reason}.")
                    archive.close()
                    continue

                archive_size = sum(info.file_size for info in eligible)
                if archive_size > MAX_IMPORT_TOTAL_BYTES:
                    errors.append(
                        f"{path.name}: архив больше допустимого лимита "
                        f"{MAX_IMPORT_TOTAL_BYTES // (1024 * 1024)} МБ."
                    )
                    archive.close()
                    continue

                archives[path] = archive
                for info in eligible:
                    member_suffix = PurePosixPath(info.filename).suffix.casefold()
                    title = PurePosixPath(info.filename).stem.strip() or path.stem
                    if info.file_size > MAX_IMPORT_ENTRY_BYTES:
                        errors.append(
                            f"{info.filename}: файл превышает лимит "
                            f"{MAX_IMPORT_ENTRY_BYTES // (1024 * 1024)} МБ."
                        )
                        continue
                    total_bytes += info.file_size
                    jobs.append((path, info.filename, title, member_suffix, info.file_size))
                continue

            if suffix not in (MIDI_EXTENSIONS | {".txt", ".json"}):
                errors.append(f"{path.name}: неподдерживаемый формат.")
                continue
            try:
                size = path.stat().st_size
            except OSError as exc:
                errors.append(f"{path.name}: {exc}")
                continue
            if size > MAX_IMPORT_ENTRY_BYTES:
                errors.append(
                    f"{path.name}: файл превышает лимит "
                    f"{MAX_IMPORT_ENTRY_BYTES // (1024 * 1024)} МБ."
                )
                continue
            total_bytes += size
            jobs.append((path, None, path.stem.strip() or path.name, suffix, size))

        if total_bytes > MAX_IMPORT_TOTAL_BYTES:
            return [], errors + [
                f"Общий размер коллекции превышает допустимый лимит {MAX_IMPORT_TOTAL_BYTES // (1024 * 1024)} МБ."
            ]
        if len(jobs) > MAX_IMPORT_SONGS:
            return [], errors + [
                f"В коллекции больше {MAX_IMPORT_SONGS:,} файлов; разделите её на части."
            ]

        songs: list[tuple[str, str]] = []
        total = len(jobs)
        for index, (source_path, member, name, suffix, _size) in enumerate(jobs, start=1):
            try:
                if member is None:
                    data = source_path.read_bytes()
                else:
                    data = archives[source_path].read(member)
                songs.extend(
                    _songs_from_bytes(name, suffix, data, conversion_options)
                )
                if len(songs) > MAX_IMPORT_SONGS:
                    del songs[MAX_IMPORT_SONGS:]
                    errors.append(
                        f"{name}: импорт ограничен {MAX_IMPORT_SONGS:,} песнями."
                    )
                    break
            except Exception as exc:  # noqa: BLE001 - report per-file failures, continue the import
                errors.append(f"{name}: {exc}")
            if progress is not None:
                progress(index, total, name)

        return songs, errors
    finally:
        for archive in archives.values():
            archive.close()


def load_bundled_playlist(path: str | Path) -> tuple[list[tuple[str, str]], str]:
    """Read the compressed release catalogue and return its SHA-256 digest."""
    catalogue_path = Path(path)
    compressed = catalogue_path.read_bytes()
    with gzip.open(catalogue_path, "rt", encoding="utf-8") as stream:
        payload = json.load(stream)

    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Unsupported bundled playlist catalogue format.")
    items = payload.get("songs")
    if not isinstance(items, list):
        raise TypeError("Bundled playlist catalogue does not contain a songs list.")

    songs: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "Song").strip()
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            songs.append((name or "Song", content.strip()))
    return songs, hashlib.sha256(compressed).hexdigest()


def song_fingerprint(content: str) -> str:
    """Stable identity for a song's converted note sequence."""
    normalized = content.strip().replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def filter_playlist_indices(names: Iterable[str], query: str) -> set[int]:
    """Return original row indices whose song titles contain a search query."""
    normalized_query = str(query or "").strip().casefold()
    if not normalized_query:
        return set(range(len(names))) if isinstance(names, (list, tuple)) else {
            index for index, _name in enumerate(names)
        }
    return {
        index
        for index, name in enumerate(names)
        if normalized_query in str(name or "").casefold()
    }


def allocate_unique_song_name(
    raw_name: str,
    existing_names: set[str],
    next_suffixes: dict[str, int] | None = None,
) -> str:
    """Allocate a case-insensitively unique title in amortized O(1) time.

    existing_names contains case-folded names and is updated in place.
    next_suffixes can be shared across a batch so repeated titles do not
    rescan all suffixes allocated earlier in that batch.
    """
    name = str(raw_name or "").strip() or "Song"
    folded = name.casefold()
    if folded not in existing_names:
        existing_names.add(folded)
        if next_suffixes is not None:
            next_suffixes.setdefault(folded, 2)
        return name

    suffix = max(2, (next_suffixes or {}).get(folded, 2))
    while True:
        candidate = f"{name} ({suffix})"
        candidate_folded = candidate.casefold()
        if candidate_folded not in existing_names:
            existing_names.add(candidate_folded)
            if next_suffixes is not None:
                next_suffixes[folded] = suffix + 1
            return candidate
        suffix += 1


def merge_bundled_songs(
    existing: Iterable[tuple[str, str]],
    bundled: Iterable[tuple[str, str]],
    imported_fingerprints: Iterable[str] = (),
) -> tuple[list[tuple[str, str]], set[str], int]:
    """Merge newly bundled songs without replacing or resurrecting user songs."""
    merged = [
        (name, content) for name, content in existing if content.strip()
    ]
    imported = set(imported_fingerprints)
    existing_content = {content.strip() for _name, content in merged if content.strip()}
    existing_names = {name.casefold() for name, _content in merged}
    next_suffixes: dict[str, int] = {}
    added = 0

    for raw_name, raw_content in bundled:
        name = raw_name.strip() or "Song"
        content = raw_content.strip()
        if not content:
            continue

        fingerprint = song_fingerprint(content)
        if fingerprint in imported:
            continue
        imported.add(fingerprint)

        if content in existing_content:
            continue

        unique_name = allocate_unique_song_name(
            name, existing_names, next_suffixes
        )
        merged.append((unique_name, content))
        existing_content.add(content)
        added += 1

    return merged, imported, added

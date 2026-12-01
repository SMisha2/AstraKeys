"""AstraKeys reusable application core."""

from .notes import (
    KEY_TO_MIDI,
    MIXED_TOKEN_RE,
    ROBLOX_KEYS,
    SHARP_ALIASES,
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    TIMED_NOTE_RE,
    TRANSPOSE_END,
    TRANSPOSE_RE,
    TRANSPOSE_START,
    analyze_song_range,
    get_keyboard_parts,
    is_timed_note_text,
    is_valid_key,
    key_to_midi,
    parse_timed_note_text,
    preprocess_song_text,
    sanitize_note_text,
    suggest_transpose,
)
from .midi import recording_events_to_midi_notes
from .audio import synthesize_audio_block
from .recordings import (
    _allocate_import_filename,
    _read_recordings_archive,
    _safe_archive_filename,
)

__all__ = [
    "KEY_TO_MIDI", "MIXED_TOKEN_RE", "ROBLOX_KEYS", "SHARP_ALIASES",
    "SHIFT_SYMBOL_MAP", "TIMED_MARKER", "TIMED_NOTE_RE", "TRANSPOSE_END",
    "TRANSPOSE_RE", "TRANSPOSE_START", "analyze_song_range", "get_keyboard_parts",
    "is_timed_note_text", "is_valid_key", "key_to_midi", "parse_timed_note_text",
    "preprocess_song_text", "sanitize_note_text", "suggest_transpose",
    "recording_events_to_midi_notes", "synthesize_audio_block",
    "_allocate_import_filename", "_read_recordings_archive", "_safe_archive_filename",
]

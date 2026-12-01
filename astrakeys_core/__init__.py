"""AstraKeys reusable application core."""

from .audio import synthesize_audio_block
from .converter import (
    ConversionOptions,
    ConversionResult,
    convert_midi_file,
    convert_notes,
    read_midi,
)
from .midi import recording_events_to_midi_notes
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
from .recordings import (
    _allocate_import_filename,
    _read_recordings_archive,
    _safe_archive_filename,
)

__all__ = [
    "analyze_song_range",
    "ConversionOptions",
    "ConversionResult",
    "convert_midi_file",
    "convert_notes",
    "get_keyboard_parts",
    "is_timed_note_text",
    "is_valid_key",
    "KEY_TO_MIDI",
    "key_to_midi",
    "MIXED_TOKEN_RE",
    "parse_timed_note_text",
    "preprocess_song_text",
    "read_midi",
    "recording_events_to_midi_notes",
    "ROBLOX_KEYS",
    "sanitize_note_text",
    "SHARP_ALIASES",
    "SHIFT_SYMBOL_MAP",
    "suggest_transpose",
    "synthesize_audio_block",
    "TIMED_MARKER",
    "TIMED_NOTE_RE",
    "TRANSPOSE_END",
    "TRANSPOSE_RE",
    "TRANSPOSE_START",
    "_allocate_import_filename",
    "_read_recordings_archive",
    "_safe_archive_filename",
]

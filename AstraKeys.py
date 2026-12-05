# -*- coding: utf-8 -*-
"""
AstraKeys v1.4.0 — music studio with integrated MIDI converter
+ mixed timed-notes format:  C {1441ms release}   I   [Q I] {214842ms press}
+ optimized "play without pedal" (progressive sleep instead of busy-wait)
+ no virtual keyboard widget
+ no humanize / no start delay
+ clean modes: No delays / With delays
+ fixed auto_play_no_pedal toggle (toggled(bool) + _to_bool)
+ '~' marker — next single note is played together with Ctrl (0ms gap);
        chord after '~' consumes the marker without applying Ctrl.
"""

import os
import sys
import time
import threading
import re
import random
import json
import logging
import zipfile
import html
import shutil
import stat
import hashlib
import math
import platform
from datetime import datetime

from astrakeys_core.platform_input import (
    activate_roblox_application,
    keyboard_input_notice,
)
from astrakeys_core.platform_paths import application_data_dir

import requests
from PyQt6 import QtWidgets, QtCore, QtGui

try:
    from PyQt6.QtWebEngineCore import (
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineScript,
        QWebEngineSettings,
    )
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    HAS_WEBENGINE = True
except ImportError:
    QWebEnginePage = QWebEngineProfile = QWebEngineScript = QWebEngineSettings = QWebEngineView = None
    HAS_WEBENGINE = False

from astrakeys_core.notes import (
    MIXED_TOKEN_RE,
    KEY_TO_MIDI,
    ROBLOX_KEYS,
    SHARP_ALIASES,
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    TIMED_NOTE_RE,
    TRANSPOSE_RE,
    TRANSPOSE_END,
    TRANSPOSE_START,
    analyze_song_range,
    get_keyboard_parts,
    is_timed_note_text,
    is_valid_key,
    key_to_midi,
    KeyboardKeyState,
    normalize_keyboard_char,
    parse_timed_note_text,
    preprocess_song_text,
    sanitize_note_text,
    suggest_transpose,
)
from astrakeys_core.recordings import (
    _allocate_import_filename,
    _read_recordings_archive,
    _safe_archive_filename,
    atomic_write_json,
    write_recordings_archive,
)
from astrakeys_core.bug_report import build_bug_report_url, read_safe_log_attachment
from astrakeys_core.recording_editor import (
    delete_recording_note,
    edit_recording_note,
    finalize_recording_events,
    normalize_recording_events,
    pair_recording_events,
    quantize_recording_events,
    reconstruct_legacy_recording_events,
    shift_recording_events,
)
from astrakeys_core.midi import recording_events_to_midi_notes
from astrakeys_core.playback import (
    build_note_delay_schedule,
    build_note_release_schedule,
    build_timed_playback_schedule,
    choose_keyboard_mistake_keys,
    delayed_note_deadlines,
    normalize_bpm,
    no_pedal_timing,
    should_show_bpm_controls,
    should_wait_for_timed_event,
)
from astrakeys_core.audio import synthesize_audio_block
from astrakeys_core.converter import convert_notes
from astrakeys_core.playlist_library import (
    allocate_unique_song_name,
    filter_playlist_indices,
    load_bundled_playlist,
    load_playlist_sources,
)
from astrakeys_core.vp_sheets import (
    VP_CAPTURE_PAGE_SCRIPT,
    VP_RESPONSE_CAPTURE_SCRIPT,
    VP_SHEETS_URL,
    build_vp_search_focus_script,
    extract_vp_sheet_candidates,
    normalize_vp_sheet_notes,
    normalize_vp_sheet_title,
)
from astrakeys_core.shared_catalog import (
    build_catalog_submission_url,
    load_shared_catalog,
)
from astrakeys_core.build_config import BUILD_FLAVOR as _BUILD_FLAVOR
from astrakeys_core.update_manager import (
    FLAVORS as UPDATE_FLAVORS,
    MAX_UPDATE_ASSET_BYTES,
    fetch_release_catalog,
    parse_checksum_file,
    select_release,
)
from astrakeys_converter import ConverterDialog

try:
    from midiutil import MIDIFile
    HAS_MIDI = True
except ImportError:
    HAS_MIDI = False

try:
    import mido
    HAS_MIDI_OUT = True
except ImportError:
    mido = None
    HAS_MIDI_OUT = False

try:
    import win32gui, win32con
except Exception:
    win32gui = win32con = None

try:
    from pynput.keyboard import Controller, Key, Listener
    PYNPUT_IMPORT_ERROR = ""
except Exception as exc:
    Controller = Key = Listener = None
    PYNPUT_IMPORT_ERROR = str(exc)

try:
    import numpy as np
    import sounddevice as sd
    HAS_AUDIO = True
except Exception:
    np = None
    sd = None
    HAS_AUDIO = False


# ═══════════════════════════════════════════════════════════════════
#                            CONSTANTS
# ═══════════════════════════════════════════════════════════════════

CURRENT_VERSION = "1.5.3"
GITHUB_OWNER = "sqeuka"
GITHUB_REPO = "AstraKeys"
BUILD_FLAVOR = _BUILD_FLAVOR if _BUILD_FLAVOR in {"full", "lite"} else "full"
ASSET_NAME = f"AstraKeys-{BUILD_FLAVOR}.exe" if os.name == "nt" else ""

# Keep user data outside the installation directory. This makes shortcuts and
# launches from arbitrary working directories behave consistently.
def _is_packaged_executable():
    """Detect PyInstaller and Nuitka builds without misclassifying pytest.exe."""
    if getattr(sys, "frozen", False) or globals().get("__compiled__") is not None:
        return True
    executable = os.path.abspath(getattr(sys, "executable", ""))
    entry_point = os.path.abspath(sys.argv[0]) if sys.argv else ""
    if not executable.lower().endswith(".exe") or not entry_point:
        return False
    try:
        return os.path.samefile(executable, entry_point)
    except OSError:
        return False


IS_PACKAGED_EXECUTABLE = _is_packaged_executable()


def _get_application_path():
    """Resolve the actual executable path for PyInstaller and Nuitka builds."""
    if IS_PACKAGED_EXECUTABLE:
        candidates = (
            os.environ.get("APPIMAGE", ""),
            sys.argv[0] if sys.argv else "",
            sys.executable,
        )
        for candidate in candidates:
            if candidate:
                absolute = os.path.abspath(candidate)
                if os.path.isfile(absolute):
                    return absolute
    return os.path.abspath(__file__)


APP_EXECUTABLE_PATH = _get_application_path()
APP_DIR = os.path.dirname(APP_EXECUTABLE_PATH)
APP_DATA_DIR = str(application_data_dir("AstraKeys"))
try:
    os.makedirs(APP_DATA_DIR, exist_ok=True)
except OSError:
    # Bundled .app and AppImage locations may be read-only. Fall back to a
    # writable user directory instead of trying to write beside the binary.
    if os.name == "nt":
        fallback_root = os.environ.get("APPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Roaming"
        )
    else:
        fallback_root = os.path.join(
            os.path.expanduser("~"), ".local", "share"
        )
    APP_DATA_DIR = os.path.join(fallback_root, "AstraKeys")
    os.makedirs(APP_DATA_DIR, exist_ok=True)


def _migrate_legacy_data():
    """Copy user files from pre-1.3.2 installations without deleting originals."""
    legacy_items = (
        "astrakeys.log", "playlist.json", "app_settings.json",
        "pedal_settings.json", "recordings_index.json", "overlay_settings.json",
        "window_state.json", "draft.txt", "hotkeys.json", "play_history.json",
        "song_profiles.json", "recordings", "backups",
    )
    for item in legacy_items:
        source = os.path.join(APP_DIR, item)
        destination = os.path.join(APP_DATA_DIR, item)
        if os.path.normcase(source) == os.path.normcase(destination):
            continue
        if os.path.exists(destination) or not os.path.exists(source):
            continue
        try:
            if os.path.isdir(source):
                shutil.copytree(source, destination)
            else:
                shutil.copy2(source, destination)
        except Exception as exc:
            print(f"Could not migrate {item}: {exc}", file=sys.stderr)


_migrate_legacy_data()

LOG_FILE = os.path.join(APP_DATA_DIR, "astrakeys.log")
PLAYLIST_FILE = os.path.join(APP_DATA_DIR, "playlist.json")
BUNDLED_PLAYLIST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "bundled_playlist.json.gz")
SETTINGS_FILE = os.path.join(APP_DATA_DIR, "app_settings.json")
PEDAL_FILE = os.path.join(APP_DATA_DIR, "pedal_settings.json")
RECORDINGS_INDEX = os.path.join(APP_DATA_DIR, "recordings_index.json")
OVERLAY_FILE = os.path.join(APP_DATA_DIR, "overlay_settings.json")
WINDOW_FILE = os.path.join(APP_DATA_DIR, "window_state.json")
DRAFT_FILE = os.path.join(APP_DATA_DIR, "draft.txt")
HOTKEYS_FILE = os.path.join(APP_DATA_DIR, "hotkeys.json")
HISTORY_FILE = os.path.join(APP_DATA_DIR, "play_history.json")
SONG_PROFILES_FILE = os.path.join(APP_DATA_DIR, "song_profiles.json")
RECORDINGS_DIR = os.path.join(APP_DATA_DIR, "recordings")
BACKUP_DIR = os.path.join(APP_DATA_DIR, "backups")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("AstraKeys")
logger.info(f"Starting AstraKeys v{CURRENT_VERSION}")


# ═══════════════════════════════════════════════════════════════════
#                            DEFAULT HOTKEYS
# ═══════════════════════════════════════════════════════════════════

DEFAULT_HOTKEYS = {
    "toggle_play":   "f1",
    "restart":       "f2",
    "skip_fwd":      "f3",
    "skip_back":     "f4",
    "pause_playback":"f5",
    "freeze":        "f6",
    "next_mode":     "f7",
    "next_song":     "f8",
    "stop":          "f9",
    "last_rec":      "f10",
    "record":        "f12",
    "speed_up":      "ctrl+up",
    "speed_down":    "ctrl+down",
}


def load_hotkeys():
    hk = dict(DEFAULT_HOTKEYS)
    try:
        if os.path.exists(HOTKEYS_FILE):
            with open(HOTKEYS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if k in hk:
                    hk[k] = v
    except Exception as e:
        logger.error(f"load_hotkeys: {e}")
    return hk


def save_hotkeys(hk):
    try:
        with open(HOTKEYS_FILE, "w", encoding="utf-8") as f:
            json.dump(hk, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"save_hotkeys: {e}")


# ═══════════════════════════════════════════════════════════════════
#                            THEMES
# ═══════════════════════════════════════════════════════════════════

def _to_rgba(hex_color, alpha):
    h = hex_color.lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.3f})"


def _mk_theme(key, name_key, is_dark, bg, bg_alt, panel, panel_alt, inp,
                text, text_muted, text_dim, accent, accent_hover, accent_press,
                accent_text, border, danger="#e05a4d", danger_hover="#ff6a5d",
                success="#5cb85c"):
    return {
        "key": key, "name_key": name_key, "is_dark": is_dark,
        "bg": bg, "bg_alt": bg_alt,
        "panel": panel, "panel_alt": panel_alt, "input": inp,
        "text": text, "text_muted": text_muted, "text_dim": text_dim,
        "accent": accent, "accent_hover": accent_hover, "accent_press": accent_press,
        "accent_text": accent_text,
        "accent_soft": _to_rgba(accent, 0.10),
        "border": border, "border_accent": _to_rgba(accent, 0.30),
        "danger": danger, "danger_hover": danger_hover, "success": success,
        "selection": _to_rgba(accent, 0.22),
        "scrollbar": panel_alt, "scrollbar_hover": border,
        "overlay_bg": bg, "overlay_text": accent_hover,
        "overlay_accent": accent, "overlay_highlight": _to_rgba(accent, 0.35),
    }


THEMES = {
    "gold": _mk_theme("gold", "theme.gold", True,
        "#0a0a0a", "#0f0f0f", "#151515", "#1c1c1c", "#181818",
        "#f5f3f1", "#8a8a8a", "#5a5a5a",
        "#d4af37", "#ffd86a", "#b8942a", "#0a0a0a", "#262626"),
    "sand": _mk_theme("sand", "theme.sand", False,
        "#f5efe1", "#ece4d0", "#ffffff", "#faf6ec", "#ffffff",
        "#2b2418", "#7c7160", "#ab9f88",
        "#a67c00", "#c99612", "#8a6508", "#ffffff", "#e6dcc3"),
    "blue": _mk_theme("blue", "theme.blue", True,
        "#08121e", "#0b1824", "#0f1e2e", "#142838", "#101f2d",
        "#e8f2ff", "#7a90a8", "#4a5d72",
        "#4ea3ff", "#82c0ff", "#2d7ed4", "#001018", "#1a2e44"),
    "purple": _mk_theme("purple", "theme.purple", True,
        "#100a1e", "#160f28", "#1d1433", "#241a40", "#1a1230",
        "#f0e8ff", "#9488b0", "#5e5578",
        "#a060ff", "#c896ff", "#7d3fd8", "#0a0618", "#2a1f4a"),
    "green": _mk_theme("green", "theme.green", True,
        "#081410", "#0c1c16", "#10281e", "#163428", "#122c22",
        "#e8fff0", "#80a890", "#4a6a58",
        "#4dcc80", "#80e8a0", "#2da060", "#041810", "#1c3e30"),
    "pink": _mk_theme("pink", "theme.pink", True,
        "#1a0812", "#240c1a", "#2e1022", "#3a162c", "#2a0e20",
        "#ffe8f2", "#b088a0", "#755868",
        "#ff5ca8", "#ff8cc4", "#d43a82", "#180610", "#3e1a2e"),
    "red": _mk_theme("red", "theme.red", True,
        "#1a0808", "#240c0c", "#2e1010", "#3a1616", "#2a0e0e",
        "#ffe8e8", "#b08888", "#755858",
        "#ff5050", "#ff8080", "#d43030", "#180404", "#3e1a1a"),
    "cyan": _mk_theme("cyan", "theme.cyan", True,
        "#081618", "#0c1c20", "#10282e", "#163438", "#122c30",
        "#e8feff", "#80a8b0", "#4a6870",
        "#3cd0e0", "#70e8f0", "#20a0b0", "#041418", "#1c3a3e"),
    "orange": _mk_theme("orange", "theme.orange", True,
        "#1a1008", "#24160c", "#2e1c10", "#3a2416", "#2a1a0e",
        "#ffeee0", "#b09880", "#756858",
        "#ff8c30", "#ffb060", "#d46a10", "#180c04", "#3e2818"),
    "mono": _mk_theme("mono", "theme.mono", True,
        "#0a0a0a", "#101010", "#161616", "#1e1e1e", "#181818",
        "#f0f0f0", "#909090", "#606060",
        "#d0d0d0", "#ffffff", "#a8a8a8", "#0a0a0a", "#282828"),
}

_current_theme_key = "gold"


def get_theme():
    return THEMES.get(_current_theme_key, THEMES["gold"])


def _parse_color(s):
    try:
        if not isinstance(s, str):
            return (255, 255, 255, 255)
        if s.startswith('#'):
            h = s[1:]
            if len(h) == 3:
                h = ''.join(c * 2 for c in h)
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        if s.startswith('rgba'):
            parts = s[5:-1].split(',')
            return (int(float(parts[0])), int(float(parts[1])),
                    int(float(parts[2])), int(float(parts[3]) * 255))
        if s.startswith('rgb'):
            parts = s[4:-1].split(',')
            return (int(float(parts[0])), int(float(parts[1])),
                    int(float(parts[2])), 255)
    except Exception:
        pass
    return (255, 255, 255, 255)


def _rgba_to_str(c):
    r, g, b, a = (max(0, min(255, int(x))) for x in c)
    if a >= 255:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r},{g},{b},{a / 255:.3f})"


def _lerp_rgba(c1, c2, t):
    return tuple(a + (b - a) * t for a, b in zip(c1, c2))


def build_qss(t):
    return f"""
    QWidget {{
        background: {t['bg']};
        color: {t['text']};
        font-family: 'Segoe UI', 'Inter', Arial, sans-serif;
        font-size: 9pt;
    }}
    QToolTip {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        padding: 4px 8px;
        border-radius: 4px;
    }}
    QPushButton {{
        background: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 7px;
        padding: 6px 14px;
        min-height: 20px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background: {t['panel']};
        border-color: {t['border_accent']};
    }}
    QPushButton:pressed {{ background: {t['bg_alt']}; }}
    QPushButton:disabled {{
        color: {t['text_dim']};
        border-color: {t['border']};
        background: {t['bg_alt']};
    }}
    QPushButton[role="primary"] {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {t['accent_hover']}, stop:1 {t['accent']});
        color: {t['accent_text']};
        border: 1px solid {t['accent']};
        font-weight: 600;
        padding: 6px 16px;
    }}
    QPushButton[role="primary"]:hover {{
        background: {t['accent_hover']};
        border-color: {t['accent_hover']};
    }}
    QPushButton[role="primary"]:pressed {{ background: {t['accent_press']}; }}
    QPushButton[role="danger"] {{
        background: {t['panel_alt']};
        color: {t['danger']};
        border: 1px solid {t['danger']};
    }}
    QPushButton[role="danger"]:hover {{ background: {t['danger']}; color: #ffffff; }}
    QPushButton[role="icon"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 7px;
        padding: 0 6px;
        font-size: 12pt;
    }}
    QPushButton[role="icon"]:hover {{
        background: {t['accent_soft']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="icon"]:checked {{
        background: {t['selection']};
        border-color: {t['accent']};
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
        background: {t['input']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 7px;
        padding: 6px 9px;
        selection-background-color: {t['accent']};
        selection-color: {t['accent_text']};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {t['accent']}; }}
    QComboBox {{
        background: {t['input']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 7px;
        padding: 5px 10px;
        min-height: 22px;
    }}
    QComboBox:hover {{ border-color: {t['border_accent']}; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        border-radius: 7px;
        selection-background-color: {t['selection']};
        selection-color: {t['text']};
        outline: none;
        padding: 4px;
    }}
    QCheckBox {{ color: {t['text']}; spacing: 8px; padding: 2px; }}
    QCheckBox::indicator {{
        width: 15px; height: 15px;
        border: 1.5px solid {t['border_accent']};
        border-radius: 4px;
        background: {t['input']};
    }}
    QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
    QCheckBox::indicator:checked {{
        background: {t['accent']};
        border-color: {t['accent']};
    }}
    QListWidget, QTreeWidget, QTableWidget {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        outline: none;
        padding: 4px;
    }}
    QListWidget::item {{ padding: 6px 10px; border-radius: 5px; min-height: 18px; }}
    QListWidget::item:hover {{ background: {t['panel_alt']}; }}
    QListWidget::item:selected {{ background: {t['selection']}; color: {t['text']}; }}
    QSlider::groove:horizontal {{ height: 5px; background: {t['border']}; border-radius: 3px; }}
    QSlider::handle:horizontal {{
        background: {t['accent']};
        width: 14px; height: 14px;
        margin: -5px 0; border-radius: 7px;
        border: 2px solid {t['panel']};
    }}
    QSlider::handle:horizontal:hover {{ background: {t['accent_hover']}; }}
    QSlider::sub-page:horizontal {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {t['accent']}, stop:1 {t['accent_hover']});
        border-radius: 3px;
    }}
    QProgressBar {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 5px;
        height: 9px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {t['accent']}, stop:1 {t['accent_hover']});
        border-radius: 4px;
    }}
    QTabWidget::pane {{
        border: 1px solid {t['border']};
        border-radius: 10px;
        top: -1px;
        background: {t['panel']};
    }}
    QTabBar::tab {{
        background: transparent;
        color: {t['text_muted']};
        padding: 8px 18px;
        border: none;
        border-bottom: 2px solid transparent;
        margin-right: 2px;
        font-weight: 500;
    }}
    QTabBar::tab:hover {{ color: {t['text']}; }}
    QTabBar::tab:selected {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; }}
    QGroupBox {{
        border: 1px solid {t['border']};
        border-radius: 10px;
        margin-top: 14px;
        padding-top: 12px;
        color: {t['text_muted']};
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 14px;
        padding: 0 6px;
        color: {t['accent']};
    }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {t['scrollbar']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; }}
    QScrollBar::handle:horizontal {{ background: {t['scrollbar']}; border-radius: 5px; min-width: 30px; }}
    QScrollBar::handle:horizontal:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
    QFrame#titlebar {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {t['bg_alt']}, stop:1 {t['bg']});
        border: none;
        border-bottom: 1px solid {t['border']};
    }}
    QFrame#accent_line {{ background: {t['accent']}; max-height: 1px; min-height: 1px; border: none; }}
    QLabel#app_title {{ font-size: 13pt; font-weight: 700; color: {t['accent']}; background: transparent; }}
    QLabel#section_label {{
        color: {t['text_muted']};
        font-size: 8pt; font-weight: 700;
        letter-spacing: 2px;
        background: transparent;
    }}
    QLabel#status_normal {{ color: {t['text_muted']}; font-size: 8pt; background: transparent; }}
    QLabel#status_accent {{ color: {t['accent']}; font-size: 9pt; font-weight: 600; background: transparent; }}
    QLabel#status_pos {{
        color: {t['text_dim']}; font-size: 8pt;
        font-family: 'Consolas', 'Courier New', monospace;
        background: transparent;
    }}
    QTextEdit#song_display {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 10px;
        font-family: 'Consolas', 'Courier New', monospace;
        font-size: 11pt;
    }}
    QDialog {{ background: {t['bg']}; }}
    QMessageBox {{ background: {t['panel']}; }}
    QMessageBox QLabel {{ color: {t['text']}; }}
    QMenu {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        border-radius: 7px;
        padding: 5px;
    }}
    QMenu::item {{ padding: 6px 22px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {t['selection']}; }}
    QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
    """


def apply_theme(app):
    if app is None:
        return
    app.setStyleSheet(build_qss(get_theme()))


# ═══════════════════════════════════════════════════════════════════
#                         TRANSLATIONS
# ═══════════════════════════════════════════════════════════════════

LANGUAGES = {
    'ru': {
        'app.title': 'AstraKeys',
        'app.about_title': 'О программе',
        'app.about_text': ('AstraKeys v{version} · {flavor}\nАвтор: SMisha2\n\nПианино для Roblox.'),
        'ui.ok': 'OK', 'ui.cancel': 'Отмена', 'ui.close': 'Закрыть',
        'ui.yes': 'Да', 'ui.no': 'Нет', 'ui.add': 'Добавить',
        'ui.remove': 'Удалить', 'ui.save': 'Сохранить', 'ui.load': 'Загрузить',
        'ui.import': 'Импорт', 'ui.export': 'Экспорт', 'ui.reset': 'Сбросить',
        'ui.refresh': 'Обновить', 'ui.error': 'Ошибка',
        'ui.warning': 'Предупреждение', 'ui.info': 'Информация',
        'ui.done': 'Готово', 'ui.confirm': 'Подтверждение',
        'theme.gold': 'Золото', 'theme.sand': 'Песок',
        'theme.blue': 'Синий', 'theme.purple': 'Фиолетовый',
        'theme.green': 'Зелёный', 'theme.pink': 'Розовый',
        'theme.red': 'Красный', 'theme.cyan': 'Голубой',
        'theme.orange': 'Оранжевый', 'theme.mono': 'Моно',
        'titlebar.about_tooltip': 'О программе',
        'titlebar.theme_tooltip': 'Сменить тему',
        'titlebar.log_tooltip': 'Лог',
        'titlebar.lang_tooltip': 'Язык',
        'titlebar.custom_theme': 'Свой цвет',
        'playlist.section': 'ЛОКАЛЬНЫЙ ПЛЕЙЛИСТ',
        'playlist.local_tab': 'Локальный',
        'playlist.local_search_placeholder': 'Поиск по названию песни…',
        'playlist.local_count': 'Показано: {shown} из {total}',
        'playlist.action_add': 'Добавить', 'playlist.action_remove': 'Удалить',
        'playlist.action_rename': 'Имя', 'playlist.action_save': 'Экспорт',
        'playlist.action_load': 'Открыть', 'playlist.action_bulk': 'Импорт',
        'playlist.shared_tab': 'Общий каталог',
        'playlist.shared_intro': 'Общий каталог AstraKeys: одобренные песни сообщества. Свои композиции можно отправить на проверку. VP Sheets открывается отдельно.',
        'playlist.shared_search_placeholder': 'Введите запрос для поиска…',
        'playlist.search_title': 'Название',
        'playlist.search_trello': 'Доска Trello',
        'playlist.search_label': 'Метка',
        'playlist.shared_name_placeholder': 'Название песни для добавления из буфера',
        'playlist.open_shared': 'Искать в VP Sheets',
        'playlist.add_shared_selected': 'Добавить выбранную в локальный',
        'playlist.import_clipboard': 'Добавить ноты из буфера',
        'playlist.shared_api_note': 'Песни из каталога можно добавить в локальный плейлист двойным щелчком. Чтобы поделиться своей композицией, выбери её во вкладке «Локальный» и нажми значок облака. Публикации проверяются перед добавлением.',
        'playlist.shared_count': 'Песен в каталоге: {total} · Показано: {shown}',
        'playlist.shared_open_error': 'Не удалось открыть VP Sheets в браузере.',
        'playlist.shared_query_copied': 'Поисковый запрос скопирован — вставь его в поле поиска на сайте.',
        'playlist.already_local': 'Эта песня уже есть в локальном плейлисте.',
        'playlist.select_shared_song': 'Сначала выбери песню во встроенном каталоге.',
        'playlist.clipboard_empty': 'Буфер обмена пуст. Скопируй ноты на сайте VP Sheets и повтори.',
        'playlist.added_to_local': 'Добавлено в локальный плейлист: {name}',
        'playlist.refresh_online': 'Обновить общий каталог',
        'playlist.publish_tooltip': 'Поделиться выбранной песней',
        'playlist.online_loading': 'Загружаю общий каталог…',
        'playlist.online_ready': 'Общий каталог: {count} песен',
        'playlist.online_empty': 'В каталоге AstraKeys пока нет одобренных песен. Для поиска композиций открой VP Sheets — кнопка ниже.',
        'playlist.online_failed': 'Не удалось загрузить каталог: {error}',
        'playlist.publish_confirm': 'Отправить «{name}»? Ноты станут видны публично в GitHub сразу после отправки. Отправляй только собственную композицию, общественное достояние или ноты, на публикацию которых у тебя есть разрешение.',
        'playlist.publish_started': 'Открыл форму GitHub. Перед отправкой заполни поле «Source» (источник композиции). После проверки администратора песня появится в общем каталоге у всех пользователей.',
        'playlist.publish_too_large': 'Эта песня не подходит для отправки через форму (лимит 5 000 символов).',
        'playlist.save_failed': 'Не удалось сохранить локальный плейлист.',
        'vp_browser.title': 'VP Sheets — общий каталог',
        'vp_browser.back': '← Назад',
        'vp_browser.reload': 'Обновить',
        'vp_browser.add': 'Добавить открытую песню',
        'vp_browser.open_external': 'В отдельном браузере',
        'vp_browser.loading': 'Загружаю VP Sheets…',
        'vp_browser.loading_progress': 'Загружаю… {value}%',
        'vp_browser.ready': 'Готово',
        'vp_browser.load_failed': 'Не удалось загрузить страницу',
        'vp_browser.renderer_crashed': 'Встроенная страница остановилась. Нажми «Обновить», чтобы восстановить её.',
        'vp_browser.navigation_timeout': 'Переход не завершился. Можно повторить «Назад» или нажать «Обновить».',
        'vp_browser.fallback_external': 'Встроенное окно не ответило — открываю VP Sheets в браузере',
        'vp_browser.capture': 'Проверяю открытую композицию…',
        'vp_browser.hint': 'Найди песню через поиск VP Sheets, открой её, затем нажми «Добавить открытую песню». Можно также выделить ноты на странице перед добавлением.',
        'vp_browser.not_found': 'Ноты не найдены',
        'vp_browser.not_found_details': 'Не удалось извлечь ноты с этой страницы. Открой композицию полностью; если ноты видны, выдели их мышью и снова нажми «Добавить открытую песню».',
        'vp_browser.import_title': 'Добавление песни в локальный плейлист',
        'vp_browser.candidate_label': 'Найденные варианты',
        'vp_browser.song_name': 'Название песни',
        'vp_browser.notes': 'Ноты',
        'vp_browser.add_to_local': 'Добавить в локальный плейлист',
        'playlist.add_tooltip': 'Добавить', 'playlist.remove_tooltip': 'Удалить',
        'playlist.rename_tooltip': 'Переименовать', 'playlist.save_tooltip': 'Сохранить',
        'playlist.load_tooltip': 'Загрузить', 'playlist.bulk_import_tooltip': 'Импортировать много песен', 'playlist.manage_recordings': 'Записи',
        'playlist.overlay': 'Оверлей', 'playlist.history': 'История',
        'playlist.hotkeys': 'Хоткеи', 'playlist.profile': 'Профиль песни',
        'converter.open': '🎼 MIDI-конвертер',
        'converter.added': 'Добавлено в плейлист: {name}',
        'player.section': 'ПРОИГРЫВАТЕЛЬ',
        'player.input_placeholder': 'Вставьте текст песни...',
        'player.start_tooltip': 'Играть (F1)', 'player.pause_tooltip': 'Пауза (F1)',
        'player.record_tooltip': 'Запись (F12)', 'player.playback_tooltip': 'Записи',
        'player.stop_playback_tooltip': 'Стоп (F9)', 'player.next_song_tooltip': 'Следующая (F8)',
        'player.next_mode_tooltip': 'Режим (F7)', 'player.btn_play': 'Играть',
        'player.btn_pause': 'Пауза', 'player.btn_record': 'Запись',
        'player.btn_stop_rec': 'Стоп', 'player.btn_playback': 'Записи',
        'player.btn_stop_playback': 'Стоп', 'player.btn_pause_playback': 'Пауза',
        'player.btn_resume_playback': 'Продолжить',
        'settings.tab_params': 'Параметры', 'settings.tab_midi': 'MIDI',
        'settings.mode_label': 'Режим', 'settings.mode1': 'Без задержек',
        'settings.mode2': 'С задержками',
        'settings.min_delay': 'Мин. задержка, мс', 'settings.max_delay': 'Макс. задержка, мс',
        'settings.game_mistakes': 'Игра с ошибками',
        'settings.game_mistakes_hint': 'Белые ноты иногда заменяются на 1–2 соседние клавиши.',
        'settings.mistake_percent': 'Вероятность промаха',
        'settings.transpose_initial': 'Начальный транспоз',
        'settings.transpose_hint': 'Текущее в игре',
        'settings.bpm': 'Темп, BPM', 'settings.bpm_hint': 'Темп работает только при игре без педали',
        'settings.speed': 'Скорость', 'settings.speed_hint': '0.5×–2.0×',
        'settings.speaker_enable': 'Звук в динамиках',
        'settings.auto_update': 'Проверять обновления',
        'settings.update_btn': 'Обновления', 'settings.pedal_btn': 'Педали',
        'audio.play_with_pedal': 'Играть с педалью',
        'player.edit_notes': 'Редактировать ноты',
        'player.notes_click_hint': 'Нажми на ноту слева, чтобы начать с неё. Текст справа можно редактировать.',
        'player.notes_count': 'Нот и аккордов: {count}',
        'player.save_notes': 'Сохранить ноты',
        'player.notes_saved': 'Изменения нот сохранены',
        'vp_browser.search_placeholder': 'Поиск в VP Sheets…',
        'vp_browser.search': 'Найти',
        'update.progress_title': 'Обновление AstraKeys',
        'update.progress_heading': 'Загружаю {version} · {edition}',
        'update.progress_downloading': 'Загрузка файла обновления…',
        'update.progress_verifying': 'Проверяю контрольную сумму и целостность файла…',
        'update.progress_paused': 'Загрузка приостановлена',
        'update.progress_cancelling': 'Отменяю загрузку…',
        'update.pause': 'Пауза',
        'update.resume': 'Продолжить',
        'settings.auto_transpose': 'Авто-транспоз',
        'settings.auto_transpose_hint': 'Подобрать транспоз под диапазон',
        'audio.auto_play': 'Играть без педали',
        'audio.warn_title': 'Звук недоступен',
        'audio.warn_text': 'Установите:\npip install sounddevice numpy',
        'midi.enable': 'MIDI-выход', 'midi.port': 'Порт', 'midi.test': 'Тест',
        'midi.no_ports': '(нет портов)', 'midi.hint': 'Установите loopMIDI',
        'midi.no_lib': 'mido не установлен', 'midi.connected': 'OK: {name}',
        'midi.error': 'Ошибка MIDI', 'midi.select_port': 'Выберите порт',
        'midi.refresh_tooltip': 'Обновить',
        'status.idle': 'Готов', 'status.playing': 'Играет', 'status.paused': 'Пауза',
        'status.recording': 'Запись', 'status.playback': 'Воспроизведение',
        'status.preview': 'Превью',
        'help.text': 'F1 пуск · F2 рестарт · F3/F4 ±25 · F6 заморозка · F7 режим · F8 песня · F9 стоп · F12 запись',
        'overlay.pin_tooltip': 'Поверх окон', 'overlay.opacity_tooltip': 'Прозрачность',
        'overlay.target_tooltip': 'Выбрать приложение, над которым показывать ноты',
        'overlay.select_title': 'Поверх какого приложения показывать ноты?',
        'overlay.select_window': 'Приложение', 'overlay.desktop': 'Свободно — поверх рабочего стола',
        'overlay.select_hint': 'Окно будет отслеживаться: заметки останутся поверх него при перемещении и изменении размера.',
        'overlay.windows_unavailable': 'Выбор окна доступен только в Windows.',
        'overlay.position': 'Положение', 'overlay.top_left': 'Сверху слева',
        'overlay.top_right': 'Сверху справа', 'overlay.bottom_left': 'Снизу слева',
        'overlay.bottom_right': 'Снизу справа',
        'overlay.close_tooltip': 'Скрыть', 'overlay.font_size': 'Размер шрифта',
        'overlay.lines': 'Строк', 'overlay.reset': 'Сбросить', 'overlay.opacity_1pct': '1%',
        'pedal.title': 'Педали', 'pedal.placeholder': 'Символ',
        'pedal.add': 'Добавить', 'pedal.remove': 'Удалить', 'pedal.reset': 'Сброс',
        'recordings.title': 'Записи', 'recordings.search': 'Поиск...',
        'recordings.sort_new': 'Новые', 'recordings.sort_old': 'Старые',
        'recordings.sort_az': 'А-Я', 'recordings.sort_za': 'Я-А',
        'recordings.sort_dur': 'Длительность', 'recordings.sort_fav': 'Избранные',
        'recordings.preview': 'Прослушать', 'recordings.favorite': 'Избранное',
        'recordings.rename': 'Переименовать', 'recordings.editor': 'Редактор',
        'recordings.delete': 'Удалить', 'recordings.export_zip': 'Экспорт ZIP',
        'recordings.import_zip': 'Импорт ZIP', 'recordings.open_folder': 'Папка',
        'recordings.clean': 'Очистить', 'recordings.confirm_delete': 'Удалить "{name}"?',
        'recordings.confirm_clean': 'Удалить {n} записей?',
        'recordings.import_ok': 'Добавлено: {n}',
        'editor.title': 'Редактор', 'editor.trim': 'Обрезка', 'editor.concat': 'Склейка',
        'editor.select': 'Выберите:', 'editor.duration': 'Длительность',
        'editor.start': 'Начало, с', 'editor.end': 'Конец, с',
        'editor.preview': 'Прослушать', 'editor.save_new': 'Сохранить как новую',
        'editor.first': 'Первая:', 'editor.second': 'Вторая:',
        'editor.gap': 'Пауза, с', 'editor.concat_btn': 'Склеить',
        'editor.notes': 'Ноты', 'editor.offset': 'Сдвиг, с',
        'editor.quantize': 'Квантовать', 'editor.quantize_btn': 'Применить',
        'editor.undo': 'Отменить', 'editor.redo': 'Вернуть',
        'editor.delete_note': 'Удалить ноту', 'editor.save_changes': 'Сохранить',
        'log.title': 'Лог', 'log.copy': 'Копировать', 'log.close': 'Закрыть',
        'update.error': 'Ошибка', 'update.latest': 'Установлена последняя версия',
        'update.asset_missing': 'Файл не найден', 'update.version_unknown': 'Неизвестная версия',
        'update.choose_title': 'Выбор обновления AstraKeys',
        'update.choose_version': 'Версия',
        'update.choose_edition': 'Редакция',
        'update.full': 'Full — полная, со встроенным VP Sheets',
        'update.lite': 'Lite — облегчённая, без встроенного браузера',
        'update.no_compatible': 'Нет релизов с подходящими файлами автообновления.',
        'update.selected_edition': 'Выбрана версия v{version}. Перед заменой файл будет проверен по SHA-256.',
        'update.downgrade': 'Установить v{selected} вместо текущей v{current}?',
        'vp_browser.lite_notice': 'В Lite встроенный браузер отключён для уменьшения размера. VP Sheets откроется во внешнем браузере. Для импорта песни скопируй ноты и используй импорт из буфера обмена.',
        'songs.name_title': 'Название', 'songs.name_label': 'Введите:',
        'songs.new_name': 'Новое имя:', 'songs.delete_title': 'Удаление',
        'songs.delete_text': 'Удалить "{name}"?', 'songs.default_name': 'Песня {n}',
        'recording.name_title': 'Имя записи', 'recording.name_label': 'Введите имя:',
        'recording.empty': 'Нет нот',
        'file.json': 'JSON (*.json)', 'file.zip': 'ZIP (*.zip)',
        'hotkeys.title': 'Горячие клавиши', 'hotkeys.action': 'Действие',
        'hotkeys.key': 'Клавиша', 'hotkeys.change': 'Изменить',
        'hotkeys.press': 'Нажмите клавишу...', 'hotkeys.reset': 'Сброс',
        'history.title': 'История воспроизведений', 'history.clear': 'Очистить',
        'history.empty': 'Пусто', 'history.played': 'Играл',
        'history.stopped_after': 'остановлено через',
        'theme_custom.title': 'Свой цвет темы', 'theme_custom.accent': 'Акцент',
        'theme_custom.bg': 'Фон', 'theme_custom.text': 'Текст',
        'theme_custom.apply': 'Применить',
        'draft.title': 'Черновик', 'draft.text': 'Найден несохранённый черновик.\nВосстановить?',
        'profile.title': 'Профиль песни', 'profile.use': 'Использовать профиль для этой песни',
        'profile.save': 'Сохранить профиль', 'profile.delete': 'Удалить профиль',
        'autotranspose.title': 'Авто-транспоз',
        'autotranspose.text': 'Диапазон песни: {lo}..{hi}\nРекомендуемый транспоз: {tr}\nПрименить?',
        'autotranspose.none': 'Нет нот для анализа',
        'playlist.bulk_file_filter': 'Коллекция AstraKeys (*.zip *.txt *.json *.mid *.midi *.kar);;ZIP (*.zip);;MIDI (*.mid *.midi *.kar);;Тексты и плейлисты (*.txt *.json);;Все файлы (*)',
        'playlist.bulk_dialog_title': 'Импорт коллекции',
        'playlist.bulk_progress_prepare': 'Подготовка коллекции…',
        'playlist.bulk_progress': 'Обрабатываю {current}/{total}: {name}',
        'recordings.empty_export': 'Пока нет записей для экспорта.',
        'help.toggle_play': 'пуск',
        'help.restart': 'перезапуск',
        'help.skip_fwd': '+25',
        'help.skip_back': '-25',
        'help.freeze': 'заморозка',
        'help.next_mode': 'режим',
        'help.next_song': 'песня',
        'help.stop': 'стоп',
        'help.record': 'запись',
        'status.auto_mode': 'БЕЗ ПЕДАЛИ',
        'status.pedal_mode': 'ПЕДАЛЬ',
        'player.frozen': '❄️ ЗАМОРОЖЕНО',
        'player.freeze_label': 'Заморозка',
        'player.freeze_tooltip': 'F6 — заморозить/продолжить. В Timed Notes останавливает таймлайн; в режиме педали позволяет сыграть текущую ноту вручную.',
        'player.timed_position': 'по времени · {total} событий',
        'settings.bpm_interval': 'с / нота',
        'playlist.bulk_added': 'Добавлено песен: {count}',

        'recordings.count': 'Показано: {shown} из {total}',
        'recordings.actions': 'Действия с записью',
        'recordings.file_actions': 'Файлы и перенос',
        'recordings.file_missing': 'Файл записи не найден. Возможно, он был перемещён или удалён.',
        'recordings.preview_failed': 'Не удалось запустить предпрослушивание.',
        'recordings.index_save_failed': 'Не удалось сохранить список записей. Изменения отменены.',
        'recordings.exported': 'Архив записей сохранён: {path}',
        'editor.key': 'Клавиша / аккорд',
        'editor.key_placeholder': 'Например: qwe',
        'editor.apply_note': 'Применить к ноте',
        'editor.note_help': 'Изменение начала перемещает нажатие и отпускание вместе, сохраняя длительность.',
        'editor.timing_tools': 'Время и ритм',
        'editor.apply_offset': 'Сдвинуть всю запись',
        'editor.save_as_new': 'Сохранить как новую',
        'editor.saved_state': 'Все изменения сохранены',
        'editor.modified': 'Есть несохранённые изменения',
        'editor.unsaved_title': 'Несохранённые изменения',
        'editor.unsaved_text': 'Сохранить изменения перед переключением на другую запись?',
        'editor.discard': 'Не сохранять',
        'editor.save_failed': 'Не удалось сохранить запись. Исходный файл оставлен без изменений.',
        'editor.saved': 'Изменения записи сохранены.',
        'editor.note_row': '{number}. {key} · {start:.3f} с · длительность {duration:.3f} с',
        'editor.note_unclosed': '{number}. {key} · {start:.3f} с · без пары отпускания',
        'editor.note_unpaired_release': '{number}. {key} · отпускание {start:.3f} с · без нажатия',
        'editor.notes_count_detail': 'Нот: {notes} · событий: {events} · длительность: {duration:.2f} с',
        'editor.duration_seconds': '{duration:.3f} с',
        'editor.note_unclosed_short': 'Не найдено отпускание',
        'editor.page_previous': '← Предыдущие ноты',
        'editor.page_next': 'Следующие ноты →',
        'editor.page_label': 'Страница {page}/{pages} · ноты {first}–{last} из {total}',
        'bug.report': 'Сообщить об ошибке',
        'bug.title': 'Сообщить об ошибке или предложить улучшение',
        'bug.type': 'Тип обращения',
        'bug.type_bug': 'Ошибка',
        'bug.type_crash': 'Вылет или зависание',
        'bug.type_other': 'Предложение',
        'bug.summary': 'Короткий заголовок',
        'bug.summary_placeholder': 'Например: редактор не сохраняет изменения',
        'bug.details': 'Что произошло и как повторить?',
        'bug.details_placeholder': 'Шаги, чтобы повторить проблему. Что ожидалось и что произошло?',
        'bug.include_diagnostics': 'Добавить версию приложения и сведения о системе',
        'bug.privacy': 'Обращение будет публичным. Проверьте текст перед отправкой. Выбранный журнал будет приложен как текст после проверки и скрытия возможных секретов.',
        'bug.open_github': 'Открыть форму GitHub',
        'bug.link_copied': 'Не удалось открыть браузер. Ссылка скопирована в буфер обмена.',
        'bug.attach_log': 'Прикрепить журнал (.log / .txt)',
        'bug.remove_log': 'Убрать журнал',
        'bug.no_log': 'Журнал не выбран',
        'bug.log_selected': 'Выбран безопасный текстовый журнал: {name}',
        'bug.log_filter': 'Текстовые журналы (*.log *.txt)',
        'bug.log_invalid': 'Файл не прошёл проверку безопасности: {reason}',
        'bug.log_preview': 'Предпросмотр журнала после скрытия секретов',
        'bug.summary_required': 'Добавьте заголовок и описание проблемы (не менее 10 символов).',
        'bug.type_bug_title': '[Ошибка] {summary}',
        'bug.type_crash_title': '[Вылет] {summary}',
        'bug.type_other_title': '[Предложение] {summary}',

    },
    'en': {
        'app.title': 'AstraKeys', 'app.about_title': 'About',
        'app.about_text': ('AstraKeys v{version} · {flavor}\nAuthor: SMisha2\n\nPiano for Roblox.'),
        'ui.ok': 'OK', 'ui.cancel': 'Cancel', 'ui.close': 'Close',
        'ui.yes': 'Yes', 'ui.no': 'No', 'ui.add': 'Add', 'ui.remove': 'Remove',
        'ui.save': 'Save', 'ui.load': 'Load', 'ui.import': 'Import',
        'ui.export': 'Export', 'ui.reset': 'Reset', 'ui.refresh': 'Refresh',
        'ui.error': 'Error', 'ui.warning': 'Warning', 'ui.info': 'Info',
        'ui.done': 'Done', 'ui.confirm': 'Confirm',
        'theme.gold': 'Gold', 'theme.sand': 'Sand', 'theme.blue': 'Blue',
        'theme.purple': 'Purple', 'theme.green': 'Green', 'theme.pink': 'Pink',
        'theme.red': 'Red', 'theme.cyan': 'Cyan', 'theme.orange': 'Orange',
        'theme.mono': 'Mono',
        'titlebar.about_tooltip': 'About', 'titlebar.theme_tooltip': 'Theme',
        'titlebar.log_tooltip': 'Log', 'titlebar.lang_tooltip': 'Language',
        'titlebar.custom_theme': 'Custom color',
        'playlist.section': 'LOCAL PLAYLIST',
        'playlist.local_tab': 'Local',
        'playlist.local_search_placeholder': 'Search song titles…',
        'playlist.local_count': 'Showing {shown} of {total}',
        'playlist.action_add': 'Add', 'playlist.action_remove': 'Remove',
        'playlist.action_rename': 'Rename', 'playlist.action_save': 'Export',
        'playlist.action_load': 'Open', 'playlist.action_bulk': 'Import',
        'playlist.shared_tab': 'Shared catalogue',
        'playlist.shared_intro': 'AstraKeys community catalogue with reviewed songs. You can submit your own arrangements for review. VP Sheets opens separately.',
        'playlist.shared_search_placeholder': 'Enter your search…',
        'playlist.search_title': 'Title',
        'playlist.search_trello': 'Trello board',
        'playlist.search_label': 'Label',
        'playlist.shared_name_placeholder': 'Song title for clipboard import',
        'playlist.open_shared': 'Search VP Sheets',
        'playlist.add_shared_selected': 'Add selected to local',
        'playlist.import_clipboard': 'Add notes from clipboard',
        'playlist.shared_api_note': 'Double-click a catalogue song to add it to your local playlist. To share your own arrangement, select it in the Local tab and click the cloud icon. Submissions are reviewed before publication.',
        'playlist.shared_count': 'Songs in catalogue: {total} · Shown: {shown}',
        'playlist.shared_open_error': 'Could not open VP Sheets in your browser.',
        'playlist.shared_query_copied': 'Search query copied. Paste it into the website search field.',
        'playlist.already_local': 'This song is already in your local playlist.',
        'playlist.select_shared_song': 'Select a song in the built-in catalogue first.',
        'playlist.clipboard_empty': 'The clipboard is empty. Copy notes on VP Sheets and try again.',
        'playlist.added_to_local': 'Added to local playlist: {name}',
        'playlist.refresh_online': 'Refresh shared catalogue',
        'playlist.publish_tooltip': 'Share the selected song',
        'playlist.online_loading': 'Loading shared catalogue…',
        'playlist.online_ready': 'Shared catalogue: {count} songs',
        'playlist.online_empty': 'There are no approved AstraKeys community songs yet. Use the VP Sheets button below to browse songs.',
        'playlist.online_failed': 'Could not load catalogue: {error}',
        'playlist.publish_confirm': 'Submit “{name}”? Its notes will be visible in a public GitHub issue immediately. Only submit your own arrangement, public-domain material, or notes you have permission to publish.',
        'playlist.publish_started': 'Opened the GitHub submission form. Fill in the Source field before submitting. After maintainer review, the song will appear in the shared catalogue for everyone.',
        'playlist.publish_too_large': 'This song is too large for the in-app submission form (5,000-character limit).',
        'playlist.save_failed': 'Could not save the local playlist.',
        'vp_browser.title': 'VP Sheets — shared catalogue',
        'vp_browser.back': '← Back',
        'vp_browser.reload': 'Reload',
        'vp_browser.add': 'Add current sheet',
        'vp_browser.open_external': 'Open in browser',
        'vp_browser.loading': 'Loading VP Sheets…',
        'vp_browser.loading_progress': 'Loading… {value}%',
        'vp_browser.ready': 'Ready',
        'vp_browser.load_failed': 'Could not load the page',
        'vp_browser.renderer_crashed': 'The embedded page stopped. Press Reload to recover it.',
        'vp_browser.navigation_timeout': 'Navigation did not finish. Try Back again or press Reload.',
        'vp_browser.fallback_external': 'Embedded view did not respond — opening VP Sheets in your browser',
        'vp_browser.capture': 'Reading the open sheet…',
        'vp_browser.hint': 'Search VP Sheets, open a song, then click “Add current sheet”. You can also select the notes on the page before importing.',
        'vp_browser.not_found': 'No notes found',
        'vp_browser.not_found_details': 'Could not extract notes from this page. Open the full sheet; if the notes are visible, select them with the mouse and click “Add current sheet” again.',
        'vp_browser.import_title': 'Add song to local playlist',
        'vp_browser.candidate_label': 'Detected options',
        'vp_browser.song_name': 'Song title',
        'vp_browser.notes': 'Notes',
        'vp_browser.add_to_local': 'Add to local playlist',
        'playlist.add_tooltip': 'Add', 'playlist.remove_tooltip': 'Remove',
        'playlist.rename_tooltip': 'Rename',
        'playlist.save_tooltip': 'Save', 'playlist.load_tooltip': 'Load',
        'playlist.bulk_import_tooltip': 'Bulk import songs',
        'playlist.manage_recordings': 'Recordings', 'playlist.overlay': 'Overlay',
        'playlist.history': 'History', 'playlist.hotkeys': 'Hotkeys',
        'playlist.profile': 'Profile',
        'converter.open': '🎼 MIDI Converter',
        'converter.added': 'Added to playlist: {name}',
        'player.section': 'PLAYER', 'player.input_placeholder': 'Paste song text...',
        'player.start_tooltip': 'Play (F1)', 'player.pause_tooltip': 'Pause (F1)',
        'player.record_tooltip': 'Record (F12)', 'player.playback_tooltip': 'Recordings',
        'player.stop_playback_tooltip': 'Stop (F9)', 'player.next_song_tooltip': 'Next (F8)',
        'player.next_mode_tooltip': 'Mode (F7)', 'player.btn_play': 'Play',
        'player.btn_pause': 'Pause', 'player.btn_record': 'Record',
        'player.btn_stop_rec': 'Stop', 'player.btn_playback': 'Records',
        'player.btn_stop_playback': 'Stop', 'player.btn_pause_playback': 'Pause',
        'player.btn_resume_playback': 'Resume',
        'settings.tab_params': 'Settings', 'settings.tab_midi': 'MIDI',
        'settings.mode_label': 'Mode', 'settings.mode1': 'No delays',
        'settings.mode2': 'With delays',
        'settings.min_delay': 'Min delay, ms', 'settings.max_delay': 'Max delay, ms',
        'settings.game_mistakes': 'Play with mistakes',
        'settings.game_mistakes_hint': 'White notes may be replaced by 1–2 neighbouring keys.',
        'settings.mistake_percent': 'Mistake chance',
        'settings.transpose_initial': 'Initial transpose',
        'settings.transpose_hint': 'Current in-game',
        'settings.bpm': 'Tempo, BPM', 'settings.bpm_hint': 'Tempo applies only when playing without the pedal',
        'settings.speed': 'Speed', 'settings.speed_hint': '0.5x-2.0x',
        'settings.speaker_enable': 'Speaker audio',
        'settings.auto_update': 'Check updates',
        'settings.update_btn': 'Updates', 'settings.pedal_btn': 'Pedals',
        'audio.play_with_pedal': 'Play with pedal',
        'player.edit_notes': 'Edit notes',
        'player.notes_click_hint': 'Click a note on the left to start there. Edit the text on the right.',
        'player.notes_count': 'Notes and chords: {count}',
        'player.save_notes': 'Save notes',
        'player.notes_saved': 'Note changes saved',
        'vp_browser.search_placeholder': 'Search VP Sheets…',
        'vp_browser.search': 'Search',
        'update.progress_title': 'AstraKeys update',
        'update.progress_heading': 'Downloading {version} · {edition}',
        'update.progress_downloading': 'Downloading update file…',
        'update.progress_verifying': 'Verifying checksum and file integrity…',
        'update.progress_paused': 'Download paused',
        'update.progress_cancelling': 'Cancelling download…',
        'update.pause': 'Pause',
        'update.resume': 'Resume',
        'settings.auto_transpose': 'Auto-transpose',
        'settings.auto_transpose_hint': 'Fit to range',
        'audio.auto_play': 'Play without pedal',
        'audio.warn_title': 'Audio unavailable',
        'audio.warn_text': 'Install:\npip install sounddevice numpy',
        'midi.enable': 'MIDI output', 'midi.port': 'Port', 'midi.test': 'Test',
        'midi.no_ports': '(no ports)', 'midi.hint': 'Install loopMIDI',
        'midi.no_lib': 'mido not installed', 'midi.connected': 'OK: {name}',
        'midi.error': 'MIDI error', 'midi.select_port': 'Select port',
        'midi.refresh_tooltip': 'Refresh',
        'status.idle': 'Ready', 'status.playing': 'Playing', 'status.paused': 'Paused',
        'status.recording': 'Recording', 'status.playback': 'Playback',
        'status.preview': 'Preview',
        'help.text': 'F1 play · F2 restart · F3/F4 ±25 · F6 freeze · F7 mode · F8 song · F9 stop · F12 record',
        'overlay.pin_tooltip': 'Pin', 'overlay.opacity_tooltip': 'Opacity',
        'overlay.target_tooltip': 'Choose the app window for the notes overlay',
        'overlay.select_title': 'Choose which app should appear behind the notes?',
        'overlay.select_window': 'Application', 'overlay.desktop': 'Free — over the desktop',
        'overlay.select_hint': 'The overlay follows this window when it moves or changes size.',
        'overlay.windows_unavailable': 'Window selection is available on Windows only.',
        'overlay.position': 'Position', 'overlay.top_left': 'Top left',
        'overlay.top_right': 'Top right', 'overlay.bottom_left': 'Bottom left',
        'overlay.bottom_right': 'Bottom right',
        'overlay.close_tooltip': 'Hide', 'overlay.font_size': 'Font size',
        'overlay.lines': 'Lines', 'overlay.reset': 'Reset', 'overlay.opacity_1pct': '1%',
        'pedal.title': 'Pedals', 'pedal.placeholder': 'Char',
        'pedal.add': 'Add', 'pedal.remove': 'Remove', 'pedal.reset': 'Reset',
        'recordings.title': 'Recordings', 'recordings.search': 'Search...',
        'recordings.sort_new': 'Newest', 'recordings.sort_old': 'Oldest',
        'recordings.sort_az': 'A-Z', 'recordings.sort_za': 'Z-A',
        'recordings.sort_dur': 'Duration', 'recordings.sort_fav': 'Favorites',
        'recordings.preview': 'Preview', 'recordings.favorite': 'Favorite',
        'recordings.rename': 'Rename', 'recordings.editor': 'Editor',
        'recordings.delete': 'Delete', 'recordings.export_zip': 'Export ZIP',
        'recordings.import_zip': 'Import ZIP', 'recordings.open_folder': 'Folder',
        'recordings.clean': 'Clean', 'recordings.confirm_delete': 'Delete "{name}"?',
        'recordings.confirm_clean': 'Delete {n} recordings?',
        'recordings.import_ok': 'Added: {n}',
        'editor.title': 'Editor', 'editor.trim': 'Trim', 'editor.concat': 'Concat',
        'editor.select': 'Select:', 'editor.duration': 'Duration',
        'editor.start': 'Start, s', 'editor.end': 'End, s',
        'editor.preview': 'Preview', 'editor.save_new': 'Save as new',
        'editor.first': 'First:', 'editor.second': 'Second:',
        'editor.gap': 'Gap, s', 'editor.concat_btn': 'Concat',
        'editor.notes': 'Notes', 'editor.offset': 'Offset, s',
        'editor.quantize': 'Quantize', 'editor.quantize_btn': 'Apply',
        'editor.undo': 'Undo', 'editor.redo': 'Redo',
        'editor.delete_note': 'Delete note', 'editor.save_changes': 'Save',
        'log.title': 'Log', 'log.copy': 'Copy', 'log.close': 'Close',
        'update.error': 'Error', 'update.latest': 'The latest version is installed',
        'update.asset_missing': 'Asset missing', 'update.version_unknown': 'Unknown version',
        'update.choose_title': 'Choose AstraKeys update',
        'update.choose_version': 'Version',
        'update.choose_edition': 'Edition',
        'update.full': 'Full — includes the built-in VP Sheets browser',
        'update.lite': 'Lite — smaller build without the embedded browser',
        'update.no_compatible': 'No releases with compatible auto-update files were found.',
        'update.selected_edition': 'Selected v{version}. The downloaded file will be verified with SHA-256 before replacement.',
        'update.downgrade': 'Install v{selected} instead of the current v{current}?',
        'vp_browser.lite_notice': 'The embedded browser is disabled in Lite to keep the download smaller. VP Sheets will open in your default browser. Copy the notes there and use Import from clipboard in AstraKeys.',
        'songs.name_title': 'Name', 'songs.name_label': 'Enter:',
        'songs.new_name': 'New name:', 'songs.delete_title': 'Delete',
        'songs.delete_text': 'Delete "{name}"?', 'songs.default_name': 'Song {n}',
        'recording.name_title': 'Recording name', 'recording.name_label': 'Enter name:',
        'recording.empty': 'No notes',
        'file.json': 'JSON (*.json)', 'file.zip': 'ZIP (*.zip)',
        'hotkeys.title': 'Hotkeys', 'hotkeys.action': 'Action',
        'hotkeys.key': 'Key', 'hotkeys.change': 'Change',
        'hotkeys.press': 'Press a key...', 'hotkeys.reset': 'Reset',
        'history.title': 'Play history', 'history.clear': 'Clear',
        'history.empty': 'Empty', 'history.played': 'Played',
        'history.stopped_after': 'stopped after',
        'theme_custom.title': 'Custom theme color', 'theme_custom.accent': 'Accent',
        'theme_custom.bg': 'Background', 'theme_custom.text': 'Text',
        'theme_custom.apply': 'Apply',
        'draft.title': 'Draft', 'draft.text': 'Unsent draft found.\nRestore?',
        'profile.title': 'Song profile', 'profile.use': 'Use profile for this song',
        'profile.save': 'Save profile', 'profile.delete': 'Delete profile',
        'autotranspose.title': 'Auto-transpose',
        'autotranspose.text': 'Song range: {lo}..{hi}\nSuggested transpose: {tr}\nApply?',
        'autotranspose.none': 'No notes to analyze',
        'playlist.bulk_file_filter': 'AstraKeys collections (*.zip *.txt *.json *.mid *.midi *.kar);;ZIP (*.zip);;MIDI (*.mid *.midi *.kar);;Text and playlists (*.txt *.json);;All files (*)',
        'playlist.bulk_dialog_title': 'Import collection',
        'playlist.bulk_progress_prepare': 'Preparing collection…',
        'playlist.bulk_progress': 'Processing {current}/{total}: {name}',
        'recordings.empty_export': 'There are no recordings to export yet.',
        'help.toggle_play': 'play',
        'help.restart': 'restart',
        'help.skip_fwd': '+25',
        'help.skip_back': '-25',
        'help.freeze': 'freeze',
        'help.next_mode': 'mode',
        'help.next_song': 'song',
        'help.stop': 'stop',
        'help.record': 'record',
        'status.auto_mode': 'NO PEDAL',
        'status.pedal_mode': 'PEDAL',
        'player.frozen': '❄️ FROZEN',
        'player.freeze_label': 'Freeze',
        'player.freeze_tooltip': 'F6 — freeze/resume. In Timed Notes it pauses the timeline; in pedal mode it lets you play the current note manually.',
        'player.timed_position': 'timed · {total} events',
        'settings.bpm_interval': 's / note',
        'playlist.bulk_added': 'Songs added: {count}',
'recordings.count': 'Showing {shown} of {total}',
 'recordings.actions': 'Recording actions',
 'recordings.file_actions': 'Files and transfer',
        'recordings.file_missing': 'The recording file could not be found. It may have been moved or deleted.',
        'recordings.preview_failed': 'Could not start the recording preview.',
        'recordings.index_save_failed': 'Could not save the recordings list. Changes were rolled back.',
        'recordings.exported': 'Recordings archive saved: {path}',
        'editor.key': 'Key / chord',
        'editor.key_placeholder': 'For example: qwe',
        'editor.apply_note': 'Apply to note',
        'editor.note_help': 'Changing the start moves the press and release together and preserves the note duration.',
        'editor.timing_tools': 'Timing and rhythm',
        'editor.apply_offset': 'Shift the whole recording',
        'editor.save_as_new': 'Save as new',
        'editor.saved_state': 'All changes are saved',
        'editor.modified': 'Unsaved changes',
        'editor.unsaved_title': 'Unsaved changes',
        'editor.unsaved_text': 'Save your changes before switching to another recording?',
        'editor.discard': 'Discard',
        'editor.save_failed': 'Could not save the recording. The original file was kept unchanged.',
        'editor.saved': 'Recording changes saved.',
        'editor.note_row': '{number}. {key} · {start:.3f} s · duration {duration:.3f} s',
        'editor.note_unclosed': '{number}. {key} · {start:.3f} s · release event missing',
        'editor.note_unpaired_release': '{number}. {key} · release at {start:.3f} s · press event missing',
        'editor.notes_count_detail': 'Notes: {notes} · events: {events} · duration: {duration:.2f} s',
        'editor.duration_seconds': '{duration:.3f} s',
        'editor.note_unclosed_short': 'Release event missing',
        'editor.page_previous': '← Previous notes',
        'editor.page_next': 'Next notes →',
        'editor.page_label': 'Page {page}/{pages} · notes {first}–{last} of {total}',
        'bug.report': 'Report a bug',
        'bug.title': 'Report a bug or suggest an improvement',
        'bug.type': 'Report type',
        'bug.type_bug': 'Bug',
        'bug.type_crash': 'Crash or freeze',
        'bug.type_other': 'Suggestion',
        'bug.summary': 'Short title',
        'bug.summary_placeholder': 'For example: the editor does not save changes',
        'bug.details': 'What happened and how can it be reproduced?',
        'bug.details_placeholder': 'Steps to reproduce. What did you expect, and what happened?',
        'bug.include_diagnostics': 'Include app version and basic system information',
        'bug.privacy': 'Your report will be public. Review it before submitting. A selected log is included as text only after content validation and secret redaction.',
        'bug.open_github': 'Open GitHub form',
        'bug.link_copied': 'Could not open the browser. The link was copied to the clipboard.',
        'bug.attach_log': 'Attach log (.log / .txt)',
        'bug.remove_log': 'Remove log',
        'bug.no_log': 'No log selected',
        'bug.log_selected': 'Safe text log selected: {name}',
        'bug.log_filter': 'Text logs (*.log *.txt)',
        'bug.log_invalid': 'The file did not pass the safety check: {reason}',
        'bug.log_preview': 'Preview of the log after secret redaction',
        'bug.summary_required': 'Add a title and a description of at least 10 characters.',
        'bug.type_bug_title': '[Bug] {summary}',
        'bug.type_crash_title': '[Crash] {summary}',
        'bug.type_other_title': '[Suggestion] {summary}',
    },


}

SUPPORTED_LANGS = ['ru', 'en']
LANG_LABELS = {'ru': 'Русский', 'en': 'English'}


class Translator:
    def __init__(self):
        self.lang = 'ru'
        self.load()

    def load(self):
        try:
            if os.path.exists(SETTINGS_FILE):
                with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
                    self.lang = json.load(f).get('lang', 'ru')
        except Exception:
            pass
        if self.lang not in SUPPORTED_LANGS:
            self.lang = 'ru'

    def save(self):
        try:
            s = {}
            if os.path.exists(SETTINGS_FILE):
                try:
                    with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
                        s = json.load(f)
                except Exception:
                    s = {}
            s['lang'] = self.lang
            atomic_write_json(SETTINGS_FILE, s)
        except Exception as e:
            logger.error(f"save lang: {e}")

    def set_lang(self, lang):
        if lang in SUPPORTED_LANGS:
            self.lang = lang
            self.save()

    def tr(self, key):
        d = LANGUAGES.get(self.lang, LANGUAGES['ru'])
        return d.get(key, LANGUAGES['ru'].get(key, key))


tr_obj = Translator()


def tr(key, **kw):
    s = tr_obj.tr(key)
    if kw:
        try:
            return s.format(**kw)
        except Exception:
            return s
    return s


# ═══════════════════════════════════════════════════════════════════
#                            HELPERS
# ═══════════════════════════════════════════════════════════════════

DEFAULT_PEDAL_KEYS = {"-", "=", "[", "]"}
def _to_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ('1', 'true', 'yes', 'on', 'y', 'да')
    if isinstance(v, (int, float)):
        return bool(v)
    return default


def find_roblox_window():
    if not win32gui:
        return None
    try:
        found = None
        def cb(hwnd, _):
            nonlocal found
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd).lower()
                if "roblox" in title and "studio" not in title and found is None:
                    found = hwnd
            except Exception:
                pass
        win32gui.EnumWindows(cb, None)
        return found
    except Exception:
        return None

def activate_roblox_window():
    if os.name != "nt":
        return activate_roblox_application()
    hwnd = find_roblox_window()
    if hwnd:
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception:
            pass
    return False


def _wait_for_update_resume(pause_event=None, cancel_event=None):
    """Wait for an updater pause to clear; return False when cancelled."""
    while pause_event is not None and not pause_event.is_set():
        if cancel_event is not None and cancel_event.is_set():
            return False
        time.sleep(0.1)
    return cancel_event is None or not cancel_event.is_set()


def download_asset_to_file(
    url,
    dest,
    progress_callback=None,
    chunk_size=65536,
    max_retries=3,
    pause_event=None,
    cancel_event=None,
    expected_size=None,
):
    """Download one release asset with strict byte limits and cleanup."""
    try:
        expected_size = int(expected_size) if expected_size is not None else None
    except (TypeError, ValueError):
        return False, "Invalid expected update size."
    if expected_size is not None and not 0 < expected_size <= MAX_UPDATE_ASSET_BYTES:
        return False, "Update size is outside the allowed limit."

    byte_limit = expected_size or MAX_UPDATE_ASSET_BYTES

    def remove_partial():
        try:
            os.remove(dest)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove partial update file: %s", dest)

    for attempt in range(max_retries):
        try:
            if not _wait_for_update_resume(pause_event, cancel_event):
                remove_partial()
                return False, "__cancelled__"
            with requests.get(url, stream=True, timeout=30) as response:
                response.raise_for_status()
                raw_length = response.headers.get("content-length")
                try:
                    declared_size = int(raw_length) if raw_length else None
                except (TypeError, ValueError) as exc:
                    raise RuntimeError("The update server returned an invalid Content-Length.") from exc

                if declared_size is not None and declared_size <= 0:
                    raise RuntimeError("The update server returned an invalid Content-Length.")
                if expected_size is not None and declared_size is not None:
                    if declared_size != expected_size:
                        raise RuntimeError(
                            f"Update size mismatch: server declared {declared_size} "
                            f"bytes, release metadata declares {expected_size}."
                        )
                total = expected_size or declared_size
                written = 0
                cancelled = False
                with open(dest, "wb") as target:
                    for chunk in response.iter_content(chunk_size):
                        if not _wait_for_update_resume(pause_event, cancel_event):
                            cancelled = True
                            break
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > byte_limit:
                            raise RuntimeError("The downloaded update exceeds its allowed size.")
                        target.write(chunk)
                        if progress_callback and total:
                            progress_callback(min(100, int(written * 100 // total)))

                if cancelled or (
                    cancel_event is not None and cancel_event.is_set()
                ):
                    remove_partial()
                    return False, "__cancelled__"

                if expected_size is not None and written != expected_size:
                    size_error = (
                        f"Downloaded {written} bytes, expected {expected_size}."
                    )
                elif declared_size is not None and written != declared_size:
                    size_error = (
                        f"Downloaded {written} bytes, server declared {declared_size}."
                    )
                else:
                    size_error = None

                if size_error is None:
                    if progress_callback:
                        progress_callback(100)
                    return True, None

                if attempt < max_retries - 1:
                    remove_partial()
                    time.sleep(1)
                    continue
                remove_partial()
                return False, size_error
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                remove_partial()
                return False, "__cancelled__"
            if attempt < max_retries - 1:
                remove_partial()
                time.sleep(2)
            else:
                remove_partial()
                return False, str(exc)
    remove_partial()
    return False, "Retries exceeded"


def sha256_file(path, pause_event=None, cancel_event=None):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            if not _wait_for_update_resume(pause_event, cancel_event):
                raise RuntimeError("__cancelled__")
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def perform_replacement_and_restart(new_file, target_name, is_frozen):
    if not (is_frozen or sys.argv[0].lower().endswith(".exe")):
        raise RuntimeError("Self-update is supported only in packaged EXE builds")

    current_path = os.path.abspath(sys.argv[0])
    install_dir = os.path.dirname(current_path)
    current = os.path.basename(current_path)
    new_file_path = os.path.abspath(new_file)
    if os.path.normcase(os.path.dirname(new_file_path)) != os.path.normcase(install_dir):
        raise RuntimeError("Update file must be in the application directory")

    backup = current + ".bak"
    new_name = os.path.basename(new_file_path)
    bat_path = os.path.join(install_dir, "update.bat")
    bat = f"""@echo off
setlocal
cd /d "%~dp0"
:wait_for_exit
tasklist /fi "IMAGENAME eq {current}" 2>nul | findstr /i /c:"{current}" >nul && (
  timeout /t 1 /nobreak >nul
  goto wait_for_exit
)
if exist "{backup}" del /f /q "{backup}" >nul 2>&1
if exist "{current}" move /y "{current}" "{backup}" >nul 2>&1
if exist "{new_name}" move /y "{new_name}" "{target_name}" >nul 2>&1
if exist "{target_name}" (
  start "" "{target_name}"
  del /f /q "{backup}" >nul 2>&1
) else (
  if exist "{backup}" (
    move /y "{backup}" "{current}" >nul 2>&1
    start "" "{current}"
  )
)
del /f /q "%~f0" >nul 2>&1
exit
"""
    with open(bat_path, "w", encoding="utf-8") as output:
        output.write(bat)
    try:
        os.startfile(bat_path)
    except Exception:
        os.system(f'start "" "{bat_path}"')
    sys.exit(0)


def version_tuple(v):
    try:
        return tuple(map(int, v.split(".")))
    except Exception:
        return (0, 0, 0)


# ─── AUTO TRANSPOSE ───
def load_draft():
    try:
        if os.path.exists(DRAFT_FILE):
            with open(DRAFT_FILE, "r", encoding="utf-8") as f:
                return f.read()
    except Exception:
        pass
    return ""


def save_draft(text):
    try:
        if text and text.strip():
            with open(DRAFT_FILE, "w", encoding="utf-8") as f:
                f.write(text)
        else:
            if os.path.exists(DRAFT_FILE):
                os.remove(DRAFT_FILE)
    except Exception as e:
        logger.error(f"save_draft: {e}")


# ─── PLAYLIST BACKUPS ───
def backup_playlist():
    try:
        if not os.path.exists(PLAYLIST_FILE):
            return
        os.makedirs(BACKUP_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dst = os.path.join(BACKUP_DIR, f"playlist_{ts}.json")
        shutil.copy2(PLAYLIST_FILE, dst)
        files = sorted(os.listdir(BACKUP_DIR))
        files = [f for f in files if f.startswith("playlist_")]
        for f in files[:-20]:
            try:
                os.remove(os.path.join(BACKUP_DIR, f))
            except Exception:
                pass
    except Exception as e:
        logger.error(f"backup_playlist: {e}")


# ─── HISTORY ───
def load_history():
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
    except Exception:
        pass
    return []


def save_history(hist):
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(hist[-500:], f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"save_history: {e}")


# ─── SONG PROFILES ───
def load_profiles():
    try:
        if os.path.exists(SONG_PROFILES_FILE):
            with open(SONG_PROFILES_FILE, "r", encoding="utf-8") as f:
                profiles = json.load(f)
            changed = False
            if isinstance(profiles, dict):
                for profile in profiles.values():
                    if isinstance(profile, dict) and "transpose" in profile:
                        profile.pop("transpose", None)
                        changed = True
                if changed:
                    save_profiles(profiles)
                return profiles
    except Exception as exc:
        logger.warning("Could not load song profiles: %s", exc)
    return {}


def save_profiles(p):
    try:
        with open(SONG_PROFILES_FILE, "w", encoding="utf-8") as f:
            json.dump(p, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"save_profiles: {e}")


# ═══════════════════════════════════════════════════════════════════
#                         ANIMATED BUTTONS
# ═══════════════════════════════════════════════════════════════════

class HoverButton(QtWidgets.QPushButton):
    _HOVER_OPACITY = 0.82
    _DURATION = 140

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._hover_effect = QtWidgets.QGraphicsOpacityEffect(self)
        self._hover_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._hover_effect)
        self._hover_anim = QtCore.QPropertyAnimation(self._hover_effect, b"opacity")
        self._hover_anim.setDuration(self._DURATION)
        self._hover_anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

    def _animate_opacity(self, target):
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_effect.opacity())
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def enterEvent(self, event):
        self._animate_opacity(self._HOVER_OPACITY)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_opacity(1.0)
        super().leaveEvent(event)
# ═══════════════════════════════════════════════════════════════════
#                         AUDIO PLAYER
# ═══════════════════════════════════════════════════════════════════

class AudioNotePlayer:
    SAMPLE_RATE = 44100
    BLOCK_SIZE = 256
    MAX_VOICES = 32

    def __init__(self, volume=0.7):
        self.ok = HAS_AUDIO
        self.sample_rate = self.SAMPLE_RATE
        self.volume = max(0.0, min(1.0, volume))
        self._voices_lock = threading.Lock()
        self._voices = {}
        self._frame = 0
        self._stream = None
        self._stream_lock = threading.Lock()

    def _ensure_stream(self):
        if not self.ok:
            return False
        if self._stream is not None:
            return True
        with self._stream_lock:
            if self._stream is not None:
                return True
            try:
                self._stream = sd.OutputStream(
                    samplerate=self.sample_rate, channels=2, dtype="float32",
                    blocksize=self.BLOCK_SIZE, callback=self._callback)
                self._stream.start()
                return True
            except Exception as e:
                logger.error(f"Audio stream init failed: {e}")
                self.ok = False
                return False

    def set_volume(self, volume):
        self.volume = max(0.0, min(1.0, float(volume)))

    def note_on(self, note, velocity=100):
        if not self.ok or note is None:
            return
        try:
            note = int(note)
        except Exception:
            return
        if not self._ensure_stream():
            return
        freq = 440.0 * (2.0 ** ((note - 69) / 12.0))
        vel = max(0.0, min(127.0, float(velocity))) / 127.0
        with self._voices_lock:
            if len(self._voices) >= self.MAX_VOICES and note not in self._voices:
                oldest = min(self._voices.items(),
                                key=lambda kv: kv[1]["start_frame"])[0]
                self._voices.pop(oldest, None)
            self._voices[note] = {"freq": freq, "start_frame": self._frame,
                                    "release_frame": None, "velocity": vel}

    def note_off(self, note):
        if not self.ok or note is None:
            return
        try:
            note = int(note)
        except Exception:
            return
        with self._voices_lock:
            v = self._voices.get(note)
            if v and v["release_frame"] is None:
                v["release_frame"] = self._frame

    def all_notes_off(self):
        if not self.ok:
            return
        with self._voices_lock:
            for v in self._voices.values():
                if v["release_frame"] is None:
                    v["release_frame"] = self._frame

    def close(self):
        try:
            if self._stream:
                self._stream.stop()
                self._stream.close()
                self._stream = None
        except Exception:
            pass

    def _callback(self, outdata, frames, time_info, status):
        try:
            if not self.ok or np is None:
                outdata.fill(0.0)
                return
            with self._voices_lock:
                current_frame = self._frame
                voices_snapshot = dict(self._voices)
            stereo, remove_notes = synthesize_audio_block(
                voices_snapshot, current_frame, frames, self.sample_rate, self.volume, np
            )
            with self._voices_lock:
                for note in remove_notes:
                    self._voices.pop(note, None)
                self._frame += frames
            if stereo is None:
                outdata.fill(0.0)
            else:
                outdata[:, :] = stereo
        except Exception as e:
            logger.error(f"Audio callback error: {e}")
            try:
                outdata.fill(0.0)
            except Exception:
                pass


# ═══════════════════════════════════════════════════════════════════
#                          OVERLAY WINDOW
# ═══════════════════════════════════════════════════════════════════

class NoteOverlayWindow(QtWidgets.QWidget):
    def __init__(self, bot=None, parent_gui=None):
        # Keep the overlay as an independent top-level window so it remains
        # visible over the selected app even when the main AstraKeys window is minimised.
        super().__init__(None)
        self.bot = bot
        self.parent_gui = parent_gui
        self.setWindowFlags(QtCore.Qt.WindowType.WindowStaysOnTopHint |
                            QtCore.Qt.WindowType.FramelessWindowHint |
                            QtCore.Qt.WindowType.Tool)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.opacity = 0.92
        self.font_size = 18
        self.lines = 4
        self.chars_per_line = 50
        self.bg_color = "#0a0a0a"
        self.text_color = "#ffd86a"
        self.highlight_bg = "rgba(255,216,106,0.35)"
        self.accent_color = "#d4af37"
        self.target_hwnd = None
        self.target_title = ""
        self.target_anchor = "top-right"
        self.user_hidden = False
        self._target_was_available = False
        self.dragging = False
        self.drag_pos = None
        self.init_ui()
        self.load_settings()
        self._apply_theme_from_current()
        self.apply_settings()
        screen = QtWidgets.QApplication.primaryScreen().geometry()
        self.resize(520, 240)
        self.move(screen.width() // 2 - self.width() // 2,
                    screen.height() - self.height() - 80)
        self.update_timer = QtCore.QTimer()
        self.update_timer.timeout.connect(self._perform_update)
        self.update_timer.timeout.connect(self._track_target_window)
        self.update_timer.start(150)
        self.pending_update = None
        self.setWindowOpacity(0.0)

    def init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)
        top_bar = QtWidgets.QWidget()
        top_bar.setStyleSheet("background: transparent;")
        tbl = QtWidgets.QHBoxLayout(top_bar)
        tbl.setContentsMargins(0, 0, 0, 0)
        self.song_title = QtWidgets.QLabel("AstraKeys")
        tbl.addWidget(self.song_title)
        self.progress_label = QtWidgets.QLabel("0%")
        self.progress_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        tbl.addWidget(self.progress_label, 1)
        self.target_btn = self._btn("▣", 'overlay.target_tooltip')
        self.target_btn.clicked.connect(self.select_target_window)
        tbl.addWidget(self.target_btn)
        self.pin_btn = self._btn("📌", 'overlay.pin_tooltip')
        self.opacity_btn = self._btn("◐", 'overlay.opacity_tooltip')
        self.close_btn = self._btn("✕", 'overlay.close_tooltip')
        tbl.addWidget(self.pin_btn)
        tbl.addWidget(self.opacity_btn)
        tbl.addWidget(self.close_btn)
        layout.addWidget(top_bar)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        self.note_label = QtWidgets.QLabel()
        self.note_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        bottom = QtWidgets.QWidget()
        bottom.setStyleSheet("background: transparent;")
        bbl = QtWidgets.QHBoxLayout(bottom)
        bbl.setContentsMargins(0, 0, 0, 0)
        self.status_label = QtWidgets.QLabel("—")
        bbl.addWidget(self.status_label)
        self.pos_label = QtWidgets.QLabel("0/0")
        self.pos_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        bbl.addWidget(self.pos_label, 1)
        layout.addWidget(bottom)
        self.pin_btn.clicked.connect(self.toggle_pin)
        self.opacity_btn.clicked.connect(self.show_opacity_menu)
        self.close_btn.clicked.connect(self.hide_with_fade)
        self.title_bar = top_bar

    def _btn(self, text, tip_key):
        b = QtWidgets.QPushButton(text)
        b.setFixedSize(26, 26)
        b.setToolTip(tr(tip_key))
        b.setStyleSheet(f"""QPushButton {{background: transparent; border: 1px solid {self.accent_color}55;
            border-radius: 6px; color: {self.text_color}; font-size: 13px;}}
            QPushButton:hover {{background: {self.highlight_bg}; border-color: {self.accent_color};}}""")
        return b

    def refresh_tooltips(self):
        self.target_btn.setToolTip(tr('overlay.target_tooltip'))
        self.pin_btn.setToolTip(tr('overlay.pin_tooltip'))
        self.opacity_btn.setToolTip(tr('overlay.opacity_tooltip'))
        self.close_btn.setToolTip(tr('overlay.close_tooltip'))

    def _apply_theme_from_current(self):
        t = get_theme()
        self.bg_color = t['overlay_bg']
        self.text_color = t['overlay_text']
        self.accent_color = t['overlay_accent']
        self.highlight_bg = t['overlay_highlight']

    def update_metadata(self, song_name, progress, is_playing, is_playback):
        self.song_title.setText((song_name or "AstraKeys")[:30])
        p = progress if progress is not None else 0
        self.progress_label.setText(f"{p}%")
        self.progress_bar.setValue(p)
        if is_playback:
            status = tr('status.playback')
        else:
            status = tr('status.playing') if is_playing else tr('status.paused')
        self.status_label.setText(status)

    def update_notes(self, song, current_pos, lines=None, cpl=None):
        self.pending_update = (song, current_pos, lines or self.lines, cpl or self.chars_per_line)

    def _perform_update(self):
        if self.pending_update is None:
            return
        song, pos, lines, cpl = self.pending_update
        self.pending_update = None
        try:
            if not song or pos >= len(song):
                self.note_label.setText("")
                return
            end = min(len(song), pos + lines * cpl)
            text = song[pos:end]
            text = re.sub(r'\x01(-?\d+)\x02', r' ⟨\1⟩ ', text)
            chunks = []
            cur = ""
            i = 0
            while i < len(text):
                c = text[i]
                cur += c
                if c == '[':
                    j = i + 1
                    while j < len(text) and text[j] != ']':
                        j += 1
                    if j < len(text):
                        cur += text[i + 1:j + 1]
                        i = j + 1
                        if len(cur) >= cpl:
                            chunks.append(cur); cur = ""
                        continue
                i += 1
                if len(cur) >= cpl:
                    chunks.append(cur); cur = ""
            if cur:
                chunks.append(cur)
            chunks = chunks[:lines]
            parts = []
            if chunks:
                first = chunks[0]
                if first:
                    parts.append(
                        f'<span style="background-color:{self.highlight_bg}; '
                        f'color:{self.text_color}; font-weight:bold; padding:0 3px; '
                        f'border-radius:3px; border:1px solid {self.accent_color};">'
                        f'{html.escape(first[0])}</span>'
                        f'<span style="color:{self.text_color};">{html.escape(first[1:])}</span>')
                for line in chunks[1:]:
                    parts.append(f'<span style="color:{self.text_color};">{html.escape(line)}</span>')
            self.note_label.setText("<br>".join(parts))
            self.pos_label.setText(f"{pos}/{len(song)}")
        except Exception as e:
            logger.error(f"overlay update: {e}")

    def apply_settings(self):
        self.note_label.setStyleSheet(f"""QLabel {{background: {self.bg_color}; color: {self.text_color};
            font-family: 'Consolas','Courier New',monospace; font-size: {self.font_size}px;
            border: 1px solid {self.accent_color}; border-radius: 8px; padding: 8px;}}""")
        self.song_title.setStyleSheet(f"color:{self.text_color};font-weight:bold;font-size:13px;background:transparent;")
        self.progress_label.setStyleSheet(f"color:{self.accent_color};font-size:12px;background:transparent;")
        self.status_label.setStyleSheet(f"color:{self.accent_color};font-size:11px;background:transparent;")
        self.pos_label.setStyleSheet(f"color:{self.text_color};font-size:11px;background:transparent;")
        self.progress_bar.setStyleSheet(f"""QProgressBar {{background: {self.bg_color};
            border: 1px solid {self.accent_color}66; border-radius: 4px; height: 8px;
            text-align: center; color: transparent;}}
            QProgressBar::chunk {{background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {self.accent_color}, stop:1 {self.text_color}); border-radius: 3px;}}""")

    def load_settings(self):
        try:
            if os.path.exists(OVERLAY_FILE):
                s = json.load(open(OVERLAY_FILE, encoding="utf-8"))
                for k in ("opacity", "font_size", "lines", "chars_per_line",
                            "bg_color", "text_color", "highlight_bg", "accent_color",
                            "target_title", "target_anchor"):
                    if k in s:
                        setattr(self, k, s[k])
        except Exception:
            pass

    def save_settings(self):
        try:
            json.dump({k: getattr(self, k) for k in
                        ("opacity", "font_size", "lines", "chars_per_line",
                        "bg_color", "text_color", "highlight_bg", "accent_color",
                        "target_title", "target_anchor")},
                        open(OVERLAY_FILE, "w", encoding="utf-8"), indent=2)
        except Exception:
            pass

    def contextMenuEvent(self, e):
        m = QtWidgets.QMenu(self)
        fs = m.addMenu(tr('overlay.font_size'))
        for s in (14, 16, 18, 20, 24, 28):
            a = fs.addAction(f"{s}px")
            a.triggered.connect(lambda _, s=s: self._set_font_size(s))
        ls = m.addMenu(tr('overlay.lines'))
        for l in (2, 3, 4, 5, 6):
            a = ls.addAction(str(l))
            a.triggered.connect(lambda _, l=l: self._set_lines(l))
        m.addSeparator()
        r = m.addAction(tr('overlay.reset'))
        r.triggered.connect(self.reset_settings)
        m.exec(e.globalPos())

    def _set_font_size(self, s):
        self.font_size = s; self.apply_settings(); self.save_settings()

    def _set_lines(self, l):
        self.lines = l; self.save_settings()

    def reset_settings(self):
        self._apply_theme_from_current()
        self.opacity = 0.92; self.font_size = 18; self.lines = 4; self.chars_per_line = 50
        self.apply_settings(); self.save_settings()

    def show_with_fade(self):
        self.user_hidden = False
        self.setWindowOpacity(0.0)
        super().show()
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(280)
        anim.setStartValue(0.0)
        anim.setEndValue(self.opacity)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.start()
        self._fade_anim = anim   # ← держим ссылку, чтобы GC не съел

    def hide_with_fade(self):
        self.user_hidden = True
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(220)
        anim.setStartValue(self.windowOpacity())
        anim.setEndValue(0.0)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.InCubic)
        anim.finished.connect(self.hide)
        anim.start()
        self._fade_anim = anim

    def mousePressEvent(self, e):
        if (e.button() == QtCore.Qt.MouseButton.LeftButton
                and self.title_bar.geometry().contains(e.position().toPoint())):
            self.dragging = True
            self.drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.dragging and e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag_pos)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self.dragging = False
        super().mouseReleaseEvent(e)

    def _visible_windows(self):
        """Return titled, visible top-level windows, excluding AstraKeys itself."""
        if win32gui is None:
            return []
        own_handles = set()
        try:
            own_handles.add(int(self.winId()))
        except Exception:
            pass
        if self.parent_gui is not None:
            try:
                own_handles.add(int(self.parent_gui.winId()))
            except Exception:
                pass

        windows = []

        def collect(hwnd, _extra):
            try:
                if hwnd in own_handles or not win32gui.IsWindowVisible(hwnd):
                    return True
                title = win32gui.GetWindowText(hwnd).strip()
                if not title:
                    return True
                # Ignore tool windows and unnamed shell surfaces where possible.
                try:
                    class_name = win32gui.GetClassName(hwnd)
                    if class_name in {"Shell_TrayWnd", "Progman", "WorkerW"}:
                        return True
                except Exception:
                    pass
                windows.append((title, int(hwnd)))
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(collect, None)
        except Exception as exc:
            logger.warning("Could not enumerate application windows: %s", exc)
        return sorted(windows, key=lambda item: (item[0].casefold(), item[1]))

    def select_target_window(self):
        """Choose the application window the floating notes should follow."""
        if win32gui is None:
            QtWidgets.QMessageBox.information(
                self,
                tr("overlay.select_title"),
                tr("overlay.windows_unavailable"),
            )
            return

        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(tr("overlay.select_title"))
        dialog.setMinimumWidth(430)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(10)

        window_label = QtWidgets.QLabel(tr("overlay.select_window"))
        layout.addWidget(window_label)
        window_combo = QtWidgets.QComboBox()
        window_combo.setMinimumHeight(36)
        window_combo.addItem(tr("overlay.desktop"), 0)
        windows = self._visible_windows()
        for title, hwnd in windows:
            window_combo.addItem(title, hwnd)
        if self.target_title:
            for index in range(1, window_combo.count()):
                if window_combo.itemText(index) == self.target_title:
                    window_combo.setCurrentIndex(index)
                    break
        else:
            window_combo.setCurrentIndex(0)
        layout.addWidget(window_combo)

        position_label = QtWidgets.QLabel(tr("overlay.position"))
        layout.addWidget(position_label)
        position_combo = QtWidgets.QComboBox()
        anchors = (
            ("top-left", "overlay.top_left"),
            ("top-right", "overlay.top_right"),
            ("bottom-left", "overlay.bottom_left"),
            ("bottom-right", "overlay.bottom_right"),
        )
        for value, label_key in anchors:
            position_combo.addItem(tr(label_key), value)
        anchor_index = position_combo.findData(self.target_anchor)
        position_combo.setCurrentIndex(max(0, anchor_index))
        layout.addWidget(position_combo)

        note = QtWidgets.QLabel(
            tr("overlay.select_hint")
        )
        note.setWordWrap(True)
        note.setObjectName("status_normal")
        layout.addWidget(note)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(tr("ui.ok"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(tr("ui.cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return

        hwnd = int(window_combo.currentData() or 0)
        self.target_hwnd = hwnd or None
        self.target_title = window_combo.currentText() if hwnd else ""
        self.target_anchor = str(position_combo.currentData() or "top-right")
        self._target_was_available = False
        self.user_hidden = False
        self.save_settings()
        if self.target_hwnd:
            self._track_target_window()
        else:
            self.show()

    def _resolve_target_hwnd(self):
        if win32gui is None or not self.target_title:
            return None
        try:
            if self.target_hwnd and win32gui.IsWindow(self.target_hwnd):
                return self.target_hwnd
        except Exception:
            pass

        matches = []

        def collect(hwnd, _extra):
            try:
                if (
                    win32gui.IsWindowVisible(hwnd)
                    and win32gui.GetWindowText(hwnd).strip() == self.target_title
                ):
                    matches.append(int(hwnd))
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(collect, None)
        except Exception:
            pass
        self.target_hwnd = matches[0] if matches else None
        return self.target_hwnd

    def _track_target_window(self):
        """Keep the overlay attached to the selected app without stealing focus."""
        if not self.target_title or self.user_hidden or win32gui is None:
            return
        hwnd = self._resolve_target_hwnd()
        if hwnd is None:
            if self._target_was_available:
                self.hide()
            return

        self._target_was_available = True
        try:
            current_title = win32gui.GetWindowText(hwnd).strip()
            if current_title and current_title != self.target_title:
                self.target_title = current_title
                self.save_settings()
            if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                self.hide()
                return
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            width = max(1, int(right - left))
            height = max(1, int(bottom - top))
            margin = 14
            own_width = self.width()
            own_height = self.height()
            if self.target_anchor == "top-left":
                x, y = left + margin, top + margin
            elif self.target_anchor == "bottom-left":
                x, y = left + margin, bottom - own_height - margin
            elif self.target_anchor == "bottom-right":
                x, y = right - own_width - margin, bottom - own_height - margin
            else:
                x, y = right - own_width - margin, top + margin

            x = max(left + margin, min(x, right - own_width - margin))
            y = max(top + margin, min(y, bottom - own_height - margin))
            if self.pos().x() != x or self.pos().y() != y:
                self.move(x, y)
            if not self.isVisible():
                self.setWindowOpacity(self.opacity)
                self.show()
        except Exception as exc:
            logger.debug("Overlay target tracking skipped: %s", exc)

    def toggle_pin(self):
        flags = self.windowFlags()
        if flags & QtCore.Qt.WindowType.WindowStaysOnTopHint:
            self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, False)
            self.pin_btn.setText("◻")
        else:
            self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, True)
            self.pin_btn.setText("📌")
        self.show()

    def show_opacity_menu(self):
        m = QtWidgets.QMenu(self)
        a = m.addAction(tr('overlay.opacity_1pct')); a.setData(0.01)
        for v in range(5, 101, 5):
            a = m.addAction(f"{v}%"); a.setData(v / 100.0)
        act = m.exec(self.opacity_btn.mapToGlobal(QtCore.QPoint(0, self.opacity_btn.height())))
        if act:
            self.opacity = act.data()
            self.setWindowOpacity(self.opacity)
            self.save_settings()

    def closeEvent(self, e):
        self.user_hidden = True
        self.save_settings(); self.hide(); e.ignore()


# ═══════════════════════════════════════════════════════════════════
#                        PEDAL DIALOG
# ═══════════════════════════════════════════════════════════════════

class PedalSettingsDialog(QtWidgets.QDialog):
    def __init__(self, bot, parent=None):
        super().__init__(parent)
        self.bot = bot
        self.setWindowTitle(tr('pedal.title'))
        self.setMinimumSize(320, 420)
        v = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        for k in sorted(self.bot.pedal_keys):
            self.list.addItem(k)
        v.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        self.inp = QtWidgets.QLineEdit()
        self.inp.setMaxLength(1)
        self.inp.setPlaceholderText(tr('pedal.placeholder'))
        row.addWidget(self.inp)
        add = HoverButton(tr('pedal.add'))
        add.setProperty("role", "primary")
        add.clicked.connect(self._add)
        row.addWidget(add)
        v.addLayout(row)
        row2 = QtWidgets.QHBoxLayout()
        rem = HoverButton(tr('pedal.remove')); rem.clicked.connect(self._rem)
        row2.addWidget(rem)
        rst = HoverButton(tr('pedal.reset')); rst.clicked.connect(self._reset)
        row2.addWidget(rst)
        v.addLayout(row2)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(tr('ui.ok'))
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(tr('ui.cancel'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _add(self):
        c = self.inp.text().strip()
        if c and len(c) == 1 and c not in self.bot.pedal_keys:
            self.bot.pedal_keys.add(c); self.list.addItem(c)
            self.inp.clear(); self._save()

    def _rem(self):
        r = self.list.currentRow()
        if r >= 0:
            k = self.list.takeItem(r).text()
            self.bot.pedal_keys.discard(k); self._save()

    def _reset(self):
        self.bot.pedal_keys = set(DEFAULT_PEDAL_KEYS)
        self.list.clear()
        for k in sorted(self.bot.pedal_keys):
            self.list.addItem(k)
        self._save()

    def _save(self):
        try:
            json.dump(list(self.bot.pedal_keys), open(PEDAL_FILE, "w", encoding="utf-8"))
        except Exception:
            pass

    def accept(self):
        self._save(); super().accept()


# ═══════════════════════════════════════════════════════════════════
#                     HOTKEY SETTINGS DIALOG
# ═══════════════════════════════════════════════════════════════════

class HotkeySettingsDialog(QtWidgets.QDialog):
    ACTIONS = [
        ('toggle_play', 'F1 play/pause'),
        ('restart', 'F2 restart'),
        ('skip_fwd', 'F3 +25'),
        ('skip_back', 'F4 -25'),
        ('pause_playback', 'F5 pause'),
        ('freeze', 'F6 freeze'),
        ('next_mode', 'F7 mode'),
        ('next_song', 'F8 song'),
        ('stop', 'F9 stop'),
        ('last_rec', 'F10 last rec'),
        ('record', 'F12 record'),
        ('speed_up', 'Ctrl+Up speed +'),
        ('speed_down', 'Ctrl+Down speed -'),
    ]

    def __init__(self, bot, parent=None):
        super().__init__(parent)
        self.bot = bot
        self.setWindowTitle(tr('hotkeys.title'))
        self.setMinimumSize(460, 520)
        self._capturing = None
        v = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels([tr('hotkeys.action'), tr('hotkeys.key'), ''])
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setRowCount(len(self.ACTIONS))
        for i, (action, label) in enumerate(self.ACTIONS):
            l = QtWidgets.QTableWidgetItem(label)
            l.setFlags(l.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(i, 0, l)
            k = QtWidgets.QTableWidgetItem(self.bot.hotkeys.get(action, ""))
            k.setFlags(k.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(i, 1, k)
            b = HoverButton(tr('hotkeys.change'))
            b.clicked.connect(lambda _, a=action, row=i: self._start_capture(a, row))
            self.table.setCellWidget(i, 2, b)
        v.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        rst = HoverButton(tr('hotkeys.reset'))
        rst.clicked.connect(self._reset)
        row.addWidget(rst)
        row.addStretch()
        v.addLayout(row)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(tr('ui.ok'))
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(tr('ui.cancel'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

    def _start_capture(self, action, row):
        self._capturing = (action, row)
        self.grabKeyboard()

    def keyPressEvent(self, e):
        if self._capturing is None:
            super().keyPressEvent(e)
            return
        key = e.key()
        mods = e.modifiers()
        parts = []
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if mods & QtCore.Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if mods & QtCore.Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")
        name = None
        if QtCore.Qt.Key.Key_F1 <= key <= QtCore.Qt.Key.Key_F35:
            name = f"f{key - QtCore.Qt.Key.Key_F1 + 1}"
        elif key == QtCore.Qt.Key.Key_Up: name = "up"
        elif key == QtCore.Qt.Key.Key_Down: name = "down"
        elif key == QtCore.Qt.Key.Key_Left: name = "left"
        elif key == QtCore.Qt.Key.Key_Right: name = "right"
        elif key == QtCore.Qt.Key.Key_Space: name = "space"
        elif key == QtCore.Qt.Key.Key_Escape:
            self.releaseKeyboard(); self._capturing = None; return
        elif QtCore.Qt.Key.Key_A <= key <= QtCore.Qt.Key.Key_Z:
            name = chr(key).lower()
        elif QtCore.Qt.Key.Key_0 <= key <= QtCore.Qt.Key.Key_9:
            name = chr(key)
        if name:
            combo = "+".join(parts + [name]) if parts else name
            action, row = self._capturing
            self.bot.hotkeys[action] = combo
            self.table.item(row, 1).setText(combo)
            self._capturing = None
            self.releaseKeyboard()

    def _reset(self):
        self.bot.hotkeys = dict(DEFAULT_HOTKEYS)
        for i, (action, _) in enumerate(self.ACTIONS):
            self.table.item(i, 1).setText(self.bot.hotkeys.get(action, ""))

    def accept(self):
        save_hotkeys(self.bot.hotkeys)
        super().accept()


# ═══════════════════════════════════════════════════════════════════
#                     PLAY HISTORY DIALOG
# ═══════════════════════════════════════════════════════════════════

class PlayHistoryDialog(QtWidgets.QDialog):
    def __init__(self, bot, parent=None):
        super().__init__(parent)
        self.bot = bot
        self.setWindowTitle(tr('history.title'))
        self.setMinimumSize(560, 480)
        v = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        v.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        clr = HoverButton(tr('history.clear'))
        clr.setProperty("role", "danger")
        clr.clicked.connect(self._clear)
        row.addWidget(clr)
        row.addStretch()
        v.addLayout(row)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Close).setText(tr('ui.close'))
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh()

    def _refresh(self):
        self.list.clear()
        for entry in reversed(self.bot.play_history[-300:]):
            name = entry.get("name", "?")
            start = entry.get("start", "")
            dur = entry.get("duration", 0)
            try:
                dt = datetime.fromisoformat(start)
                ts = dt.strftime("%d.%m %H:%M")
            except Exception:
                ts = start
            if dur > 0:
                text = f"{ts} — {name}  ·  {tr('history.stopped_after')} {int(dur)}с"
            else:
                text = f"{ts} — {name}"
            self.list.addItem(text)
        if self.list.count() == 0:
            self.list.addItem(tr('history.empty'))

    def _clear(self):
        self.bot.play_history = []
        save_history(self.bot.play_history)
        self._refresh()


# ═══════════════════════════════════════════════════════════════════
#                     CUSTOM THEME DIALOG
# ═══════════════════════════════════════════════════════════════════

class CustomThemeDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('theme_custom.title'))
        self.setMinimumSize(360, 240)
        v = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.acc_btn = self._color_button("#d4af37")
        self.bg_btn = self._color_button("#0a0a0a")
        self.text_btn = self._color_button("#f5f3f1")
        form.addRow(tr('theme_custom.accent'), self.acc_btn)
        form.addRow(tr('theme_custom.bg'), self.bg_btn)
        form.addRow(tr('theme_custom.text'), self.text_btn)
        v.addLayout(form)
        v.addStretch()
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(tr('theme_custom.apply'))
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(tr('ui.cancel'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _color_button(self, initial):
        b = HoverButton(initial)
        b._color = initial
        b.clicked.connect(lambda: self._pick(b))
        b.setStyleSheet(f"background: {initial}; color: {initial}; min-height: 28px;")
        return b

    def _pick(self, btn):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(btn._color), self)
        if c.isValid():
            hx = c.name()
            btn._color = hx
            btn.setText(hx)
            btn.setStyleSheet(f"background: {hx}; color: {hx}; min-height: 28px;")

    def get_colors(self):
        return self.acc_btn._color, self.bg_btn._color, self.text_btn._color


# ═══════════════════════════════════════════════════════════════════
#                     SONG PROFILE DIALOG
# ═══════════════════════════════════════════════════════════════════

class SongProfileDialog(QtWidgets.QDialog):
    def __init__(self, bot, song_name, parent=None):
        super().__init__(parent)
        self.bot = bot
        self.song_name = song_name
        self.setWindowTitle(tr('profile.title'))
        self.setMinimumSize(360, 260)
        v = QtWidgets.QVBoxLayout(self)
        self.use_chk = QtWidgets.QCheckBox(tr('profile.use'))
        v.addWidget(self.use_chk)
        form = QtWidgets.QFormLayout()
        self.mode_cb = QtWidgets.QComboBox()
        self.mode_cb.addItems([tr('settings.mode1'), tr('settings.mode2')])
        form.addRow(tr('settings.mode_label'), self.mode_cb)
        self.bpm = QtWidgets.QSpinBox()
        self.bpm.setRange(1, 1000)
        self.bpm_label = QtWidgets.QLabel(tr('settings.bpm'))
        form.addRow(self.bpm_label, self.bpm)
        bpm_visible = bool(getattr(bot, "auto_play_no_pedal", True))
        self.bpm_label.setVisible(bpm_visible)
        self.bpm.setVisible(bpm_visible)
        self.speed = QtWidgets.QDoubleSpinBox()
        self.speed.setRange(0.5, 2.0); self.speed.setSingleStep(0.05); self.speed.setDecimals(2)
        form.addRow(tr('settings.speed'), self.speed)
        v.addLayout(form)
        v.addStretch()
        row = QtWidgets.QHBoxLayout()
        save_btn = HoverButton(tr('profile.save'))
        save_btn.setProperty("role", "primary")
        save_btn.clicked.connect(self._save)
        row.addWidget(save_btn)
        del_btn = HoverButton(tr('profile.delete'))
        del_btn.setProperty("role", "danger")
        del_btn.clicked.connect(self._delete)
        row.addWidget(del_btn)
        row.addStretch()
        v.addLayout(row)
        self._load()

    def _load(self):
        p = self.bot.song_profiles.get(self.song_name)
        if p:
            self.use_chk.setChecked(True)
            self.mode_cb.setCurrentIndex(max(0, min(1, p.get("mode", 1) - 1)))
            self.bpm.setValue(normalize_bpm(p.get("bpm", self.bot.bpm)))
            self.speed.setValue(p.get("speed", self.bot.speed))
        else:
            self.bpm.setValue(self.bot.bpm)
            self.speed.setValue(self.bot.speed)

    def _save(self):
        if self.use_chk.isChecked():
            self.bot.song_profiles[self.song_name] = {
                "mode": self.mode_cb.currentIndex() + 1,
                "bpm": self.bpm.value(),
                "speed": self.speed.value(),
            }
        else:
            self.bot.song_profiles.pop(self.song_name, None)
        save_profiles(self.bot.song_profiles)
        self.accept()

    def _delete(self):
        self.bot.song_profiles.pop(self.song_name, None)
        save_profiles(self.bot.song_profiles)
        self.accept()

# ═══════════════════════════════════════════════════════════════════
#                            BOT CORE
# ═══════════════════════════════════════════════════════════════════

class RobloxPianoBot(QtCore.QObject):
    state_changed = QtCore.pyqtSignal()
    input_warning = QtCore.pyqtSignal(str)

    def __init__(self, playlist_with_names):
        super().__init__()
        self.keyboard_error = ""
        try:
            self.keyboard = Controller() if Controller else None
        except Exception as exc:
            self.keyboard = None
            self.keyboard_error = str(exc)
            logger.warning("Keyboard controller is unavailable: %s", exc)
        self.lock = threading.Lock()
        self.playlist = []
        for name, song in playlist_with_names:
            sanitized = self.sanitize_song(song)
            if sanitized:
                self.playlist.append((name, sanitized))
        if not self.playlist:
            self.playlist = [("Empty", "")]

        self.song_index = 0
        self.song_name, self.song = self.playlist[self.song_index]
        self.playing = False
        self.restart = False
        self.skip_notes = 0
        self.note_index = 0
        self.hold_star = False
        self._pedal_state_lock = threading.Lock()
        self._pedal_pressed_at = None
        self._pedal_released_at = None
        self._pedal_generation = 0
        self._pedal_pressed_generation = 0
        self._pedal_release_times = {}
        self.freeze_note = False
        self.frozen_note_index = 0
        self.mode = 1
        self.active_keys = {}
        self.game_mistakes_enabled = False
        self.game_mistake_percent = 0
        self._mistake_key_map = {}
        self._mistake_key_ref_counts = {}
        self._mistake_stale_releases = {}
        self._mistake_lock = threading.RLock()
        self.min_note_delay = 0
        self.max_note_delay = 10
        self.pending_timers = []
        self._timers_lock = threading.Lock()
        self.is_recording = False
        self._recording_lock = threading.RLock()
        self.recording_events = []
        self.recording_start_time = None
        self.recording_song_name = ""
        self.is_playback = False
        self.playback_events = []
        self.playback_start_index = 0
        self.playback_thread = None
        self.playback_stop = False
        self.playback_paused = False
        self.playback_pause_time = 0
        self.playback_elapsed = 0
        self.playback_limit = 0
        self._preview_active = False
        self.gui_update_callback = None
        self.overlay_window = None
        self.progress = 0
        self.check_updates_on_start = False
        self.midi_out_enabled = False
        self.midi_port = None
        self.midi_port_name = ""
        self._midi_lock = threading.Lock()
        self._midi_note_counts = {}
        self.audio_player = AudioNotePlayer() if HAS_AUDIO else None
        self.audio_enabled = False
        self.audio_volume = 0.7
        self.auto_play_no_pedal = True
        self.pedal_keys = set(DEFAULT_PEDAL_KEYS)

        # Ctrl-маркер '~'
        self._ctrl_pending = False
        self._ctrl_active = False
        self._force_release_all = False
        self._active_midi_notes = {}       # key -> midi_note pressed (with ctrl offset)
        self._current_chord_ctrl = False   # ctrl flag of currently held chord
        self.initial_transpose = 0
        self.current_transpose = 0
        self.bpm = 120
        self.speed = 1.0
        self.hotkeys = load_hotkeys()
        if BUILD_FLAVOR == "lite":
            # Recording is intentionally not part of Lite; do not activate it
            # through legacy hotkeys that may remain in the user's settings.
            self.hotkeys.pop("record", None)
            self.hotkeys.pop("last_rec", None)
        self.song_profiles = load_profiles()
        self.play_history = load_history()
        self._play_start_time = None
        self._micro_desync_ms = 12

        self.load_pedal_settings()
        self.recordings_index = []
        self.load_recordings_index()
        self.load_app_settings()
        self.current_transpose = self.initial_transpose

        logger.info(f"Bot initialized. auto_play_no_pedal={self.auto_play_no_pedal}")
        if Listener:
            threading.Thread(target=self.listen_keys, daemon=True).start()
        threading.Thread(target=self._pedal_watchdog, daemon=True).start()

    def load_app_settings(self):
        try:
            if os.path.exists(SETTINGS_FILE):
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    s = json.load(f)
                self.mode = int(s.get("mode", 1))
                self.min_note_delay = int(s.get("min_delay", 0))
                self.max_note_delay = int(s.get("max_delay", 10))
                self.game_mistakes_enabled = _to_bool(
                    s.get("game_mistakes_enabled"), False
                )
                try:
                    self.game_mistake_percent = int(
                        s.get("game_mistake_percent", 0)
                    )
                except (TypeError, ValueError):
                    self.game_mistake_percent = 0
                self.game_mistake_percent = max(
                    0, min(100, self.game_mistake_percent)
                )
                self.check_updates_on_start = _to_bool(s.get("check_updates_on_start"), False)
                self.midi_out_enabled = _to_bool(s.get("midi_out_enabled"), False)
                self.midi_port_name = s.get("midi_port_name", "")
                self.audio_enabled = _to_bool(s.get("audio_enabled"), False) and HAS_AUDIO
                self.audio_volume = float(s.get("audio_volume", 0.7))
                self.auto_play_no_pedal = _to_bool(s.get("auto_play_no_pedal"), default=True)
                self.initial_transpose = 0
                self.bpm = normalize_bpm(s.get("bpm", 120))
                self.speed = float(s.get("speed", 1.0))
                if self.audio_player:
                    self.audio_player.set_volume(self.audio_volume)
        except Exception as e:
            logger.error(f"Load app settings error: {e}")

    def save_app_settings(self):
        try:
            s = {}
            if os.path.exists(SETTINGS_FILE):
                try:
                    with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                        s = json.load(f)
                except Exception:
                    s = {}
            s.update({
                "mode": self.mode, "min_delay": self.min_note_delay,
                "max_delay": self.max_note_delay,
                "game_mistakes_enabled": bool(self.game_mistakes_enabled),
                "game_mistake_percent": self.game_mistake_percent,
                "lang": tr_obj.lang, "theme": _current_theme_key,
                "check_updates_on_start": bool(self.check_updates_on_start),
                "midi_out_enabled": bool(self.midi_out_enabled),
                "midi_port_name": self.midi_port_name,
                "audio_enabled": bool(self.audio_enabled),
                "audio_volume": self.audio_volume,
                "auto_play_no_pedal": bool(self.auto_play_no_pedal),
                "bpm": self.bpm,
                "speed": self.speed,
            })
            s.pop("initial_transpose", None)
            s.pop("auto_hold_ms", None)
            atomic_write_json(SETTINGS_FILE, s)
        except Exception as e:
            logger.error(f"Save app settings error: {e}")

    def load_pedal_settings(self):
        try:
            if os.path.exists(PEDAL_FILE):
                with open(PEDAL_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data:
                    self.pedal_keys = set(data)
        except Exception as e:
            logger.error(f"Load pedal settings error: {e}")

    def load_recordings_index(self):
        """Load a defensive, normalized index while retaining missing-file entries for repair."""
        try:
            if not os.path.exists(RECORDINGS_INDEX):
                self.recordings_index = []
                return
            with open(RECORDINGS_INDEX, "r", encoding="utf-8") as source:
                loaded = json.load(source)
            if not isinstance(loaded, list):
                raise ValueError("Recording index must be a list.")
            normalized = []
            seen_files = set()
            for item in loaded[:10000]:
                if not isinstance(item, dict):
                    continue
                try:
                    json_file = _safe_archive_filename(
                        str(item.get("json_file") or ""), ".json"
                    )
                except ValueError:
                    logger.warning("Ignoring recording index entry with unsafe JSON filename.")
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
                normalized.append({
                    **item,
                    "name": str(item.get("name") or "Untitled").strip()[:120] or "Untitled",
                    "json_file": json_file,
                    "midi_file": midi_file,
                    "date": str(item.get("date") or "")[:64],
                    "favorite": bool(item.get("favorite", False)),
                    "duration": duration,
                })
            self.recordings_index = normalized
        except Exception as e:
            logger.error("Load recordings index error: %s", e)
            self.recordings_index = []
            if os.path.isfile(RECORDINGS_INDEX):
                backup = (
                    RECORDINGS_INDEX
                    + ".corrupt-"
                    + datetime.now().strftime("%Y%m%d_%H%M%S")
                    + ".bak"
                )
                try:
                    shutil.copy2(RECORDINGS_INDEX, backup)
                    logger.warning(
                        "Backed up the unreadable recording index to %s",
                        backup,
                    )
                except OSError:
                    logger.exception("Could not back up the unreadable recordings index.")

    def save_recordings_index(self):
        try:
            atomic_write_json(RECORDINGS_INDEX, self.recordings_index)
            return True
        except Exception as e:
            logger.error("Save recordings index error: %s", e)
            return False

    def _unique_recording_name(self, desired_name):
        existing = {
            str(entry.get("name", "")).casefold()
            for entry in self.recordings_index
            if isinstance(entry, dict)
        }
        desired_name = str(desired_name or "Untitled").strip() or "Untitled"
        if desired_name.casefold() not in existing:
            return desired_name
        suffix = 2
        while f"{desired_name} ({suffix})".casefold() in existing:
            suffix += 1
        return f"{desired_name} ({suffix})"

    def list_midi_ports(self):
        if not HAS_MIDI_OUT:
            return []
        try:
            return list(mido.get_output_names())
        except Exception:
            return []

    def open_midi_port(self, port_name):
        if not HAS_MIDI_OUT:
            return False, "mido not installed"
        try:
            with self._midi_lock:
                self.close_midi_port_locked()
                self.midi_port = mido.open_output(port_name)
                self.midi_port_name = port_name
                return True, None
        except Exception as e:
            return False, str(e)

    def close_midi_port_locked(self):
        if self.midi_port:
            try:
                for note in list(self._midi_note_counts.keys()):
                    try:
                        self.midi_port.send(mido.Message('note_off', note=note, velocity=0))
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                self.midi_port.close()
            except Exception:
                pass
            self.midi_port = None
            self.midi_port_name = ""
            self._midi_note_counts.clear()

    def close_midi_port(self):
        with self._midi_lock:
            self.close_midi_port_locked()

    def _midi_note_on(self, note):
        if note is None or not self.midi_port:
            return
        count = self._midi_note_counts.get(note, 0)
        if count == 0:
            self.midi_port.send(mido.Message("note_on", note=note, velocity=100))
        self._midi_note_counts[note] = count + 1

    def _midi_note_off(self, note):
        if note is None or not self.midi_port:
            return
        count = self._midi_note_counts.get(note, 0)
        if count <= 1:
            self.midi_port.send(mido.Message("note_off", note=note, velocity=0))
            self._midi_note_counts.pop(note, None)
        else:
            self._midi_note_counts[note] = count - 1

    def set_overlay_window(self, win):
        self.overlay_window = win

    def set_gui_update_callback(self, cb):
        self.gui_update_callback = cb

    def _gui_update(self):
        if self.gui_update_callback:
            self.gui_update_callback()

    def sanitize_song(self, song):
        return sanitize_note_text(song)

    def _set_pedal_state(self, is_down):
        """Record pedal edges once, even when the hook and watchdog race."""
        is_down = bool(is_down)
        force_release = False
        with self._pedal_state_lock:
            if self.hold_star == is_down:
                return
            self.hold_star = is_down
            self._pedal_generation += 1
            edge_time = time.perf_counter()
            if is_down:
                self._pedal_pressed_at = edge_time
                self._pedal_pressed_generation = self._pedal_generation
                self._force_release_all = False
            else:
                self._pedal_released_at = edge_time
                self._pedal_release_times[self._pedal_pressed_generation] = edge_time
                # Keep only recent pedal cycles; a slow or interrupted chord can
                # still need its exact release timestamp.
                while len(self._pedal_release_times) > 64:
                    oldest_generation = next(iter(self._pedal_release_times))
                    self._pedal_release_times.pop(oldest_generation, None)
                # Immediate key-up is correct only in the no-delay mode.
                if self.mode != 2:
                    self._force_release_all = True
                    force_release = True
        if force_release:
            self._force_release_everything()

    def _get_pedal_release_time(self, generation):
        """Return the release edge for one specific pedal-down cycle."""
        with self._pedal_state_lock:
            return self._pedal_release_times.get(generation)

    def get_random_delay(self):
        return random.uniform(self.min_note_delay, self.max_note_delay) / 1000.0

    def _wait_until(self, deadline, cancel_fn=None):
        """Wait for a deadline; return False when playback is cancelled."""
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                return True
            if cancel_fn and cancel_fn():
                return False
            if remaining > 0.05:
                time.sleep(0.005)
            elif remaining > 0.01:
                time.sleep(0.002)
            else:
                time.sleep(0.0005)

    def _handle_transpose(self, target):
        if target is None:
            return
        try:
            target = int(target)
        except Exception:
            return
        diff = target - int(self.current_transpose)
        if diff == 0:
            return
        logger.info(f"Transpose {self.current_transpose} -> {target} ({diff:+d})")
        if not self.keyboard:
            self.current_transpose = target
            self._gui_update()
            return
        arrow = Key.up if diff > 0 else Key.down
        steps = abs(diff)
        press_hold = 0.002
        gap = 0.004
        try:
            for _ in range(steps):
                self.keyboard.press(arrow)
                time.sleep(press_hold)
                self.keyboard.release(arrow)
                time.sleep(gap)
        except Exception as e:
            logger.error(f"Transpose press error: {e}")
        self.current_transpose = target
        self._gui_update()

    def _press_key_with_mistakes(self, key, *, raw=False):
        if not key or not isinstance(key, str) or len(key) != 1:
            return

        with self._mistake_lock:
            if key in self._mistake_key_map:
                return
            targets = choose_keyboard_mistake_keys(
                key,
                self.game_mistake_percent,
                enabled=self.game_mistakes_enabled,
            )
            self._mistake_key_map[key] = targets
            for target in targets:
                references = self._mistake_key_ref_counts.get(target, 0)
                self._mistake_key_ref_counts[target] = references + 1
                if references == 0:
                    self._press_key_direct(target, raw=raw)

    def press_key(self, key):
        self._press_key_with_mistakes(key, raw=False)

    def _press_key_raw(self, key):
        """Press without managing Shift; used while a chord holds Shift."""
        self._press_key_with_mistakes(key, raw=True)

    def _press_key_direct(self, key, *, raw=False):
        """Press one actual key after the mistake router has resolved it."""
        midi_note = key_to_midi(key)
        if midi_note is not None and self._ctrl_active:
            midi_note += 1  # Ctrl+note = sharp
        with self.lock:
            if self.active_keys.get(key, False):
                return
            if midi_note is not None:
                self._active_midi_notes[key] = midi_note
            if self.audio_enabled and self.audio_player and midi_note is not None:
                self.audio_player.note_on(midi_note)
            if (self.midi_out_enabled and HAS_MIDI_OUT and self.midi_port
                    and midi_note is not None):
                try:
                    with self._midi_lock:
                        self._midi_note_on(midi_note)
                    self.active_keys[key] = True
                except Exception as e:
                    logger.error(f"MIDI press error: {e}")
                return
            if not self.keyboard:
                self.active_keys[key] = True
                return
            base_key, needs_shift = get_keyboard_parts(key)
            if base_key is None:
                return
            manage_shift = needs_shift and not raw
            try:
                if manage_shift:
                    self.keyboard.press(Key.shift)
                self.keyboard.press(base_key)
                self.active_keys[key] = True
            except Exception as e:
                logger.error(f"Press error: {e}")
            finally:
                if manage_shift:
                    try:
                        self.keyboard.release(Key.shift)
                    except Exception:
                        pass

    def _press_chord(self, keys):
        """Press a group immediately, without artificial timing gaps."""
        if not keys:
            return
        whites, blacks = [], []
        for key in keys:
            if not key or len(key) != 1:
                continue
            _, needs_shift = get_keyboard_parts(key)
            (blacks if needs_shift else whites).append(key)

        for key in whites:
            self._press_key_raw(key)

        if blacks and self.keyboard:
            try:
                self.keyboard.press(Key.shift)
            except Exception as exc:
                logger.error(f"Shift press error: {exc}")
            for key in blacks:
                self._press_key_raw(key)
            try:
                self.keyboard.release(Key.shift)
            except Exception:
                pass
        else:
            for key in blacks:
                self._press_key_raw(key)

    def _press_chord_with_delays(
        self, no_ctrl, with_ctrl, pedal_bound=None, press_origin=None,
        cancel_fn=None,
    ):
        """Press notes at x ms and release them at pedal-up + x/2."""
        notes = [
            *((key, False) for key in no_ctrl if isinstance(key, str) and len(key) == 1),
            *((key, True) for key in with_ctrl if isinstance(key, str) and len(key) == 1),
        ]
        schedule = build_note_delay_schedule(
            notes, self.min_note_delay, self.max_note_delay
        )
        if not schedule:
            return {}

        if pedal_bound is None:
            pedal_bound = bool(self.hold_star)
        pedal_generation = self._pedal_pressed_generation if pedal_bound else None
        if press_origin is None:
            press_origin = (
                self._pedal_pressed_at
                if pedal_bound and self._pedal_pressed_at is not None
                else time.perf_counter()
            )

        should_cancel = cancel_fn or (
            lambda: not self.playing or self.restart
            or self.freeze_note or self._force_release_all
        )
        active_delays = {}

        def release_due_notes():
            if not pedal_bound:
                return
            release_origin = self._get_pedal_release_time(pedal_generation)
            if release_origin is None:
                return
            now = time.perf_counter()
            for active_key, delay in list(active_delays.items()):
                timing = delayed_note_deadlines(
                    press_origin, delay, release_origin
                )
                release_deadline = (
                    timing[1] if timing is not None
                    else release_origin + delay / 2.0
                )
                if release_deadline <= now:
                    self._record_event([active_key], "release")
                    self.release_key(active_key)
                    active_delays.pop(active_key, None)

        cancelled = False
        for (key, needs_ctrl), offset in schedule:
            press_deadline = press_origin + offset
            skip_current = False

            # Poll briefly while waiting. If the pedal is released while later
            # notes are pending, earlier notes still receive their own key-up
            # at pedal-up + x/2 instead of being held until this loop finishes.
            while True:
                if should_cancel():
                    cancelled = True
                    break

                release_due_notes()
                release_origin = (
                    self._get_pedal_release_time(pedal_generation)
                    if pedal_bound else None
                )
                if (
                    release_origin is not None
                    and delayed_note_deadlines(
                        press_origin, offset, release_origin
                    ) is None
                ):
                    skip_current = True
                    break

                now = time.perf_counter()
                if now >= press_deadline:
                    break

                wake_deadline = min(press_deadline, now + 0.002)
                release_origin = (
                    self._get_pedal_release_time(pedal_generation)
                    if pedal_bound else None
                )
                if release_origin is not None:
                    for active_delay in active_delays.values():
                        timing = delayed_note_deadlines(
                            press_origin, active_delay, release_origin
                        )
                        if timing is not None and timing[1] is not None:
                            wake_deadline = min(wake_deadline, timing[1])

                if not self._wait_until(wake_deadline, should_cancel):
                    cancelled = True
                    break

            if cancelled:
                break
            if skip_current:
                continue

            release_origin = (
                self._get_pedal_release_time(pedal_generation)
                if pedal_bound else None
            )
            timing = delayed_note_deadlines(
                press_origin, offset, release_origin
            )
            if timing is None:
                # The note's scheduled key-up is already due; do not emit a
                # late tap after the pedal cycle has effectively ended.
                continue
            if timing[1] is not None and timing[1] <= time.perf_counter():
                continue

            if needs_ctrl:
                if self.keyboard:
                    try:
                        self.keyboard.press(Key.ctrl_l)
                        self._ctrl_active = True
                    except Exception as exc:
                        logger.error(f"Ctrl press error: {exc}")
                        self._ctrl_active = False
                else:
                    self._ctrl_active = True
            else:
                self._release_ctrl()

            self.press_key(key)
            active_delays[key] = offset
            self._record_event([key], "press", ctrl=needs_ctrl)
            if needs_ctrl:
                self._release_ctrl()

            # A very short pedal cycle can make this note's release due before
            # the next delayed note starts.
            release_due_notes()

        self._release_ctrl()
        return active_delays

    def _release_chord_with_delays(
        self, note_delays, release_origin=None, cancel_fn=None
    ):
        """Release each active note after half of its own press delay."""
        if not note_delays:
            return

        if release_origin is None:
            release_origin = time.perf_counter()
        schedule = build_note_release_schedule(note_delays.items())
        should_cancel = cancel_fn or (
            lambda: not self.playing or self.restart or self._force_release_all
        )
        released = set()

        for key, offset in schedule:
            if offset > 0 and not self._wait_until(
                release_origin + offset, should_cancel
            ):
                break
            if should_cancel():
                break
            self._record_event([key], "release")
            self.release_key(key)
            released.add(key)

        # A stop/restart during the staggered key-up must never leave a key held.
        for key in note_delays:
            if key not in released:
                self._record_event([key], "release")
                self.release_key(key)

    def _press_chord_groups(
        self, no_ctrl, with_ctrl, pedal_bound=None, cancel_fn=None
    ):
        """Press a chord and return {key: its individual x-second delay}."""
        if self.mode == 2:
            return self._press_chord_with_delays(
                no_ctrl, with_ctrl, pedal_bound=pedal_bound,
                cancel_fn=cancel_fn,
            )

        if no_ctrl:
            self._press_chord(no_ctrl)
        if with_ctrl:
            if self.keyboard:
                try:
                    self.keyboard.press(Key.ctrl_l)
                    self._ctrl_active = True
                    logger.info(f"CTRL↓ for '{''.join(with_ctrl)}'")
                except Exception as exc:
                    logger.error(f"Ctrl press error: {exc}")
                    self._ctrl_active = False
            else:
                self._ctrl_active = True
            self._press_chord(with_ctrl)
            self._release_ctrl()
        return {key: 0.0 for key in [*no_ctrl, *with_ctrl]}

    def release_key(self, key):
        if not key or not isinstance(key, str) or len(key) != 1:
            return
        with self._mistake_lock:
            stale_releases = self._mistake_stale_releases.get(key, 0)
            if stale_releases:
                if stale_releases == 1:
                    self._mistake_stale_releases.pop(key, None)
                else:
                    self._mistake_stale_releases[key] = stale_releases - 1
                return
            targets = self._mistake_key_map.pop(key, (key,))
            for target in targets:
                references = self._mistake_key_ref_counts.get(target, 0)
                if references > 1:
                    self._mistake_key_ref_counts[target] = references - 1
                    continue
                self._mistake_key_ref_counts.pop(target, None)
                self._release_key_direct(target)

    def _release_key_direct(self, key):
        """Release one actual key after the mistake router has resolved it."""
        midi_note = self._active_midi_notes.pop(key, key_to_midi(key))
        with self.lock:
            if self.audio_enabled and self.audio_player and midi_note is not None:
                self.audio_player.note_off(midi_note)
            if (self.midi_out_enabled and HAS_MIDI_OUT and self.midi_port
                    and midi_note is not None):
                try:
                    with self._midi_lock:
                        self._midi_note_off(midi_note)
                    self.active_keys[key] = False
                except Exception as e:
                    logger.error(f"MIDI release error: {e}")
                return
            base_key, _ = get_keyboard_parts(key)
            if base_key is None:
                self.active_keys[key] = False
                return
            if not self.keyboard:
                self.active_keys[key] = False
                return
            # A safe key-up is preferable to a potentially stuck note after
            # an interrupted playback cycle.
            try:
                self.keyboard.release(base_key)
            except Exception as e:
                logger.error(f"Release error: {e}")
            self.active_keys[key] = False

    def release_all(self):
        self._reset_ctrl_state()
        with self._timers_lock:
            pending = list(self.pending_timers)
            self.pending_timers.clear()
        for t in pending:
            try:
                t.cancel()
            except Exception:
                pass
        if self.audio_enabled and self.audio_player:
            try:
                self.audio_player.all_notes_off()
            except Exception:
                pass
        if self.midi_out_enabled and HAS_MIDI_OUT and self.midi_port:
            try:
                with self._midi_lock:
                    for note in list(self._midi_note_counts.keys()):
                        try:
                            self.midi_port.send(mido.Message("note_off", note=note, velocity=0))
                        except Exception:
                            pass
                    self._midi_note_counts.clear()
            except Exception:
                pass
        with self._mistake_lock:
            self._mistake_key_map.clear()
            self._mistake_key_ref_counts.clear()
            self._mistake_stale_releases.clear()
        with self.lock:
            for k in list(self.active_keys.keys()):
                if self.active_keys.get(k, False) and self.keyboard:
                    base_key, _ = get_keyboard_parts(k)
                    if base_key:
                        try:
                            self.keyboard.release(base_key)
                        except Exception:
                            pass
            self.active_keys.clear()
            self._active_midi_notes.clear()

    def play_chord(self, chord):
        if not chord:
            return
        for k in chord:
            self.press_key(k)

    def release_chord(self, chord):
        if not chord:
            return
        for k in reversed(chord):
            self.release_key(k)

    def _release_active_chord(self, chord, ctrl=False):
        """Emergency/immediate release used by stop, restart and song changes."""
        if not chord:
            return
        if self.mode == 2:
            for key in chord:
                self._record_event([key], "release")
                self.release_key(key)
        else:
            self._record_event(chord, "release", ctrl=ctrl)
            self.release_chord(chord)

    def _wait_pedal_release(self, timeout=10.0):
        """Wait for pedal-up; retain its exact edge timestamp for note release."""
        started = time.perf_counter()
        while (self.hold_star and self.playing
                and not self.restart and not self.freeze_note):
            if time.perf_counter() - started > timeout:
                logger.warning(f"hold_star timeout ({timeout}s) — force release")
                self._set_pedal_state(False)
                break
            time.sleep(0.002)

    def _frozen_loop(self, chord, no_ctrl, with_ctrl):
        """
        Пока freeze включён: держим note_index на месте.
        Педаль ↓ → нажать текущий аккорд (можно много раз).
        Педаль ↑ → отпустить.
        Выход — только если пользователь снял freeze / skip / restart /
        stop / сменил песню.
        """
        _song = self.song
        _idx = self.note_index
        _was_holding = False
        active_delays = {}
        while (self.freeze_note and self.playing
                and not self.restart and not self.is_playback
                and self.skip_notes == 0
                and self.song is _song
                and self.note_index == _idx):
            if self.hold_star and not _was_holding:
                press_generation = self._pedal_pressed_generation
                if self.mode != 2:
                    self._record_event(chord, "press", ctrl=bool(with_ctrl))
                active_delays = self._press_chord_groups(
                    no_ctrl, with_ctrl, pedal_bound=True,
                    cancel_fn=lambda: not self.playing or self.restart,
                )
                # The pedal may have gone up while a delayed note was waiting.
                # Finish that old cycle before reacting to a quick new press.
                if self._pedal_generation != press_generation:
                    if active_delays:
                        if self.mode == 2:
                            self._release_chord_with_delays(
                                active_delays,
                                release_origin=self._get_pedal_release_time(press_generation),
                            )
                        else:
                            self._release_active_chord(
                                list(active_delays), ctrl=bool(with_ctrl)
                            )
                    active_delays = {}
                    _was_holding = False
                    continue
            elif not self.hold_star and _was_holding and active_delays:
                if self.mode == 2:
                    self._release_chord_with_delays(
                        active_delays,
                        release_origin=self._get_pedal_release_time(press_generation),
                    )
                else:
                    self._record_event(chord, "release", ctrl=bool(with_ctrl))
                    for _key in active_delays:
                        self.release_key(_key)
                active_delays = {}
                _was_holding = False
                continue
            _was_holding = self.hold_star
            time.sleep(0.01)
        # On leaving freeze/stop, never strand a key while the pedal is held.
        if active_delays:
            self._release_active_chord(
                list(active_delays), ctrl=bool(with_ctrl)
            )
        self._force_release_all = False

    def _force_release_everything(self):
        """
        Немедленно отпускает АБСОЛЮТНО ВСЁ:
        Ctrl, все обычные ноты, все MIDI-ноты, все голоса audio.
        Вызывается из listener-потока в момент отпускания педали.
        """
        if self._ctrl_active and self.keyboard:
            try:
                self.keyboard.release(Key.ctrl_l)
            except Exception:
                pass
            try:
                self.keyboard.release(Key.ctrl)
            except Exception:
                pass
        self._ctrl_active = False
        with self._mistake_lock:
            for source_key in self._mistake_key_map:
                self._mistake_stale_releases[source_key] = (
                    self._mistake_stale_releases.get(source_key, 0) + 1
                )
            self._mistake_key_map.clear()
            self._mistake_key_ref_counts.clear()
        with self.lock:
            for k in list(self.active_keys.keys()):
                if self.active_keys.get(k, False) and self.keyboard:
                    base_key, _ = get_keyboard_parts(k)
                    if base_key:
                        try:
                            self.keyboard.release(base_key)
                        except Exception:
                            pass
                self.active_keys[k] = False
        if self.audio_enabled and self.audio_player:
            try:
                self.audio_player.all_notes_off()
            except Exception:
                pass
        if self.midi_out_enabled and HAS_MIDI_OUT and self.midi_port:
            try:
                with self._midi_lock:
                    for note in list(self._midi_note_counts.keys()):
                        try:
                            self.midi_port.send(mido.Message("note_off", note=note, velocity=0))
                        except Exception:
                            pass
                    self._midi_note_counts.clear()
            except Exception:
                pass

    def _pedal_watchdog(self):
        """Poll physical pedal state through WinAPI on Windows only.

        On Linux and macOS the existing pynput listener receives both pedal
        key-down and key-up events and updates the same pedal state directly.
        """
        if os.name != "nt":
            logger.info("Pedal state is tracked by the pynput listener on this platform.")
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
        except Exception as e:
            logger.error(f"pedal watchdog: no ctypes: {e}")
            return

        KNOWN_VK = {
            '-': 0xBD, '=': 0xBB, '[': 0xDB, ']': 0xDD,
            ';': 0xBA, "'": 0xDE, ',': 0xBC, '.': 0xBE, '/': 0xBF,
            '\\': 0xDC, '`': 0xC0,
        }

        def _vk_for(pk):
            if pk in KNOWN_VK:
                return KNOWN_VK[pk]
            if len(pk) != 1:
                return None
            if 'a' <= pk.lower() <= 'z':
                return ord(pk.upper())
            if '0' <= pk <= '9':
                return ord(pk)
            try:
                vk = user32.VkKeyScanA(ord(pk)) & 0xFF
                return vk if vk > 0 else None
            except Exception:
                return None

        _cached_keys = frozenset()
        _cached_vk = {}
        logger.info("pedal watchdog started")
        while True:
            try:
                if not self.playing:
                    time.sleep(0.05)
                    continue

                current_keys = frozenset(self.pedal_keys)
                if current_keys != _cached_keys:
                    _cached_vk = {}
                    for pk in current_keys:
                        vk = _vk_for(pk)
                        if vk:
                            _cached_vk[pk] = vk
                    _cached_keys = current_keys

                any_down = False
                for vk in _cached_vk.values():
                    if user32.GetAsyncKeyState(vk) & 0x8000:
                        any_down = True
                        break

                if not any_down and self.hold_star:
                    logger.info("pedal watchdog: physical release detected")
                    self._set_pedal_state(False)
                elif any_down and not self.hold_star:
                    self._set_pedal_state(True)

                time.sleep(0.01)
            except Exception as e:
                logger.error(f"pedal watchdog loop error: {e}")
                time.sleep(0.1)


    def _release_ctrl(self):
        """
        Отпускает Ctrl ТОЛЬКО если мы его сами нажимали (_ctrl_active == True).
        Не трогает Ctrl, если это была обычная нота — чтобы не слать
        фантомные keyup-события, которые рвут состояние модификаторов в ОС.
        """
        if self._ctrl_active and self.keyboard:
            try:
                self.keyboard.release(Key.ctrl_l)
            except Exception:
                pass
            try:
                self.keyboard.release(Key.ctrl)
            except Exception:
                pass
        self._ctrl_active = False

    def _reset_ctrl_state(self):
        self._ctrl_pending = False
        self._release_ctrl()

    def _log_play_start(self):
        self._play_start_time = time.time()

    def _log_play_end(self):
        if self._play_start_time is None:
            return
        dur = time.time() - self._play_start_time
        self._play_start_time = None
        if dur < 1.0:
            return
        entry = {
            "name": self.song_name or "?",
            "start": datetime.now().isoformat(),
            "duration": round(dur, 1),
        }
        self.play_history.append(entry)
        save_history(self.play_history)

    def next_song(self):
        n = len(self.playlist)
        if n == 0:
            return
        with self.lock:
            self._log_play_end()
            old = self.song_index
            found = False
            for _ in range(n):
                self.song_index = (self.song_index + 1) % n
                if self.playlist[self.song_index][1]:
                    self.song_name, self.song = self.playlist[self.song_index]
                    self.note_index = 0
                    self.frozen_note_index = 0
                    self.progress = 0
                    self._reset_ctrl_state()
                    self._apply_song_profile()
                    found = True
                    break
            if not found:
                self.song_index = old
                return
        # Синхронизируем транспоз вне блокировки (может спать)
        if self.current_transpose != self.initial_transpose:
            self._handle_transpose(self.initial_transpose)
        self._gui_update()

    def _apply_song_profile(self):
        p = self.song_profiles.get(self.song_name)
        self.initial_transpose = 0
        if not p:
            return
        self.mode = int(p.get("mode", self.mode))
        self.bpm = normalize_bpm(p.get("bpm", self.bpm))
        self.speed = float(p.get("speed", self.speed))
        # Не трогаем current_transpose — он отражает состояние игры
        
    def _play_latest_recording(self):
        if not self.recordings_index:
            return
        latest = max(self.recordings_index, key=lambda e: e.get('date', ''))
        json_path = os.path.join(RECORDINGS_DIR, latest.get('json_file', ''))
        if not os.path.exists(json_path):
            return
        if self.load_recording(json_path):
            self.start_playback()

    def start_recording(self):
        with self._recording_lock:
            if self.is_recording:
                return
            self.is_recording = True
            self.recording_events = []
            self.recording_start_time = time.perf_counter()
            self.recording_song_name = self.song_name
        self._gui_update()

    def _append_recording_event(self, key, action, ctrl=False):
        if not isinstance(key, str) or not key or action not in {"press", "release"}:
            return False
        with self._recording_lock:
            if not self.is_recording or self.recording_start_time is None:
                return False
            elapsed = max(0.0, time.perf_counter() - self.recording_start_time)
            self.recording_events.append({
                "time": round(elapsed, 3),
                "key": key,
                "action": action,
                "ctrl": bool(ctrl),
            })
            return True

    def stop_recording(self, custom_name=None):
        with self._recording_lock:
            if not self.is_recording:
                return
            end_time = (
                max(0.0, time.perf_counter() - self.recording_start_time)
                if self.recording_start_time is not None
                else 0.0
            )
            captured = list(self.recording_events)
            recording_name = self.recording_song_name
            self.is_recording = False
            self.recording_events = []
            self.recording_start_time = None

        events = finalize_recording_events(captured, end_time)
        if events:
            saved_name = self._save_recording(
                custom_name or recording_name, events
            )
            if saved_name is None:
                logger.error("Recording was captured but could not be saved.")
        self._gui_update()

    def _save_recording(self, name, events):
        try:
            events = normalize_recording_events(events)
        except (TypeError, ValueError) as exc:
            logger.error("Invalid recording events: %s", exc)
            return None
        if not events:
            return None

        final_name = self._unique_recording_name(name)
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        timestamp = datetime.now()
        stamp = timestamp.strftime("%Y%m%d_%H%M%S_%f")
        safe = re.sub(r"[^\w\-]", "_", final_name).strip("_")[:100] or "Recording"
        json_path = os.path.join(RECORDINGS_DIR, f"{safe}_{stamp}.json")
        midi_path = os.path.join(RECORDINGS_DIR, f"{safe}_{stamp}.mid")
        data = {
            "song_name": final_name,
            "start_time": timestamp.isoformat(),
            "mode": self.mode,
            "min_delay": self.min_note_delay,
            "max_delay": self.max_note_delay,
            "events": events,
        }

        try:
            atomic_write_json(json_path, data)
        except Exception as exc:
            logger.error("Save recording error: %s", exc)
            return None

        midi_name = None
        midi_temp = midi_path + ".tmp"
        if HAS_MIDI and self.export_recording_to_midi(events, midi_temp):
            try:
                os.replace(midi_temp, midi_path)
                midi_name = os.path.basename(midi_path)
            except OSError as exc:
                logger.warning("Could not finalize MIDI sidecar: %s", exc)
        try:
            os.remove(midi_temp)
        except OSError:
            pass

        entry = {
            "name": final_name,
            "json_file": os.path.basename(json_path),
            "midi_file": midi_name,
            "date": timestamp.isoformat(),
            "favorite": False,
            "duration": round(max(event["time"] for event in events), 2),
        }
        self.recordings_index.append(entry)
        if not self.save_recordings_index():
            self.recordings_index.pop()
            for path in (json_path, midi_path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            return None
        return final_name

    def save_recording_events(self, name, events):
        return self._save_recording(name, events)

    def update_recording_events(self, json_filename, events):
        """Replace an existing recording safely, rolling back all files on failure."""
        json_path = None
        json_temp = None
        midi_path = None
        midi_temp = None
        old_data = None
        old_midi_bytes = None
        entry = None
        old_entry = None
        try:
            safe_json = _safe_archive_filename(str(json_filename), ".json")
            normalized = normalize_recording_events(events)
            if not normalized:
                return False
            json_path = os.path.join(RECORDINGS_DIR, safe_json)
            if not os.path.isfile(json_path):
                return False

            entry = next(
                (
                    item for item in self.recordings_index
                    if item.get("json_file") == safe_json
                ),
                None,
            )
            if entry is None:
                return False

            with open(json_path, "r", encoding="utf-8") as source:
                old_data = json.load(source)
            if not isinstance(old_data, dict):
                return False

            midi_filename = entry.get("midi_file")
            if midi_filename:
                midi_filename = _safe_archive_filename(
                    str(midi_filename), ".mid"
                )
            elif HAS_MIDI:
                midi_filename = os.path.splitext(safe_json)[0] + ".mid"

            midi_path = (
                os.path.join(RECORDINGS_DIR, midi_filename)
                if midi_filename
                else None
            )
            # Without a MIDI encoder, an existing sidecar cannot be kept in
            # sync with edited notes. Preserve it until the index commits, then
            # detach and remove it. If saving fails, the original sidecar stays.
            can_update_midi = bool(HAS_MIDI and midi_path)
            midi_temp = (
                midi_path + ".editing.tmp" if can_update_midi else None
            )
            json_temp = json_path + ".editing.tmp"

            if midi_path and os.path.isfile(midi_path):
                with open(midi_path, "rb") as source:
                    old_midi_bytes = source.read()

            if midi_temp and not self.export_recording_to_midi(
                normalized, midi_temp
            ):
                return False

            updated_data = dict(old_data)
            updated_data["events"] = normalized
            updated_data["edited_at"] = datetime.now().isoformat()
            updated_data["song_name"] = str(
                entry.get("name") or old_data.get("song_name") or "Recording"
            )
            old_entry = dict(entry)

            # Prepare the new JSON before replacing either live file.
            atomic_write_json(json_temp, updated_data)
            if midi_temp and midi_path:
                os.replace(midi_temp, midi_path)
            os.replace(json_temp, json_path)

            if midi_path:
                entry["midi_file"] = (
                    os.path.basename(midi_path) if can_update_midi else None
                )
            entry["duration"] = round(
                max(event["time"] for event in normalized), 2
            )
            entry["date"] = datetime.now().isoformat()
            if self.save_recordings_index():
                if midi_path and not can_update_midi:
                    try:
                        os.remove(midi_path)
                    except FileNotFoundError:
                        pass
                    except OSError as cleanup_error:
                        logger.warning(
                            "Could not remove stale MIDI sidecar %s: %s",
                            midi_path,
                            cleanup_error,
                        )
                return True

            raise OSError("Could not save the recordings index.")

        except Exception as exc:
            logger.exception(
                "Could not update recording %s: %s", json_filename, exc
            )
            if entry is not None and old_entry is not None:
                for field in list(entry):
                    if field not in old_entry:
                        entry.pop(field, None)
                entry.update(old_entry)
            # Restore the original recording and sidecar whenever a replacement
            # has started. A rollback failure is logged and never hidden.
            if json_path and old_data is not None:
                try:
                    atomic_write_json(json_path, old_data)
                except Exception:
                    logger.exception("Could not roll back recording JSON.")
            if midi_path:
                try:
                    if old_midi_bytes is None:
                        if os.path.exists(midi_path):
                            os.remove(midi_path)
                    else:
                        restore_temp = midi_path + ".rollback.tmp"
                        with open(restore_temp, "wb") as target:
                            target.write(old_midi_bytes)
                            target.flush()
                            os.fsync(target.fileno())
                        os.replace(restore_temp, midi_path)
                except Exception:
                    logger.exception("Could not roll back recording MIDI.")
            return False
        finally:
            for temporary in (json_temp, midi_temp):
                if temporary:
                    try:
                        os.remove(temporary)
                    except OSError:
                        pass

    def export_recording_to_midi(self, events, filename):
        if not HAS_MIDI or not events:
            return False
        try:
            midi = MIDIFile(1)
            track, channel = 0, 0
            midi.addTempo(track, 0, 60)
            for note, start_time, duration, velocity in recording_events_to_midi_notes(events):
                midi.addNote(track, channel, note, start_time, duration, velocity)
            with open(filename, "wb") as output:
                midi.writeFile(output)
            return os.path.isfile(filename) and os.path.getsize(filename) > 0
        except Exception as e:
            logger.error("MIDI export error: %s", e)
            return False

    def load_recording(self, filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as source:
                data = json.load(source)
            if not isinstance(data, dict):
                return False
            events = reconstruct_legacy_recording_events(
                data.get("events", [])
            )
            if not events:
                return False
            self.playback_events = finalize_recording_events(
                events,
                max(event["time"] for event in events),
            )
            return bool(self.playback_events)
        except Exception as e:
            logger.error("Load recording error: %s", e)
            return False

    def preview_recording(self, filepath, seconds=5.0):
        if self.is_playback:
            return False
        if not self.load_recording(filepath):
            return False
        self._preview_active = True
        self.start_playback(limit_seconds=seconds)
        return True

    def start_playback(self, limit_seconds=0, start_index=0):
        if self.is_playback or not self.playback_events:
            return
        try:
            requested_start = int(start_index)
        except (TypeError, ValueError):
            requested_start = 0
        self.playback_start_index = max(
            0, min(requested_start, len(self.playback_events) - 1)
        )
        self.is_playback = True
        self.playback_stop = False
        self.playback_paused = False
        self.playback_elapsed = 0
        self.playback_limit = limit_seconds
        self.release_all()
        if not self._preview_active:
            activate_roblox_window()
        self.playback_thread = threading.Thread(target=self._playback_worker, daemon=True)
        self.playback_thread.start()
        self._gui_update()

    def stop_playback(self):
        if not self.is_playback:
            return
        self.playback_stop = True
        if self.playback_thread:
            self.playback_thread.join(0.5)
        self.is_playback = False
        self.release_all()
        self._preview_active = False
        self.playback_limit = 0
        self.playback_start_index = 0
        self._gui_update()

    def toggle_playback_pause(self):
        if not self.is_playback:
            return
        self.playback_paused = not self.playback_paused
        self.playback_pause_time = (
            time.perf_counter() if self.playback_paused else 0.0
        )
        # The worker accounts for the complete blocked interval. Updating the
        # elapsed time here as well would double-count pauses.
        self._gui_update()

    def _playback_worker(self):
        def finish_playback():
            try:
                self.release_all()
            except Exception:
                logger.exception("Could not release all keys after timed playback")

            self.is_playback = False
            self.playback_paused = False
            self.playback_pause_time = 0.0
            self.playback_limit = 0
            self._preview_active = False
            self.playback_start_index = 0
            try:
                self._gui_update()
            except Exception:
                logger.exception("Could not refresh the UI after timed playback")

        try:
            scheduled_events = build_timed_playback_schedule(
                self.playback_events,
                speed=getattr(self, "speed", 1.0),
                start_index=getattr(self, "playback_start_index", 0),
                limit_seconds=getattr(self, "playback_limit", 0),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            logger.warning("Invalid playback event schedule: %s", exc)
            scheduled_events = []

        if not scheduled_events:
            finish_playback()
            return

        # The selected event is rebased to zero by the shared core timeline.
        # perf_counter keeps deadlines monotonic and avoids wall-clock jumps.
        start = time.perf_counter()
        self.playback_elapsed = 0

        try:
            for scheduled in scheduled_events:
                if self.playback_stop:
                    break

                action = scheduled.action
                target = start + scheduled.deadline_seconds + self.playback_elapsed
                while not self.playback_stop:
                    must_wait = should_wait_for_timed_event(
                        action,
                        auto_play_no_pedal=bool(
                            getattr(self, "auto_play_no_pedal", True)
                        ),
                        pedal_down=bool(getattr(self, "hold_star", False)),
                        playback_paused=bool(
                            getattr(self, "playback_paused", False)
                        ),
                        frozen=bool(getattr(self, "freeze_note", False)),
                    )
                    if must_wait:
                        wait_started = time.perf_counter()
                        while (
                            not self.playback_stop
                            and should_wait_for_timed_event(
                                action,
                                auto_play_no_pedal=bool(
                                    getattr(self, "auto_play_no_pedal", True)
                                ),
                                pedal_down=bool(getattr(self, "hold_star", False)),
                                playback_paused=bool(
                                    getattr(self, "playback_paused", False)
                                ),
                                frozen=bool(getattr(self, "freeze_note", False)),
                            )
                        ):
                            time.sleep(0.01)

                        waited = max(0.0, time.perf_counter() - wait_started)
                        self.playback_elapsed += waited
                        target += waited
                        continue

                    remaining = target - time.perf_counter()
                    if remaining <= 0:
                        break
                    if remaining > 0.003:
                        # Sleep while the deadline is still far enough away,
                        # leaving the final 3 ms for a high-resolution wait.
                        time.sleep(min(0.005, remaining - 0.002))
                        continue

                    # Normal sleep granularity can exceed the remaining MIDI event
                    # interval on Windows. Spin only for this short final window
                    # and keep checking pause/pedal/freeze controls.
                    must_wait = should_wait_for_timed_event(
                        action,
                        auto_play_no_pedal=bool(
                            getattr(self, "auto_play_no_pedal", True)
                        ),
                        pedal_down=bool(getattr(self, "hold_star", False)),
                        playback_paused=bool(
                            getattr(self, "playback_paused", False)
                        ),
                        frozen=bool(getattr(self, "freeze_note", False)),
                    )
                    if must_wait:
                        continue
                    if time.perf_counter() >= target:
                        break

                if self.playback_stop:
                    break

                chord_str = scheduled.key
                if action == "press":
                    ctrl_event = scheduled.ctrl
                    if ctrl_event:
                        if self.keyboard:
                            try:
                                self.keyboard.press(Key.ctrl_l)
                                self._ctrl_active = True
                            except Exception as exc:
                                self._ctrl_active = False
                                logger.error("Playback Ctrl press error: %s", exc)
                        else:
                            self._ctrl_active = True

                    try:
                        for key in chord_str:
                            self.press_key(key)
                    finally:
                        # Ctrl modifies the key-down event only and must not
                        # affect later notes in the timeline.
                        if ctrl_event:
                            self._release_ctrl()
                elif action == "release":
                    for key in chord_str:
                        self.release_key(key)


        except Exception:
            logger.exception("Timed playback worker failed while sending a key event")
        finally:
            finish_playback()

    def _record_event(self, chord, action, ctrl=False):
        if chord:
            self._append_recording_event("".join(chord), action, ctrl=ctrl)

    def _next_note_pos(self, idx):
        if idx < 0:
            idx = 0
        if idx >= len(self.song):
            return idx
        if self.song[idx] == TRANSPOSE_START:
            end = self.song.find(TRANSPOSE_END, idx)
            return end + 1 if end != -1 else idx + 1
        if self.song[idx] == '[':
            end = self.song.find(']', idx)
            return end + 1 if end != -1 else idx + 1
        return idx + 1

    def _prev_note_pos(self, idx):
        i = idx - 1
        while i >= 0 and self.song[i].isspace():
            i -= 1
        if i < 0:
            return 0
        if self.song[i] == TRANSPOSE_END:
            start = self.song.rfind(TRANSPOSE_START, 0, i)
            return start if start != -1 else i
        if self.song[i] == ']':
            start = self.song.rfind('[', 0, i)
            return start if start != -1 else i
        return i



    def play_song(self):
        time.sleep(0.5)
        current_chord = None
        current_note_delays = {}
        while True:
            try:
                if self.song.startswith(TIMED_MARKER):
                    time.sleep(0.1)
                    continue

                if self.is_playback:
                    if current_chord:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    self._release_ctrl()
                    time.sleep(0.05)
                    continue
                if self.overlay_window:
                    self.overlay_window.update_notes(self.song, self.note_index)
                if self.restart:
                    self.restart = False
                    self.note_index = 0
                    self.frozen_note_index = 0
                    self.progress = 0
                    if current_chord:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    self.release_all()
                    if self.current_transpose != self.initial_transpose:
                        self._handle_transpose(self.initial_transpose)
                    self._gui_update()
                    continue
                if not self.playing:
                    if current_chord:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    self._release_ctrl()
                    time.sleep(0.05)
                    continue
                if self.note_index >= len(self.song):
                    self.playing = False
                    self.progress = 100
                    if current_chord:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    self._release_ctrl()
                    if self.current_transpose != self.initial_transpose:
                        self._handle_transpose(self.initial_transpose)
                    self._log_play_end()
                    self._gui_update()
                    time.sleep(0.3)
                    continue
                char = self.song[self.note_index]
                if char.isspace():
                    self.note_index += 1
                    continue
                if self.skip_notes != 0:
                    delta = self.skip_notes
                    self.skip_notes = 0
                    pos = self.note_index
                    if delta > 0:
                        for _ in range(delta):
                            pos = self._next_note_pos(pos)
                            if pos >= len(self.song):
                                break
                    else:
                        for _ in range(-delta):
                            pos = self._prev_note_pos(pos)
                            if pos <= 0:
                                break
                    self.note_index = max(0, min(pos, len(self.song)))
                    self._gui_update()
                    continue
                # Ctrl-маркер '~': следующая одиночная нота играется с Ctrl
                if char == '~':
                    self._ctrl_pending = True
                    self.note_index += 1
                    self._gui_update()
                    continue
                if char == TRANSPOSE_START:
                    end = self.song.find(TRANSPOSE_END, self.note_index)
                    if end == -1:
                        self.note_index += 1
                        continue
                    try:
                        target = int(self.song[self.note_index + 1:end])
                    except ValueError:
                        target = None
                    self.note_index = end + 1
                    if self.playing and not self.freeze_note:
                        self._handle_transpose(target)
                    if self.song:
                        self.progress = int(self.note_index * 100 / len(self.song))
                    self._gui_update()
                    continue
                if not (self.hold_star or self.auto_play_no_pedal):
                    time.sleep(0.005)
                    continue
                # ── Разбор ноты/аккорда + `~`-маркеров внутри ──
                no_ctrl = []
                with_ctrl = []
                if char == '[':
                    end = self.song.find(']', self.note_index)
                    if end == -1:
                        chord, next_idx = [char], self.note_index + 1
                        no_ctrl = list(chord)
                    else:
                        raw_chord = ''.join(self.song[self.note_index + 1:end].split())
                        was_pending = self._ctrl_pending
                        self._ctrl_pending = False
                        if was_pending:
                            # ~ перед [, нетипичный случай — весь аккорд с Ctrl
                            with_ctrl = [c for c in raw_chord
                                            if c != '~' and is_valid_key(c)]
                        else:
                            pending = False
                            for ch in raw_chord:
                                if ch == '~':
                                    pending = True
                                    continue
                                if not is_valid_key(ch):
                                    continue
                                if pending:
                                    with_ctrl.append(ch)
                                    pending = False
                                else:
                                    no_ctrl.append(ch)
                        chord = no_ctrl + with_ctrl
                        next_idx = end + 1
                else:
                    was_pending = self._ctrl_pending
                    self._ctrl_pending = False
                    if not is_valid_key(char):
                        chord, next_idx = [], self.note_index + 1
                    else:
                        chord, next_idx = [char], self.note_index + 1
                        if was_pending:
                            with_ctrl = [char]
                        else:
                            no_ctrl = [char]

                if not chord:
                    self.note_index = next_idx
                    continue

                # F6: не начинаем новый аккорд автоматически,
                # но даём играть его вручную через педаль.
                if self.freeze_note and self.playing and not self.restart:
                    self._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue

                pedal_was_down = bool(self.hold_star)
                pedal_generation = self._pedal_generation
                pedal_cycle_generation = self._pedal_pressed_generation if pedal_was_down else None
                no_pedal_deadline = None
                no_pedal_tap_seconds = None
                if self.auto_play_no_pedal and not pedal_was_down:
                    beat_interval, no_pedal_tap_seconds = no_pedal_timing(
                        self.bpm, self.speed
                    )
                    no_pedal_deadline = time.perf_counter() + beat_interval
                self._current_chord_ctrl = bool(with_ctrl)
                if self.mode != 2:
                    self._record_event(chord, "press", ctrl=bool(with_ctrl))

                current_note_delays = self._press_chord_groups(
                    no_ctrl, with_ctrl, pedal_bound=pedal_was_down
                )
                if not current_note_delays:
                    if self.freeze_note and self.playing and not self.restart:
                        self._frozen_loop(chord, no_ctrl, with_ctrl)
                        continue
                    self._force_release_all = False
                    self.note_index = next_idx
                    if self.song:
                        self.progress = int(self.note_index * 100 / len(self.song))
                    self._gui_update()
                    continue

                current_chord = list(current_note_delays)
                if self._force_release_all:
                    self._force_release_all = False
                    self._release_active_chord(
                        current_chord, ctrl=self._current_chord_ctrl
                    )
                    current_chord = None
                    current_note_delays = {}
                    self.note_index = next_idx
                    self._gui_update()
                    continue

                self._release_ctrl()
                # Pedal-triggered note timing is independent of the no-pedal BPM timer.
                wait_cancelled = lambda: (
                    (not self.playing) or self.restart
                    or self.freeze_note or self.hold_star
                    or self._force_release_all
                    or self._pedal_generation != pedal_generation
                )
                if self.hold_star and not (
                    pedal_was_down and self._pedal_generation != pedal_generation
                ):
                    if not pedal_was_down:
                        pedal_cycle_generation = self._pedal_pressed_generation
                    pedal_was_down = True
                    self._wait_pedal_release(timeout=10.0)
                elif self.auto_play_no_pedal and not pedal_was_down:
                    if no_pedal_deadline is None:
                        beat_interval, no_pedal_tap_seconds = no_pedal_timing(
                            self.bpm, self.speed
                        )
                        no_pedal_deadline = time.perf_counter() + beat_interval

                    # BPM sets the gap between note starts. It must not hold
                    # the keyboard key for the whole beat.
                    tap_deadline = min(
                        no_pedal_deadline,
                        time.perf_counter() + float(no_pedal_tap_seconds or 0.0),
                    )
                    self._wait_until(tap_deadline, wait_cancelled)

                    if self.hold_star:
                        pedal_cycle_generation = self._pedal_pressed_generation
                        pedal_was_down = True
                        self._wait_pedal_release(timeout=10.0)
                    elif (
                        self._pedal_generation != pedal_generation
                        and self._pedal_released_at is not None
                    ):
                        pedal_cycle_generation = self._pedal_pressed_generation
                        pedal_was_down = True
                    else:
                        if current_chord:
                            self._release_active_chord(
                                current_chord, ctrl=self._current_chord_ctrl
                            )
                            current_chord = None
                            current_note_delays = {}

                        # Wait the remainder of the beat only after releasing
                        # the note, so the tempo controls rhythm rather than hold.
                        self._wait_until(no_pedal_deadline, wait_cancelled)
                        if self.hold_star:
                            pedal_cycle_generation = self._pedal_pressed_generation
                            pedal_was_down = True
                            self._wait_pedal_release(timeout=10.0)
                        elif (
                            self._pedal_generation != pedal_generation
                            and self._pedal_released_at is not None
                        ):
                            pedal_cycle_generation = self._pedal_pressed_generation
                            pedal_was_down = True

                if self._force_release_all:
                    self._force_release_all = False

                if current_chord:
                    if self.mode == 2:
                        release_origin = (
                            self._get_pedal_release_time(pedal_cycle_generation)
                            if pedal_was_down and pedal_cycle_generation is not None
                            else None
                        )
                        if release_origin is None:
                            release_origin = time.perf_counter()
                        self._release_chord_with_delays(
                            current_note_delays,
                            release_origin=release_origin,
                        )
                    else:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                    current_chord = None
                    current_note_delays = {}
                # F6 нажали посреди аккорда: аккорд доиграл и отпустился,
                # но позицию НЕ двигаем — входим в ручной режим.
                if self.freeze_note and self.playing and not self.restart:
                    self._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue
                self.note_index = next_idx
                    
                if self.song:
                    self.progress = int(self.note_index * 100 / len(self.song))
                self._gui_update()

            except Exception as e:
                logger.error(f"Main loop error: {e}")
                # Гарантированно отпускаем всё, чтобы не залип ни Ctrl, ни нота
                if current_chord:
                    try:
                        self._release_active_chord(
                            current_chord, ctrl=self._current_chord_ctrl
                        )
                    except Exception:
                        pass
                    current_chord = None
                    current_note_delays = {}
                self._release_ctrl()
                time.sleep(0.05)

    def _prepare_playback_target(self, from_hotkey=False):
        """Keep GUI-started notes from being typed into AstraKeys itself."""
        if os.name == "nt" or from_hotkey:
            if os.name == "nt":
                activate_roblox_window()
            return True
        if activate_roblox_window():
            return True
        message = (
            "Не удалось переключить фокус на окно Roblox. Установите wmctrl или "
            "xdotool (Linux) либо разрешите управление приложениями для AstraKeys "
            "в настройках macOS. Запуск остановлен, чтобы ноты не попали в окно AstraKeys."
            if tr_obj.lang == "ru"
            else "AstraKeys could not focus the Roblox window. Install wmctrl or "
            "xdotool (Linux), or allow application control for AstraKeys in macOS "
            "Privacy settings. Playback was not started, so notes cannot be typed "
            "into the AstraKeys window."
        )
        self.input_warning.emit(message)
        return False

    def toggle_play_smart(self, from_hotkey=False):
        if self.song.startswith(TIMED_MARKER):
            if self.is_playback:
                # F1 is a pause/resume control for timed notes, not a restart.
                # The Stop button / F9 remains the explicit way to cancel playback.
                self.toggle_playback_pause()
                return
            content = self.song[len(TIMED_MARKER):]
            events = parse_timed_note_text(content)
            if events:
                if not self._prepare_playback_target(from_hotkey=from_hotkey):
                    return
                self.playback_events = events
                self._preview_active = False
                self.start_playback(start_index=self.playback_start_index)
                return
            logger.warning("Timed song but no events parsed — fallback to text engine")
        if not self.playing:
            if not self._prepare_playback_target(from_hotkey=from_hotkey):
                return
            self._log_play_start()
            self.current_transpose = self.initial_transpose
            self._reset_ctrl_state()
            if self.note_index >= len(self.song):
                self.note_index = 0
                self.progress = 0
        self.playing = not self.playing

    def listen_keys(self):
        pressed = set()
        held_key_state = KeyboardKeyState()

        def _key_identity(key):
            virtual_key = getattr(key, "vk", None)
            try:
                if virtual_key is not None:
                    return ("vk", int(virtual_key))
            except (TypeError, ValueError, OverflowError):
                pass
            name = getattr(key, "name", None)
            if name:
                return ("name", str(name).lower())
            return ("char", getattr(key, "char", None))

        def _normalized_key_char(key):
            return normalize_keyboard_char(
                getattr(key, "char", None),
                getattr(key, "vk", None),
                shift_pressed=("shift" in pressed),
                windows=(os.name == "nt"),
            )

        def _base_name(key):
            try:
                name = getattr(key, "name", None)
                if name:
                    return name.lower()
            except Exception:
                pass
            ch = _normalized_key_char(key)
            return ch.lower() if ch else None

        def on_press(key):
            try:
                # Модификаторы
                if key == Key.ctrl_l or key == Key.ctrl_r:
                    pressed.add('ctrl'); return
                if key == Key.alt_l or key == Key.alt_r:
                    pressed.add('alt'); return
                if key == Key.shift_l or key == Key.shift_r:
                    pressed.add('shift'); return

                key_char = _normalized_key_char(key)
                base = _base_name(key)
                if base is None:
                    return
                held_key_state.press(_key_identity(key), key_char, base)
                pressed.add(base)

                matched_action = None
                for action, combo in self.hotkeys.items():
                    if not combo:
                        continue
                    combo_parts = combo.lower().split("+")
                    main = combo_parts[-1]
                    req_ctrl = "ctrl" in combo_parts
                    req_alt = "alt" in combo_parts
                    req_shift = "shift" in combo_parts
                    if main != base:
                        continue
                    if req_ctrl != ('ctrl' in pressed):
                        continue
                    if req_alt != ('alt' in pressed):
                        continue
                    if req_shift != ('shift' in pressed):
                        continue
                    matched_action = action
                    break

                if matched_action == "toggle_play":
                    self.toggle_play_smart(from_hotkey=True)
                    self._gui_update()
                elif matched_action == "restart":
                    self.restart = True
                elif matched_action == "skip_fwd":
                    self.skip_notes += 25
                elif matched_action == "skip_back":
                    self.skip_notes -= 25
                elif matched_action == "pause_playback":
                    self.toggle_playback_pause()
                elif matched_action == "freeze":
                    self.freeze_note = not self.freeze_note
                    self._gui_update()
                elif matched_action == "next_mode":
                    self.mode = 2 if self.mode == 1 else 1
                    self.save_app_settings()
                    self._gui_update()
                elif matched_action == "next_song":
                    self.next_song()
                elif matched_action == "stop":
                    self._log_play_end()
                    self.playing = False
                    self.freeze_note = False
                    self.hold_star = False
                    self.stop_playback()
                    self.release_all()
                    self._gui_update()
                elif matched_action == "last_rec":
                    self._play_latest_recording()
                elif matched_action == "record":
                    if self.is_recording:
                        self.stop_recording()
                    else:
                        self.start_recording()
                    self._gui_update()
                elif matched_action == "speed_up":
                    self.speed = min(2.0, self.speed + 0.05)
                    self._gui_update()
                elif matched_action == "speed_down":
                    self.speed = max(0.5, self.speed - 0.05)
                    self._gui_update()
                elif key_char is not None and key_char in self.pedal_keys:
                    self._set_pedal_state(True)
                else:
                    if key_char and len(key_char) == 1 and is_valid_key(key_char):
                        self._append_recording_event(key_char, "press")
            except Exception as e:
                logger.error(f"on_press error: {e}")

        def on_release(key):
            try:
                if key == Key.ctrl_l or key == Key.ctrl_r:
                    pressed.discard('ctrl'); return
                if key == Key.alt_l or key == Key.alt_r:
                    pressed.discard('alt'); return
                if key == Key.shift_l or key == Key.shift_r:
                    pressed.discard('shift'); return

                stored_key = held_key_state.release(_key_identity(key))
                if stored_key is None:
                    key_char = _normalized_key_char(key)
                    base = _base_name(key)
                else:
                    key_char, base = stored_key
                if base:
                    pressed.discard(base)

                if key_char is not None and key_char in self.pedal_keys:
                    self._set_pedal_state(False)
                else:
                    if key_char and len(key_char) == 1 and is_valid_key(key_char):
                        self._append_recording_event(key_char, "release")
            except Exception as e:
                logger.error(f"on_release error: {e}")

        try:
            with Listener(on_press=on_press, on_release=on_release) as listener:
                listener.join()
        except Exception as e:
            logger.error(f"Listener failed: {e}")



# ═══════════════════════════════════════════════════════════════════
#                     RECORDINGS MANAGER
# ═══════════════════════════════════════════════════════════════════

class RecordingsManagerDialog(QtWidgets.QDialog):
    def __init__(self, bot, parent=None):
        super().__init__(parent)
        self.bot = bot
        self.setWindowTitle(tr("recordings.title"))
        self.setMinimumSize(820, 560)
        self.init_ui()

    def init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        top_row = QtWidgets.QHBoxLayout()
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setPlaceholderText(tr("recordings.search"))
        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self.refresh_list)
        self.search_input.textChanged.connect(
            lambda _text: self._search_timer.start()
        )
        top_row.addWidget(self.search_input, 1)
        self.sort_combo = QtWidgets.QComboBox()
        self.sort_combo.addItems([
            tr("recordings.sort_new"),
            tr("recordings.sort_old"),
            tr("recordings.sort_az"),
            tr("recordings.sort_za"),
            tr("recordings.sort_dur"),
            tr("recordings.sort_fav"),
        ])
        self.sort_combo.currentIndexChanged.connect(self.refresh_list)
        top_row.addWidget(self.sort_combo)
        layout.addLayout(top_row)

        self.count_label = QtWidgets.QLabel()
        self.count_label.setObjectName("status_normal")
        layout.addWidget(self.count_label)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list_widget.currentRowChanged.connect(self._update_action_buttons)
        layout.addWidget(self.list_widget, 1)

        self.action_buttons = []
        action_group = QtWidgets.QGroupBox(tr("recordings.actions"))
        action_grid = QtWidgets.QGridLayout(action_group)
        action_grid.setContentsMargins(10, 12, 10, 10)
        action_grid.setHorizontalSpacing(8)
        action_grid.setVerticalSpacing(8)
        action_items = (
            (tr("recordings.preview"), self.preview_selected),
            (tr("recordings.favorite"), self.toggle_favorite),
            (tr("recordings.rename"), self.rename_selected),
            (tr("recordings.editor"), self.open_editor),
            (tr("recordings.delete"), self.delete_selected),
        )
        for position, (label, slot) in enumerate(action_items):
            button = HoverButton(label)
            button.setMinimumHeight(34)
            button.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            button.clicked.connect(slot)
            action_grid.addWidget(button, position // 3, position % 3)
            self.action_buttons.append(button)
        layout.addWidget(action_group)

        file_group = QtWidgets.QGroupBox(tr("recordings.file_actions"))
        file_grid = QtWidgets.QGridLayout(file_group)
        file_grid.setContentsMargins(10, 12, 10, 10)
        file_grid.setHorizontalSpacing(8)
        file_grid.setVerticalSpacing(8)
        file_items = (
            (tr("recordings.export_zip"), self.export_recordings_zip),
            (tr("recordings.import_zip"), self.import_recordings_zip),
            (tr("recordings.open_folder"), self.open_recordings_folder),
            (tr("recordings.clean"), self.clean_non_favorite),
        )
        for position, (label, slot) in enumerate(file_items):
            button = HoverButton(label)
            button.setMinimumHeight(32)
            button.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            button.clicked.connect(slot)
            file_grid.addWidget(button, position // 2, position % 2)
        layout.addWidget(file_group)

        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.button(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        ).setText(tr("ui.close"))
        close_box.rejected.connect(self.reject)
        layout.addWidget(close_box)
        self.refresh_list()

    @staticmethod
    def _safe_duration(value):
        try:
            duration = float(value)
        except (TypeError, ValueError, OverflowError):
            return 0.0
        return duration if math.isfinite(duration) and duration >= 0 else 0.0

    def refresh_list(self):
        selected_file = None
        current = self.list_widget.currentItem() if hasattr(self, "list_widget") else None
        if current is not None:
            selected_file = current.data(QtCore.Qt.ItemDataRole.UserRole)

        query = self.search_input.text().strip().casefold()
        sort_mode = self.sort_combo.currentIndex()
        indexed = [
            (index, entry)
            for index, entry in enumerate(self.bot.recordings_index)
            if isinstance(entry, dict)
        ]
        if query:
            indexed = [
                (index, entry)
                for index, entry in indexed
                if query in str(entry.get("name") or "").casefold()
            ]

        if sort_mode == 0:
            indexed.sort(key=lambda pair: str(pair[1].get("date", "")), reverse=True)
        elif sort_mode == 1:
            indexed.sort(key=lambda pair: str(pair[1].get("date", "")))
        elif sort_mode == 2:
            indexed.sort(key=lambda pair: str(pair[1].get("name", "")).casefold())
        elif sort_mode == 3:
            indexed.sort(
                key=lambda pair: str(pair[1].get("name", "")).casefold(),
                reverse=True,
            )
        elif sort_mode == 4:
            indexed.sort(
                key=lambda pair: self._safe_duration(pair[1].get("duration")),
                reverse=True,
            )
        elif sort_mode == 5:
            indexed.sort(
                key=lambda pair: (
                    not bool(pair[1].get("favorite", False)),
                    str(pair[1].get("date", "")),
                )
            )

        self.list_widget.setUpdatesEnabled(False)
        previous_blocked = self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            labels = []
            for _index, entry in indexed:
                name = str(entry.get("name") or "Untitled")
                date = str(entry.get("date") or "")
                favorite = "★" if entry.get("favorite", False) else "☆"
                duration = self._safe_duration(entry.get("duration"))
                has_midi = bool(entry.get("midi_file"))
                date_label = date[:16].replace("T", " ") if date else ""
                labels.append(
                    f"{favorite}  {'♪' if has_midi else ' '}  {name}   ·   "
                    f"{duration:.1f}s   ·   {date_label}"
                )
            self.list_widget.addItems(labels)
            for row, (_index, entry) in enumerate(indexed):
                self.list_widget.item(row).setData(
                    QtCore.Qt.ItemDataRole.UserRole,
                    str(entry.get("json_file") or ""),
                )
                if selected_file and entry.get("json_file") == selected_file:
                    self.list_widget.setCurrentRow(row)
            self.count_label.setText(
                tr("recordings.count", shown=len(indexed), total=len(self.bot.recordings_index))
            )
        finally:
            self.list_widget.blockSignals(previous_blocked)
            self.list_widget.setUpdatesEnabled(True)
        self._update_action_buttons()

    def get_selected_index(self):
        item = self.list_widget.currentItem()
        if item is None:
            return None
        json_file = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if not json_file:
            return None
        for index, entry in enumerate(self.bot.recordings_index):
            if entry.get("json_file") == json_file:
                return index
        return None

    def _update_action_buttons(self, *_args):
        enabled = self.get_selected_index() is not None
        for button in self.action_buttons:
            button.setEnabled(enabled)

    def _entry_path(self, entry):
        filename = _safe_archive_filename(str(entry.get("json_file") or ""), ".json")
        return os.path.join(RECORDINGS_DIR, filename)

    @staticmethod
    def _delete_entry_files(entry):
        for key, extension in (("json_file", ".json"), ("midi_file", ".mid")):
            filename = entry.get(key)
            if not filename:
                continue
            try:
                safe_name = _safe_archive_filename(str(filename), extension)
                path = os.path.join(RECORDINGS_DIR, safe_name)
                if os.path.isfile(path):
                    os.remove(path)
            except (OSError, ValueError) as exc:
                logger.warning("Could not remove recording file %s: %s", filename, exc)

    def _on_item_double_clicked(self, item):
        index = self.get_selected_index()
        if index is None:
            return
        try:
            json_path = self._entry_path(self.bot.recordings_index[index])
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.error"), str(exc))
            return
        if not os.path.isfile(json_path):
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.file_missing")
            )
            return
        if self.bot.load_recording(json_path):
            self.bot.start_playback()
            self.accept()

    def preview_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        if self.bot.is_playback:
            self.bot.stop_playback()
            QtCore.QTimer.singleShot(150, self.preview_selected)
            return
        try:
            json_path = self._entry_path(self.bot.recordings_index[index])
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.error"), str(exc))
            return
        if not os.path.isfile(json_path):
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.file_missing")
            )
            return
        if not self.bot.preview_recording(json_path, seconds=5.0):
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.preview_failed")
            )

    def open_editor(self):
        index = self.get_selected_index()
        initial_file = (
            self.bot.recordings_index[index].get("json_file")
            if index is not None
            else None
        )
        RecordingEditorDialog(
            self.bot, self, initial_json_file=initial_file
        ).exec()
        self.refresh_list()

    def open_recordings_folder(self):
        path = RECORDINGS_DIR
        os.makedirs(path, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))

    def rename_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        new_name, ok = QtWidgets.QInputDialog.getText(
            self,
            tr("recordings.rename"),
            tr("songs.new_name"),
            text=str(entry.get("name") or ""),
        )
        if not ok or not new_name.strip():
            return
        new_name = new_name.strip()
        existing = {
            str(item.get("name") or "").casefold()
            for item_index, item in enumerate(self.bot.recordings_index)
            if item_index != index
        }
        candidate = new_name
        suffix = 2
        while candidate.casefold() in existing:
            candidate = f"{new_name} ({suffix})"
            suffix += 1
        previous = entry.get("name")
        entry["name"] = candidate
        if not self.bot.save_recordings_index():
            entry["name"] = previous
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.index_save_failed")
            )
        self.refresh_list()

    def toggle_favorite(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        previous = bool(entry.get("favorite", False))
        entry["favorite"] = not previous
        if not self.bot.save_recordings_index():
            entry["favorite"] = previous
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.index_save_failed")
            )
        self.refresh_list()

    def delete_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        reply = QtWidgets.QMessageBox.question(
            self,
            tr("ui.confirm"),
            tr("recordings.confirm_delete", name=entry.get("name")),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        removed = self.bot.recordings_index.pop(index)
        if not self.bot.save_recordings_index():
            self.bot.recordings_index.insert(index, removed)
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.index_save_failed")
            )
            return
        self._delete_entry_files(removed)
        self.refresh_list()

    def clean_non_favorite(self):
        removed = [
            entry for entry in self.bot.recordings_index
            if not entry.get("favorite", False)
        ]
        if not removed:
            return
        reply = QtWidgets.QMessageBox.question(
            self,
            tr("ui.confirm"),
            tr("recordings.confirm_clean", n=len(removed)),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        old_index = self.bot.recordings_index
        self.bot.recordings_index = [
            entry for entry in old_index if entry.get("favorite", False)
        ]
        if not self.bot.save_recordings_index():
            self.bot.recordings_index = old_index
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.index_save_failed")
            )
            return
        for entry in removed:
            self._delete_entry_files(entry)
        self.refresh_list()

    def export_recordings_zip(self):
        if not self.bot.recordings_index:
            QtWidgets.QMessageBox.information(
                self, tr("ui.info"), tr("recordings.empty_export")
            )
            return
        downloads = os.path.expanduser("~/Downloads")
        if not os.path.isdir(downloads):
            downloads = os.getcwd()
        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            tr("recordings.export_zip"),
            os.path.join(downloads, "AstraKeys_recordings.zip"),
            tr("file.zip"),
        )
        if not file_path:
            return
        try:
            write_recordings_archive(file_path, RECORDINGS_INDEX, RECORDINGS_DIR)
            QtWidgets.QMessageBox.information(
                self, tr("ui.done"), tr("recordings.exported", path=file_path)
            )
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, tr("ui.error"), str(exc))

    def import_recordings_zip(self):
        downloads = os.path.expanduser("~/Downloads")
        if not os.path.isdir(downloads):
            downloads = os.getcwd()
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, tr("recordings.import_zip"), downloads, tr("file.zip")
        )
        if not file_path:
            return

        created_files = []
        old_index = list(self.bot.recordings_index)
        try:
            os.makedirs(RECORDINGS_DIR, exist_ok=True)
            imported = _read_recordings_archive(file_path)
            used_files = {
                name.casefold() for name in os.listdir(RECORDINGS_DIR)
            }
            used_titles = {
                str(entry.get("name", "")).casefold()
                for entry in self.bot.recordings_index
            }
            new_entries = []
            pending_files = []

            for recording in imported:
                title = recording["name"]
                candidate_title = title
                suffix = 2
                while candidate_title.casefold() in used_titles:
                    candidate_title = f"{title} ({suffix})"
                    suffix += 1
                used_titles.add(candidate_title.casefold())

                json_file = _allocate_import_filename(
                    recording["json_original"], used_files
                )
                pending_files.append((
                    os.path.join(RECORDINGS_DIR, json_file),
                    recording["json_bytes"],
                ))

                midi_file = None
                if recording["midi_bytes"] is not None and recording["midi_original"]:
                    midi_file = _allocate_import_filename(
                        recording["midi_original"], used_files
                    )
                    pending_files.append((
                        os.path.join(RECORDINGS_DIR, midi_file),
                        recording["midi_bytes"],
                    ))

                new_entries.append({
                    "name": candidate_title,
                    "json_file": json_file,
                    "midi_file": midi_file,
                    "date": recording["date"],
                    "favorite": recording["favorite"],
                    "duration": recording["duration"],
                })

            for destination, payload in pending_files:
                with open(destination, "xb") as output:
                    output.write(payload)
                created_files.append(destination)

            self.bot.recordings_index.extend(new_entries)
            if not self.bot.save_recordings_index():
                self.bot.recordings_index = old_index
                raise OSError(tr("recordings.index_save_failed"))

            self.refresh_list()
            QtWidgets.QMessageBox.information(
                self, tr("ui.done"), tr("recordings.import_ok", n=len(new_entries))
            )
        except Exception as exc:
            self.bot.recordings_index = old_index
            for path in created_files:
                try:
                    os.remove(path)
                except OSError:
                    pass
            QtWidgets.QMessageBox.critical(self, tr("ui.error"), str(exc))


# ═══════════════════════════════════════════════════════════════════
#                       RECORDING EDITOR
# ═══════════════════════════════════════════════════════════════════

class RecordingEditorDialog(QtWidgets.QDialog):
    """Pair-aware recording editor with safe undo, preview and save operations."""

    def __init__(self, bot, parent=None, initial_json_file=None):
        super().__init__(parent)
        self.bot = bot
        self.initial_json_file = initial_json_file
        self.setWindowTitle(tr("editor.title"))
        self.setMinimumSize(940, 680)
        self.resize(1080, 760)
        self._entries = list(self.bot.recordings_index)
        self._working_events = None
        self._original_events = None
        self._active_json_file = None
        self._undo_stack = []
        self._redo_stack = []
        self._note_rows = []
        self._note_indices = []
        self._working_pairs = {}
        self._note_page_size = 500
        self._note_page = 0
        self._loading_details = False
        self._dirty = False
        self.init_ui()

    def init_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._edit_tab(), tr("editor.title"))
        self.tabs.addTab(self._concat_tab(), tr("editor.concat"))
        root.addWidget(self.tabs, 1)

        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.button(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        ).setText(tr("ui.close"))
        close_box.rejected.connect(self.reject)
        root.addWidget(close_box)

        self._on_edit_changed(self.edit_combo.currentIndex())

    def reject(self):
        if getattr(self, "_dirty", False):
            action = self._ask_dirty_action()
            if action == "cancel":
                return
        super().reject()

    def _edit_tab(self):
        page = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(page)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        self.edit_combo = QtWidgets.QComboBox()
        self.edit_combo.setMinimumWidth(280)
        self._fill_combo(self.edit_combo)
        if self.initial_json_file:
            requested_index = self.edit_combo.findData(self.initial_json_file)
            if requested_index >= 0:
                self.edit_combo.setCurrentIndex(requested_index)
        self.edit_combo.currentIndexChanged.connect(self._on_edit_changed)
        header.addWidget(self.edit_combo, 1)

        self.edit_info = QtWidgets.QLabel("—")
        self.edit_info.setObjectName("status_normal")
        header.addWidget(self.edit_info)
        root.addLayout(header)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.notes_list = QtWidgets.QListWidget()
        self.notes_list.setMinimumWidth(300)
        self.notes_list.setAlternatingRowColors(True)
        self.notes_list.currentRowChanged.connect(self._on_note_selected)
        splitter.addWidget(self.notes_list)

        detail_panel = QtWidgets.QWidget()
        detail = QtWidgets.QFormLayout(detail_panel)
        detail.setContentsMargins(12, 8, 4, 8)
        detail.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)

        self.key_edit = QtWidgets.QLineEdit()
        self.key_edit.setMaxLength(64)
        self.key_edit.setPlaceholderText(tr("editor.key_placeholder"))
        detail.addRow(tr("editor.key"), self.key_edit)

        self.start_spin = QtWidgets.QDoubleSpinBox()
        self.start_spin.setRange(0.0, 86400.0)
        self.start_spin.setDecimals(3)
        self.start_spin.setSingleStep(0.01)
        self.start_spin.setSuffix(" s")
        detail.addRow(tr("editor.start"), self.start_spin)

        self.duration_label = QtWidgets.QLabel("—")
        self.duration_label.setObjectName("status_normal")
        detail.addRow(tr("editor.duration"), self.duration_label)

        self.apply_note_btn = HoverButton(tr("editor.apply_note"))
        self.apply_note_btn.setProperty("role", "primary")
        self.apply_note_btn.clicked.connect(self._apply_note_edit)
        detail.addRow(self.apply_note_btn)

        self.note_help = QtWidgets.QLabel(tr("editor.note_help"))
        self.note_help.setWordWrap(True)
        self.note_help.setObjectName("status_normal")
        detail.addRow(self.note_help)
        detail_panel.setMinimumWidth(250)
        splitter.addWidget(detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

        self.notes_count = QtWidgets.QLabel()
        self.notes_count.setObjectName("status_normal")
        root.addWidget(self.notes_count)

        notes_page_row = QtWidgets.QHBoxLayout()
        self.notes_page_previous = HoverButton(tr("editor.page_previous"))
        self.notes_page_previous.clicked.connect(self._previous_note_page)
        notes_page_row.addWidget(self.notes_page_previous)
        self.notes_page_label = QtWidgets.QLabel()
        self.notes_page_label.setObjectName("status_normal")
        self.notes_page_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        notes_page_row.addWidget(self.notes_page_label, 1)
        self.notes_page_next = HoverButton(tr("editor.page_next"))
        self.notes_page_next.clicked.connect(self._next_note_page)
        notes_page_row.addWidget(self.notes_page_next)
        root.addLayout(notes_page_row)

        history_row = QtWidgets.QHBoxLayout()
        self.undo_btn = HoverButton(tr("editor.undo"))
        self.undo_btn.clicked.connect(self._undo)
        history_row.addWidget(self.undo_btn)
        self.redo_btn = HoverButton(tr("editor.redo"))
        self.redo_btn.clicked.connect(self._redo)
        history_row.addWidget(self.redo_btn)
        self.preview_btn = HoverButton(tr("editor.preview"))
        self.preview_btn.clicked.connect(self._preview_working)
        history_row.addWidget(self.preview_btn)
        history_row.addStretch()

        self.delete_note_btn = HoverButton(tr("editor.delete_note"))
        self.delete_note_btn.setProperty("role", "danger")
        self.delete_note_btn.clicked.connect(self._delete_note)
        history_row.addWidget(self.delete_note_btn)

        self.save_as_btn = HoverButton(tr("editor.save_as_new"))
        self.save_as_btn.clicked.connect(self._save_as_new)
        history_row.addWidget(self.save_as_btn)

        self.save_changes_btn = HoverButton(tr("editor.save_changes"))
        self.save_changes_btn.setProperty("role", "primary")
        self.save_changes_btn.clicked.connect(self._save_changes)
        history_row.addWidget(self.save_changes_btn)
        root.addLayout(history_row)

        edit_tools = QtWidgets.QGroupBox(tr("editor.timing_tools"))
        timing_layout = QtWidgets.QHBoxLayout(edit_tools)
        timing_layout.addWidget(QtWidgets.QLabel(tr("editor.offset")))
        self.offset_spin = QtWidgets.QDoubleSpinBox()
        self.offset_spin.setRange(-3600.0, 3600.0)
        self.offset_spin.setDecimals(3)
        self.offset_spin.setSingleStep(0.01)
        self.offset_spin.setSuffix(" s")
        timing_layout.addWidget(self.offset_spin)

        self.offset_btn = HoverButton(tr("editor.apply_offset"))
        self.offset_btn.clicked.connect(self._apply_offset)
        timing_layout.addWidget(self.offset_btn)

        timing_layout.addSpacing(12)
        timing_layout.addWidget(QtWidgets.QLabel(tr("editor.quantize")))
        self.quantize_combo = QtWidgets.QComboBox()
        self.quantize_combo.addItems(["1/4", "1/8", "1/16", "1/32"])
        timing_layout.addWidget(self.quantize_combo)

        self.quantize_btn = HoverButton(tr("editor.quantize_btn"))
        self.quantize_btn.clicked.connect(self._apply_quantize)
        timing_layout.addWidget(self.quantize_btn)
        root.addWidget(edit_tools)

        return page

    def _concat_tab(self):
        page = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(page)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        root.addWidget(QtWidgets.QLabel(tr("editor.first")))
        self.cat_combo_a = QtWidgets.QComboBox()
        self._fill_combo(self.cat_combo_a)
        root.addWidget(self.cat_combo_a)

        root.addWidget(QtWidgets.QLabel(tr("editor.second")))
        self.cat_combo_b = QtWidgets.QComboBox()
        self._fill_combo(self.cat_combo_b)
        root.addWidget(self.cat_combo_b)

        gap_row = QtWidgets.QHBoxLayout()
        gap_row.addWidget(QtWidgets.QLabel(tr("editor.gap")))
        self.cat_gap = QtWidgets.QDoubleSpinBox()
        self.cat_gap.setRange(0.0, 30.0)
        self.cat_gap.setDecimals(3)
        self.cat_gap.setSingleStep(0.05)
        self.cat_gap.setValue(0.3)
        self.cat_gap.setSuffix(" s")
        gap_row.addWidget(self.cat_gap, 1)
        root.addLayout(gap_row)

        concat = HoverButton(tr("editor.concat_btn"))
        concat.setProperty("role", "primary")
        concat.clicked.connect(self._save_concatenated)
        root.addWidget(concat)
        root.addStretch()
        return page

    def _fill_combo(self, combo):
        selected = combo.currentData()
        was_blocked = combo.blockSignals(True)
        try:
            combo.clear()
            for entry in self._entries:
                json_file = str(entry.get("json_file") or "")
                if not json_file:
                    continue
                duration = self._safe_duration(entry.get("duration"))
                combo.addItem(
                    f"{entry.get('name', '?')}  ·  {duration:.1f}s",
                    json_file,
                )
            if selected:
                index = combo.findData(selected)
                if index >= 0:
                    combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(was_blocked)

    @staticmethod
    def _safe_duration(value):
        try:
            duration = float(value)
        except (TypeError, ValueError, OverflowError):
            return 0.0
        return duration if math.isfinite(duration) and duration >= 0 else 0.0

    def _load_events(self, json_file):
        try:
            safe_name = _safe_archive_filename(
                os.path.basename(str(json_file)), ".json"
            )
            path = os.path.join(RECORDINGS_DIR, safe_name)
            if not os.path.isfile(path):
                return None
            with open(path, "r", encoding="utf-8") as source:
                data = json.load(source)
            if not isinstance(data, dict):
                return None
            events = reconstruct_legacy_recording_events(data.get("events", []))
            if not events:
                return None
            return finalize_recording_events(
                events,
                max(event["time"] for event in events),
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Editor could not load recording %s: %s", json_file, exc)
            return None

    def _ask_dirty_action(self):
        if not self._dirty:
            return "discard"
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(tr("editor.unsaved_title"))
        box.setText(tr("editor.unsaved_text"))
        save_button = box.addButton(
            tr("editor.save_changes"),
            QtWidgets.QMessageBox.ButtonRole.AcceptRole,
        )
        discard_button = box.addButton(
            tr("editor.discard"),
            QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
        )
        cancel_button = box.addButton(
            tr("ui.cancel"),
            QtWidgets.QMessageBox.ButtonRole.RejectRole,
        )
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            return "save" if self._save_changes() else "cancel"
        if clicked is discard_button:
            return "discard"
        return "cancel"

    def _on_edit_changed(self, index):
        if not hasattr(self, "_active_json_file"):
            return
        requested_file = self.edit_combo.itemData(index) if index >= 0 else None
        if self._dirty:
            action = self._ask_dirty_action()
            if action == "cancel":
                previous = self.edit_combo.findData(self._active_json_file)
                self.edit_combo.blockSignals(True)
                self.edit_combo.setCurrentIndex(previous)
                self.edit_combo.blockSignals(False)
                return
            requested_index = self.edit_combo.findData(requested_file)
            if requested_index >= 0:
                self.edit_combo.blockSignals(True)
                self.edit_combo.setCurrentIndex(requested_index)
                self.edit_combo.blockSignals(False)

        json_file = requested_file
        if not json_file:
            self._active_json_file = None
            self._working_events = None
            self._original_events = None
            self._dirty = False
            self._refresh_note_list()
            return

        events = self._load_events(json_file)
        if events is None:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.file_missing")
            )
            self._active_json_file = None
            self._working_events = None
            self._original_events = None
            self._dirty = False
            self._refresh_note_list()
            return

        self._active_json_file = json_file
        self._note_page = 0
        self._working_events = [dict(event) for event in events]
        self._original_events = [dict(event) for event in events]
        self._undo_stack = []
        self._redo_stack = []
        self._dirty = False
        self._refresh_note_list()

    def _push_undo(self):
        if self._working_events is None:
            return
        self._undo_stack.append([dict(event) for event in self._working_events])
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_buttons()

    def _mark_dirty(self):
        self._dirty = self._working_events != self._original_events
        self.save_changes_btn.setEnabled(self._dirty)
        self._update_undo_buttons()

    def _update_undo_buttons(self):
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))
        self.delete_note_btn.setEnabled(
            self.notes_list.currentRow() >= 0 if hasattr(self, "notes_list") else False
        )
        self.apply_note_btn.setEnabled(
            self.notes_list.currentRow() >= 0 if hasattr(self, "notes_list") else False
        )
        self.preview_btn.setEnabled(bool(self._working_events))
        self.save_as_btn.setEnabled(bool(self._working_events))

    def _refresh_note_list(self, preserve_index=None):
        """Rebuild the event pairing cache, then render only the current page."""
        if not hasattr(self, "notes_list"):
            return
        if preserve_index is None:
            current = self.notes_list.currentItem()
            if current is not None:
                preserve_index = current.data(QtCore.Qt.ItemDataRole.UserRole)

        events = self._working_events or []
        self._working_pairs = pair_recording_events(events) if events else {}
        self._note_indices = [
            index
            for index, event in enumerate(events)
            if event["action"] == "press" or index not in self._working_pairs
        ]
        self._note_total = len(self._note_indices)
        self._note_press_count = sum(
            event["action"] == "press" for event in events
        )
        self._recording_duration = max(
            (event["time"] for event in events), default=0.0
        )

        if preserve_index is not None and preserve_index >= 0:
            try:
                selected_position = self._note_indices.index(preserve_index)
            except ValueError:
                selected_position = None
            if selected_position is not None:
                self._note_page = selected_position // self._note_page_size

        self._render_note_page(preserve_index)

    def _render_note_page(self, preserve_index=None):
        """Render a bounded page using the cached note/event index."""
        events = self._working_events or []
        pairs = self._working_pairs
        page_count = max(
            1,
            (self._note_total + self._note_page_size - 1)
            // self._note_page_size,
        )
        self._note_page = max(0, min(self._note_page, page_count - 1))
        page_start = self._note_page * self._note_page_size
        page_indices = self._note_indices[
            page_start:page_start + self._note_page_size
        ]

        self._note_rows = []
        self.notes_list.setUpdatesEnabled(False)
        blocked = self.notes_list.blockSignals(True)
        try:
            self.notes_list.clear()
            for page_offset, index in enumerate(page_indices):
                event = events[index]
                start = event["time"]
                note_number = page_start + page_offset + 1
                partner_index = pairs.get(index)

                if event["action"] == "press" and partner_index is not None:
                    duration = max(
                        0.0, events[partner_index]["time"] - start
                    )
                    label = tr(
                        "editor.note_row",
                        number=note_number,
                        start=start,
                        duration=duration,
                        key=event["key"],
                    )
                elif event["action"] == "press":
                    label = tr(
                        "editor.note_unclosed",
                        number=note_number,
                        start=start,
                        key=event["key"],
                    )
                else:
                    label = tr(
                        "editor.note_unpaired_release",
                        number=note_number,
                        start=start,
                        key=event["key"],
                    )

                item = QtWidgets.QListWidgetItem(label)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
                self.notes_list.addItem(item)
                self._note_rows.append(index)
                if preserve_index == index:
                    self.notes_list.setCurrentItem(item)
        finally:
            self.notes_list.blockSignals(blocked)
            self.notes_list.setUpdatesEnabled(True)

        self.notes_count.setText(
            tr(
                "editor.notes_count_detail",
                notes=self._note_press_count,
                events=len(events),
                duration=self._recording_duration,
            )
        )
        self.notes_page_label.setText(
            tr(
                "editor.page_label",
                page=self._note_page + 1,
                pages=page_count,
                first=page_start + 1 if self._note_total else 0,
                last=page_start + len(page_indices),
                total=self._note_total,
            )
        )
        self.notes_page_previous.setEnabled(self._note_page > 0)
        self.notes_page_next.setEnabled(self._note_page + 1 < page_count)
        self.edit_info.setText(
            tr("editor.modified") if self._dirty else tr("editor.saved_state")
        )
        self._on_note_selected(self.notes_list.currentRow())
        self._mark_dirty()
        self._update_undo_buttons()

    def _previous_note_page(self):
        if self._note_page <= 0:
            return
        self._note_page -= 1
        self._render_note_page(preserve_index=-1)

    def _next_note_page(self):
        page_count = max(
            1,
            (self._note_total + self._note_page_size - 1)
            // self._note_page_size,
        )
        if self._note_page + 1 >= page_count:
            return
        self._note_page += 1
        self._render_note_page(preserve_index=-1)

    def _selected_event_index(self):
        row = self.notes_list.currentRow()
        if 0 <= row < len(self._note_rows):
            return self._note_rows[row]
        return None

    def _on_note_selected(self, row):
        if row < 0 or row >= len(self._note_rows) or not self._working_events:
            self._loading_details = True
            try:
                self.key_edit.clear()
                self.start_spin.setValue(0.0)
                self.duration_label.setText("—")
            finally:
                self._loading_details = False
            self._update_undo_buttons()
            return

        index = self._note_rows[row]
        event = self._working_events[index]
        pairs = self._working_pairs
        press_index = index
        if event["action"] == "release" and index in pairs:
            press_index = pairs[index]
        selected = self._working_events[press_index]
        release_index = pairs.get(press_index)
        duration = (
            self._working_events[release_index]["time"] - selected["time"]
            if release_index is not None
            else 0.0
        )
        self._loading_details = True
        try:
            self.key_edit.setText(selected["key"])
            self.start_spin.setValue(selected["time"])
            self.duration_label.setText(
                tr("editor.duration_seconds", duration=max(0.0, duration))
                if release_index is not None
                else tr("editor.note_unclosed_short")
            )
        finally:
            self._loading_details = False
        self._update_undo_buttons()

    def _apply_note_edit(self):
        if self._loading_details or not self._working_events:
            return
        index = self._selected_event_index()
        if index is None:
            return
        key = self.key_edit.text().strip()
        try:
            updated = edit_recording_note(
                self._working_events,
                index,
                new_key=key,
                new_start_time=self.start_spin.value(),
            )
        except (TypeError, ValueError, IndexError) as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list(preserve_index=index)

    def _delete_note(self):
        if not self._working_events:
            return
        index = self._selected_event_index()
        if index is None:
            return
        self._push_undo()
        try:
            self._working_events = delete_recording_note(
                self._working_events, index
            )
        except (IndexError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.warning"), str(exc))
            return
        self._refresh_note_list()

    def _undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append([dict(event) for event in self._working_events])
        self._working_events = self._undo_stack.pop()
        self._refresh_note_list()

    def _redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append([dict(event) for event in self._working_events])
        self._working_events = self._redo_stack.pop()
        self._refresh_note_list()

    def _apply_offset(self):
        if not self._working_events:
            return
        try:
            updated = shift_recording_events(
                self._working_events, self.offset_spin.value()
            )
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list()

    def _apply_quantize(self):
        if not self._working_events:
            return
        grids = {
            "1/4": 0.25,
            "1/8": 0.125,
            "1/16": 0.0625,
            "1/32": 0.03125,
        }
        grid = grids.get(self.quantize_combo.currentText(), 0.125)
        try:
            updated = quantize_recording_events(self._working_events, grid)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list()

    def _preview_working(self):
        if not self._working_events:
            return
        if self.bot.is_playback:
            self.bot.stop_playback()
            QtCore.QTimer.singleShot(150, self._preview_working)
            return
        events = finalize_recording_events(
            self._working_events,
            max(event["time"] for event in self._working_events),
        )
        if not events:
            return
        self.bot.playback_events = events
        self.bot._preview_active = True
        self.bot.start_playback(limit_seconds=10.0)

    def _save_changes(self):
        if not self._working_events or not self._active_json_file:
            return False
        if not self._dirty:
            return True
        if not self.bot.update_recording_events(
            self._active_json_file, self._working_events
        ):
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("editor.save_failed")
            )
            return False

        self._entries = list(self.bot.recordings_index)
        self._original_events = [dict(event) for event in self._working_events]
        self._dirty = False
        self._fill_combo(self.edit_combo)
        index = self.edit_combo.findData(self._active_json_file)
        self.edit_combo.blockSignals(True)
        self.edit_combo.setCurrentIndex(index)
        self.edit_combo.blockSignals(False)
        self._refresh_note_list()
        return True

    def _save_as_new(self):
        if not self._working_events:
            return
        current = self._entries[self.edit_combo.currentIndex()]
        default_name = f"{current.get('name', 'Recording')} (edited)"
        name, ok = QtWidgets.QInputDialog.getText(
            self, tr("editor.save_as_new"), tr("songs.new_name"), text=default_name
        )
        if not ok or not name.strip():
            return
        saved = self.bot.save_recording_events(
            name.strip(), self._working_events
        )
        if not saved:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("editor.save_failed")
            )
            return
        self._entries = list(self.bot.recordings_index)
        new_entry = next(
            (
                entry for entry in reversed(self._entries)
                if entry.get("name") == saved
            ),
            None,
        )
        if new_entry:
            self._active_json_file = new_entry["json_file"]
            self._original_events = [dict(event) for event in self._working_events]
            self._dirty = False
            self._undo_stack.clear()
            self._redo_stack.clear()
            self._fill_combo(self.edit_combo)
            self.edit_combo.blockSignals(True)
            self.edit_combo.setCurrentIndex(
                self.edit_combo.findData(self._active_json_file)
            )
            self.edit_combo.blockSignals(False)
            self._refresh_note_list()

    def _save_concatenated(self):
        first_file = self.cat_combo_a.currentData()
        second_file = self.cat_combo_b.currentData()
        if not first_file or not second_file:
            return
        first = self._load_events(first_file)
        second = self._load_events(second_file)
        if not first or not second:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("recordings.file_missing")
            )
            return

        first_end = max(event["time"] for event in first)
        second_start = min(event["time"] for event in second)
        desired_start = first_end + self.cat_gap.value()
        shifted = shift_recording_events(
            second, desired_start - second_start
        )
        merged = normalize_recording_events(first + shifted)

        first_entry = next(
            entry for entry in self._entries
            if entry.get("json_file") == first_file
        )
        second_entry = next(
            entry for entry in self._entries
            if entry.get("json_file") == second_file
        )
        default_name = (
            f"{first_entry.get('name', 'A')} + {second_entry.get('name', 'B')}"
        )
        name, ok = QtWidgets.QInputDialog.getText(
            self, tr("editor.save_as_new"), tr("songs.new_name"), text=default_name
        )
        if not ok or not name.strip():
            return
        saved = self.bot.save_recording_events(name.strip(), merged)
        if not saved:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("editor.save_failed")
            )
            return
        self._entries = list(self.bot.recordings_index)
        self._fill_combo(self.edit_combo)
        self._fill_combo(self.cat_combo_a)
        self._fill_combo(self.cat_combo_b)
        new_json = next(
            (
                entry["json_file"]
                for entry in self._entries
                if entry.get("name") == saved
            ),
            None,
        )
        if new_json:
            self.edit_combo.setCurrentIndex(
                self.edit_combo.findData(new_json)
            )


# ═══════════════════════════════════════════════════════════════════
#                           LOG VIEWER
# ═══════════════════════════════════════════════════════════════════

class LogViewerDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('log.title'))
        self.setMinimumSize(700, 500)
        layout = QtWidgets.QVBoxLayout(self)
        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        try:
            if os.path.exists(LOG_FILE):
                with open(LOG_FILE, encoding='utf-8') as f:
                    self.text_edit.setPlainText(''.join(f.readlines()[-1000:]))
        except Exception:
            pass
        layout.addWidget(self.text_edit)
        row = QtWidgets.QHBoxLayout()
        cp = HoverButton(tr('log.copy'))
        cp.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.text_edit.toPlainText()))
        row.addWidget(cp)
        cl = HoverButton(tr('log.close')); cl.clicked.connect(self.accept)
        row.addWidget(cl)
        layout.addLayout(row)


# ═══════════════════════════════════════════════════════════════════
#                            MAIN GUI
# ═══════════════════════════════════════════════════════════════════

class BugReportDialog(QtWidgets.QDialog):
    """Prepare a public issue draft; never send diagnostics without user review."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("bug.title"))
        self.setMinimumSize(560, 620)
        self.resize(680, 700)
        self.log_attachment_name = None
        self.log_attachment_text = None

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        type_label = QtWidgets.QLabel(tr("bug.type"))
        root.addWidget(type_label)
        self.type_combo = QtWidgets.QComboBox()
        self.type_combo.addItem(tr("bug.type_bug"), "bug")
        self.type_combo.addItem(tr("bug.type_crash"), "crash")
        self.type_combo.addItem(tr("bug.type_other"), "other")
        root.addWidget(self.type_combo)

        root.addWidget(QtWidgets.QLabel(tr("bug.summary")))
        self.summary_edit = QtWidgets.QLineEdit()
        self.summary_edit.setMaxLength(120)
        self.summary_edit.setPlaceholderText(tr("bug.summary_placeholder"))
        root.addWidget(self.summary_edit)

        root.addWidget(QtWidgets.QLabel(tr("bug.details")))
        self.details_edit = QtWidgets.QPlainTextEdit()
        self.details_edit.setPlaceholderText(tr("bug.details_placeholder"))
        self.details_edit.setTabChangesFocus(True)
        root.addWidget(self.details_edit, 1)

        log_row = QtWidgets.QHBoxLayout()
        self.log_attach_btn = QtWidgets.QPushButton(tr("bug.attach_log"))
        self.log_attach_btn.clicked.connect(self._select_log_attachment)
        log_row.addWidget(self.log_attach_btn)
        self.log_remove_btn = QtWidgets.QPushButton(tr("bug.remove_log"))
        self.log_remove_btn.clicked.connect(self._remove_log_attachment)
        self.log_remove_btn.hide()
        log_row.addWidget(self.log_remove_btn)
        log_row.addStretch()
        root.addLayout(log_row)

        self.log_status_label = QtWidgets.QLabel(tr("bug.no_log"))
        self.log_status_label.setWordWrap(True)
        self.log_status_label.setObjectName("status_normal")
        root.addWidget(self.log_status_label)

        self.log_preview = QtWidgets.QPlainTextEdit()
        self.log_preview.setReadOnly(True)
        self.log_preview.setPlaceholderText(tr("bug.log_preview"))
        self.log_preview.setMaximumHeight(130)
        self.log_preview.hide()
        root.addWidget(self.log_preview)

        self.diagnostics_check = QtWidgets.QCheckBox(
            tr("bug.include_diagnostics")
        )
        self.diagnostics_check.setChecked(True)
        root.addWidget(self.diagnostics_check)

        privacy = QtWidgets.QLabel(tr("bug.privacy"))
        privacy.setWordWrap(True)
        privacy.setObjectName("status_normal")
        root.addWidget(privacy)

        buttons = QtWidgets.QDialogButtonBox()
        cancel = buttons.addButton(
            tr("ui.cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole
        )
        submit = buttons.addButton(
            tr("bug.open_github"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole
        )
        submit.setProperty("role", "primary")
        cancel.clicked.connect(self.reject)
        submit.clicked.connect(self._open_github_draft)
        root.addWidget(buttons)

    def _select_log_attachment(self):
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self,
            tr("bug.attach_log"),
            "",
            tr("bug.log_filter"),
        )
        if not path:
            return

        try:
            name, safe_content = read_safe_log_attachment(path)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(
                self,
                tr("ui.warning"),
                tr("bug.log_invalid", reason=str(exc)),
            )
            return

        self.log_attachment_name = name
        self.log_attachment_text = safe_content
        self.log_status_label.setText(tr("bug.log_selected", name=name))
        self.log_preview.setPlainText(safe_content)
        self.log_preview.show()
        self.log_remove_btn.show()

    def _remove_log_attachment(self):
        self.log_attachment_name = None
        self.log_attachment_text = None
        self.log_status_label.setText(tr("bug.no_log"))
        self.log_preview.clear()
        self.log_preview.hide()
        self.log_remove_btn.hide()

    def _open_github_draft(self):
        summary = self.summary_edit.text().strip()
        details = self.details_edit.toPlainText().strip()
        diagnostics = {
            "app_version": CURRENT_VERSION,
            "edition": BUILD_FLAVOR,
            "operating_system": platform.platform(),
            "python_version": platform.python_version(),
            "embedded_browser": "available" if HAS_WEBENGINE else "not included",
            "audio": "available" if HAS_AUDIO else "unavailable",
            "midi_library": "available" if HAS_MIDI else "unavailable",
            "midi_output": "available" if HAS_MIDI_OUT else "unavailable",
        }
        try:
            url = build_bug_report_url(
                summary,
                details,
                report_type=self.type_combo.currentData(),
                include_diagnostics=self.diagnostics_check.isChecked(),
                diagnostics=diagnostics,
                log_filename=self.log_attachment_name,
                log_attachment=self.log_attachment_text,
            )
        except ValueError:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.warning"), tr("bug.summary_required")
            )
            return

        opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        if not opened:
            QtWidgets.QApplication.clipboard().setText(url)
            QtWidgets.QMessageBox.information(
                self, tr("ui.info"), tr("bug.link_copied")
            )
        else:
            self.accept()



class _BulkPlaylistImportWorker(QtCore.QObject):
    progress = QtCore.pyqtSignal(int, int, str)
    completed = QtCore.pyqtSignal(object, object)

    def __init__(self, sources):
        super().__init__()
        self.sources = list(sources)

    @QtCore.pyqtSlot()
    def run(self):
        try:
            songs, errors = load_playlist_sources(
                self.sources,
                progress=self.progress.emit,
            )
            self.completed.emit(songs, errors)
        except Exception as exc:  # noqa: BLE001 - return an import error to the GUI thread
            self.completed.emit([], [str(exc)])


class _SharedCatalogWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(object, object)

    @QtCore.pyqtSlot()
    def run(self):
        try:
            songs = load_shared_catalog()
            self.completed.emit(songs, "")
        except Exception as exc:  # noqa: BLE001 - report network errors to the GUI
            self.completed.emit([], str(exc))


class _ReleaseCatalogWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(object, str)

    @QtCore.pyqtSlot()
    def run(self):
        try:
            self.completed.emit(fetch_release_catalog(), "")
        except Exception as exc:  # noqa: BLE001 - return network/API errors to the UI
            self.completed.emit([], str(exc))


class _UpdateDownloadWorker(QtCore.QObject):
    progress = QtCore.pyqtSignal(int)
    completed = QtCore.pyqtSignal(bool, str, str, str)

    def __init__(self, release, flavor, pause_event=None, cancel_event=None):
        super().__init__()
        self.release = release
        self.flavor = flavor
        self.pause_event = pause_event or threading.Event()
        if pause_event is None:
            self.pause_event.set()
        self.cancel_event = cancel_event or threading.Event()

    @QtCore.pyqtSlot()
    def run(self):
        temporary_path = ""
        try:
            variant = self.release["variants"][self.flavor]
            filename = variant["filename"]
            install_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
            temporary_path = os.path.join(
                install_dir,
                f".AstraKeys-{self.flavor}-{os.getpid()}-update.exe",
            )

            def report_progress(value):
                self.progress.emit(max(0, min(95, int(value * 0.95))))

            ok, error = download_asset_to_file(
                variant["url"],
                temporary_path,
                progress_callback=report_progress,
                pause_event=self.pause_event,
                cancel_event=self.cancel_event,
                expected_size=variant.get("size"),
            )
            if not ok:
                raise RuntimeError(error or "Could not download the update.")
            if not _wait_for_update_resume(self.pause_event, self.cancel_event):
                raise RuntimeError("__cancelled__")

            self.progress.emit(96)
            checksum_response = requests.get(
                variant["checksum_url"],
                timeout=20,
                headers={"User-Agent": "AstraKeys-updater"},
            )
            checksum_response.raise_for_status()
            expected_digest = parse_checksum_file(
                checksum_response.text,
                filename,
            )
            actual_digest = sha256_file(
                temporary_path,
                pause_event=self.pause_event,
                cancel_event=self.cancel_event,
            )
            if actual_digest != expected_digest:
                raise RuntimeError(
                    "The downloaded update failed SHA-256 verification."
                )

            published_digest = variant.get("digest", "")
            if published_digest.startswith("sha256:"):
                published_digest = published_digest.split(":", 1)[1]
                if actual_digest != published_digest:
                    raise RuntimeError(
                        "The GitHub asset digest does not match the downloaded file."
                    )

            if self.cancel_event.is_set():
                raise RuntimeError("__cancelled__")
            self.progress.emit(100)
            self.completed.emit(True, temporary_path, filename, "")
        except Exception as exc:  # noqa: BLE001 - report the failure to the UI
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
            self.completed.emit(False, "", "", str(exc))


class UpdateSelectionDialog(QtWidgets.QDialog):
    """Let a user choose a stable release and the Full/Lite edition."""

    def __init__(self, releases, current_flavor, parent=None):
        super().__init__(parent)
        self.releases = list(releases)
        self.current_flavor = current_flavor if current_flavor in UPDATE_FLAVORS else "full"
        self.setWindowTitle(tr("update.choose_title"))
        self.setMinimumWidth(420)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.version_combo = QtWidgets.QComboBox()
        for release in self.releases:
            published = str(release.get("published_at") or "")[:10]
            label = f"v{release['version']}"
            if published:
                label += f"  ·  {published}"
            self.version_combo.addItem(label, release)
        self.flavor_combo = QtWidgets.QComboBox()
        form.addRow(tr("update.choose_version"), self.version_combo)
        form.addRow(tr("update.choose_edition"), self.flavor_combo)
        layout.addLayout(form)

        self.note_label = QtWidgets.QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setObjectName("status_normal")
        layout.addWidget(self.note_label)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.version_combo.currentIndexChanged.connect(self._sync_editions)
        self._sync_editions()

    def _sync_editions(self):
        release = self.version_combo.currentData()
        self.flavor_combo.clear()
        if not release:
            self.note_label.setText(tr("update.no_compatible"))
            return
        variants = release.get("variants", {})
        for flavor in UPDATE_FLAVORS:
            if flavor not in variants:
                continue
            label = tr("update.full") if flavor == "full" else tr("update.lite")
            self.flavor_combo.addItem(label, flavor)
        preferred_index = self.flavor_combo.findData(self.current_flavor)
        if preferred_index >= 0:
            self.flavor_combo.setCurrentIndex(preferred_index)
        self.note_label.setText(
            tr("update.selected_edition", version=release["version"])
        )

    def selected_update(self):
        release = self.version_combo.currentData()
        flavor = self.flavor_combo.currentData()
        if not release or flavor not in release.get("variants", {}):
            return None, None
        return release, flavor


class VPSheetsBrowserDialog(QtWidgets.QDialog):
    """Embedded official VP Sheets browser with a safe import-to-local action."""

    song_added = QtCore.pyqtSignal(str, str)

    def __init__(self, search_query="", search_field="title", parent=None):
        super().__init__(parent)
        self.search_query = str(search_query or "").strip()
        self.search_field = search_field if search_field in {"title", "trello", "label"} else "title"
        self._initial_query_applied = False
        self.setWindowTitle(tr('vp_browser.title'))
        self.setMinimumSize(780, 620)
        self.resize(1120, 820)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        toolbar = QtWidgets.QHBoxLayout()
        self.back_button = QtWidgets.QPushButton(tr('vp_browser.back'))
        self.back_button.clicked.connect(self._go_back)
        toolbar.addWidget(self.back_button)

        self.reload_button = QtWidgets.QPushButton(tr('vp_browser.reload'))
        self.reload_button.clicked.connect(self._reload)
        toolbar.addWidget(self.reload_button)

        self.page_status = QtWidgets.QLabel(tr('vp_browser.loading'))
        self.page_status.setObjectName("status_normal")
        toolbar.addWidget(self.page_status, 1)

        self.search_input = QtWidgets.QLineEdit(self.search_query)
        self.search_input.setPlaceholderText(tr("vp_browser.search_placeholder"))
        self.search_input.setMaximumWidth(240)
        self.search_input.returnPressed.connect(self._search_from_toolbar)
        toolbar.addWidget(self.search_input)

        self.search_button = QtWidgets.QPushButton(tr("vp_browser.search"))
        self.search_button.clicked.connect(self._search_from_toolbar)
        toolbar.addWidget(self.search_button)

        self.add_button = QtWidgets.QPushButton(tr('vp_browser.add'))
        self.add_button.setProperty("role", "primary")
        self.add_button.clicked.connect(self.capture_current_sheet)
        toolbar.addWidget(self.add_button)

        self.external_button = QtWidgets.QPushButton(
            tr('vp_browser.open_external')
        )
        self.external_button.clicked.connect(
            lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(VP_SHEETS_URL))
        )
        toolbar.addWidget(self.external_button)
        layout.addLayout(toolbar)

        self.view = QWebEngineView(self)
        self.profile_dir = os.path.join(APP_DATA_DIR, "vp_sheets_browser")
        self.cache_dir = os.path.join(self.profile_dir, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)

        self.profile = QWebEngineProfile("AstraKeysVP", self)
        self.profile.setPersistentStoragePath(self.profile_dir)
        self.profile.setCachePath(self.cache_dir)
        # VP Sheets is a normal web app; strip QtWebEngine's token so strict
        # edge/CDN rules do not mistake the embedded browser for an old client.
        user_agent = re.sub(
            r"\s+QtWebEngine/\S+", "",
            self.profile.httpUserAgent(),
            flags=re.IGNORECASE,
        )
        self.profile.setHttpUserAgent(user_agent)
        self.profile.setHttpAcceptLanguage("en-US,en;q=0.9")
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True
        )
        self.page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalStorageEnabled, True
        )
        self._external_fallback_opened = False
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._browser_disposed = False
        self._renderer_crashed = False
        self._back_navigation_timeout = QtCore.QTimer(self)
        self._back_navigation_timeout.setSingleShot(True)
        self._back_navigation_timeout.setInterval(15000)
        self._back_navigation_timeout.timeout.connect(
            self._on_back_navigation_timeout
        )
        self.back_button.setEnabled(False)
        self.reload_button.setEnabled(False)

        capture_script = QWebEngineScript()
        capture_script.setName("AstraKeysVPResponseCapture")
        capture_script.setInjectionPoint(
            QWebEngineScript.InjectionPoint.DocumentCreation
        )
        capture_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        capture_script.setRunsOnSubFrames(False)
        capture_script.setSourceCode(VP_RESPONSE_CAPTURE_SCRIPT)
        self.page.scripts().insert(capture_script)

        self.view.loadStarted.connect(self._on_load_started)
        self.view.urlChanged.connect(self._on_url_changed)
        self.view.loadProgress.connect(self._update_load_progress)
        self.view.loadFinished.connect(self._on_load_finished)
        renderer_terminated = getattr(self.page, "renderProcessTerminated", None)
        if renderer_terminated is not None:
            renderer_terminated.connect(self._on_renderer_terminated)
        layout.addWidget(self.view, 1)

        hint = QtWidgets.QLabel(tr('vp_browser.hint'))
        hint.setWordWrap(True)
        hint.setObjectName("status_normal")
        layout.addWidget(hint)

        self.view.setUrl(QtCore.QUrl(VP_SHEETS_URL))

    def _sync_navigation_controls(self):
        if self._browser_disposed:
            return
        try:
            can_interact = not (
                self._navigation_loading or self._back_navigation_pending
            )
            can_go_back = self.page.history().canGoBack()
        except RuntimeError:
            can_interact = False
            can_go_back = False
        self.back_button.setEnabled(can_interact and can_go_back)
        self.reload_button.setEnabled(can_interact)
        self.search_button.setEnabled(can_interact)
        self.add_button.setEnabled(can_interact)

    def _on_load_started(self):
        if self._browser_disposed:
            return
        self._navigation_loading = True
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        self.page_status.setText(tr("vp_browser.loading"))
        self._sync_navigation_controls()

    def _on_url_changed(self, _url):
        if self._browser_disposed:
            return
        # Same-document SPA history changes may not emit loadStarted/loadFinished.
        # Release the pending-back guard after the URL settles in that case.
        if self._back_navigation_pending:
            QtCore.QTimer.singleShot(
                250, self._finish_same_document_back_navigation
            )
        QtCore.QTimer.singleShot(0, self._sync_navigation_controls)

    def _finish_same_document_back_navigation(self):
        if self._browser_disposed or self._navigation_loading:
            return
        if self._back_navigation_pending:
            self._back_navigation_pending = False
            self._back_navigation_timeout.stop()
            self._sync_navigation_controls()

    def _on_back_navigation_timeout(self):
        if self._browser_disposed or self._navigation_loading:
            return
        if self._back_navigation_pending:
            self._back_navigation_pending = False
            logger.warning("VP Sheets browser back navigation timed out")
            self.page_status.setText(tr("vp_browser.navigation_timeout"))
            self._sync_navigation_controls()

    def _go_back(self):
        if (
            self._browser_disposed
            or self._navigation_loading
            or self._back_navigation_pending
        ):
            return
        try:
            if not self.page.history().canGoBack():
                self._sync_navigation_controls()
                return
        except RuntimeError:
            self._sync_navigation_controls()
            return
        self._back_navigation_pending = True
        self._back_navigation_timeout.start()
        self._sync_navigation_controls()
        # Defer the history operation outside the button's signal dispatch.
        QtCore.QTimer.singleShot(0, self._perform_back_navigation)

    def _perform_back_navigation(self):
        if self._browser_disposed:
            return
        try:
            if not self.page.history().canGoBack():
                self._back_navigation_pending = False
                self._back_navigation_timeout.stop()
                self._sync_navigation_controls()
                return
            self.view.back()
        except RuntimeError as exc:
            logger.warning("VP Sheets browser back navigation failed: %s", exc)
            self._navigation_loading = False
            self._back_navigation_pending = False
            self._back_navigation_timeout.stop()
            self.page_status.setText(tr("vp_browser.load_failed"))
            self._sync_navigation_controls()

    def _reload(self):
        if (
            self._browser_disposed
            or self._navigation_loading
            or self._back_navigation_pending
        ):
            return
        self._renderer_crashed = False
        self._navigation_loading = True
        self._sync_navigation_controls()
        try:
            self.view.reload()
        except RuntimeError as exc:
            logger.warning("VP Sheets browser reload failed: %s", exc)
            self._navigation_loading = False
            self.page_status.setText(tr("vp_browser.load_failed"))
            self._sync_navigation_controls()

    def _on_renderer_terminated(self, status, exit_code):
        if self._browser_disposed:
            return
        self._renderer_crashed = True
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        logger.error(
            "VP Sheets WebEngine renderer terminated (status=%s, exit_code=%s)",
            status,
            exit_code,
        )
        self.page_status.setText(tr("vp_browser.renderer_crashed"))
        self._sync_navigation_controls()

    def _update_load_progress(self, progress):
        if progress < 100:
            self.page_status.setText(
                tr('vp_browser.loading_progress', value=int(progress))
            )

    def _on_load_finished(self, ok):
        if self._browser_disposed:
            return
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        self._sync_navigation_controls()
        if not ok:
            if self._renderer_crashed:
                self.page_status.setText(tr("vp_browser.renderer_crashed"))
                return
            self.page_status.setText(tr('vp_browser.load_failed'))
            if not self._external_fallback_opened:
                self._external_fallback_opened = True
                self.page_status.setText(tr('vp_browser.fallback_external'))
                target = self.view.url()
                if not target.isValid() or target.isEmpty():
                    target = QtCore.QUrl(VP_SHEETS_URL)
                QtGui.QDesktopServices.openUrl(target)
            return

        self.page_status.setText(tr('vp_browser.ready'))
        if ok and not self._initial_query_applied:
            self._initial_query_applied = True
            if self.search_query:
                QtCore.QTimer.singleShot(500, self._apply_initial_search)
            else:
                QtCore.QTimer.singleShot(500, self._focus_site_search)

    def _search_from_toolbar(self):
        self.search_query = self.search_input.text().strip()
        self._initial_query_applied = True
        self._apply_initial_search()

    def _focus_site_search(self):
        self.page.runJavaScript(
            build_vp_search_focus_script(self.search_field)
        )

    def _apply_initial_search(self):
        # Fill the selected field in VP Sheets' own search UI.
        self.search_query = self.search_input.text().strip() or self.search_query
        query = json.dumps(self.search_query, ensure_ascii=False)
        search_field = json.dumps(self.search_field)
        script = f"""
        (() => {{
            const query = {query};
            const searchField = {search_field};
            const expectedPlaceholder = 'search by ' + searchField;
            const input = Array.from(document.querySelectorAll('input'))
                .find((element) => String(
                    (element.placeholder || '') + ' ' +
                    (element.getAttribute('aria-label') || '')
                ).toLowerCase().includes(expectedPlaceholder));
            if (!input) return false;
            const setter = Object.getOwnPropertyDescriptor(
                HTMLInputElement.prototype, 'value'
            ).set;
            setter.call(input, query);
            input.dispatchEvent(new Event('input', {{bubbles: true}}));
            input.dispatchEvent(new Event('change', {{bubbles: true}}));
            const button = Array.from(
                document.querySelectorAll('button, input[type="submit"]')
            ).find((element) => String(
                element.innerText || element.value || ''
            ).trim().toLowerCase() === 'search');
            if (button) button.click();
            return true;
        }})()
        """
        self.page.runJavaScript(script)

    def capture_current_sheet(self):
        self.page_status.setText(tr('vp_browser.capture'))
        self.page.runJavaScript(
            VP_CAPTURE_PAGE_SCRIPT,
            self._handle_page_snapshot,
        )

    def closeEvent(self, event):
        self._browser_disposed = True
        self._back_navigation_timeout.stop()
        try:
            self.view.stop()
        except RuntimeError:
            pass
        super().closeEvent(event)

    def _handle_page_snapshot(self, snapshot):
        if self._browser_disposed:
            return
        candidates = extract_vp_sheet_candidates(snapshot)
        if not candidates:
            self.page_status.setText(tr('vp_browser.not_found'))
            QtWidgets.QMessageBox.information(
                self,
                tr('ui.info'),
                tr('vp_browser.not_found_details'),
            )
            return

        self._show_import_preview(candidates)

    def _show_import_preview(self, candidates):
        preview = QtWidgets.QDialog(self)
        preview.setWindowTitle(tr('vp_browser.import_title'))
        preview.setMinimumSize(650, 540)
        layout = QtWidgets.QVBoxLayout(preview)

        layout.addWidget(QtWidgets.QLabel(tr('vp_browser.candidate_label')))
        candidate_list = QtWidgets.QListWidget()
        candidate_list.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        for index, (name, _content) in enumerate(candidates):
            item = QtWidgets.QListWidgetItem(name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
            candidate_list.addItem(item)
        layout.addWidget(candidate_list, 1)

        layout.addWidget(QtWidgets.QLabel(tr('vp_browser.song_name')))
        name_input = QtWidgets.QLineEdit(candidates[0][0])
        layout.addWidget(name_input)

        layout.addWidget(QtWidgets.QLabel(tr('vp_browser.notes')))
        notes_input = QtWidgets.QPlainTextEdit()
        notes_input.setReadOnly(True)
        notes_input.setPlainText(candidates[0][1])
        layout.addWidget(notes_input, 2)

        def select_candidate(row):
            if 0 <= row < len(candidates):
                name, content = candidates[row]
                name_input.setText(name)
                notes_input.setPlainText(content)

        candidate_list.currentRowChanged.connect(select_candidate)
        candidate_list.setCurrentRow(0)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel_button = QtWidgets.QPushButton(tr('ui.cancel'))
        cancel_button.clicked.connect(preview.reject)
        buttons.addWidget(cancel_button)

        add_button = QtWidgets.QPushButton(tr('vp_browser.add_to_local'))
        add_button.setProperty("role", "primary")

        def confirm_import():
            name = name_input.text().strip() or "VP Sheets"
            content = notes_input.toPlainText().strip()
            if not content:
                QtWidgets.QMessageBox.warning(
                    preview, tr('ui.warning'), tr('recording.empty')
                )
                return
            self.song_added.emit(name, content)
            preview.accept()
            self.accept()

        add_button.clicked.connect(confirm_import)
        buttons.addWidget(add_button)
        layout.addLayout(buttons)
        preview.exec()


class UpdateProgressDialog(QtWidgets.QDialog):
    pause_requested = QtCore.pyqtSignal()
    cancel_requested = QtCore.pyqtSignal()

    def __init__(self, version, edition, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("update.progress_title"))
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.setMinimumWidth(440)
        self._allow_close = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        self.heading = QtWidgets.QLabel(
            tr("update.progress_heading", version=version, edition=edition)
        )
        self.heading.setWordWrap(True)
        self.heading.setObjectName("section_label")
        layout.addWidget(self.heading)

        self.status = QtWidgets.QLabel(tr("update.progress_downloading"))
        self.status.setWordWrap(True)
        self.status.setObjectName("status_normal")
        layout.addWidget(self.status)

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(12)
        layout.addWidget(self.progress_bar)

        self.percent_label = QtWidgets.QLabel("0%")
        self.percent_label.setObjectName("status_accent")
        self.percent_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.percent_label)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        self.pause_button = QtWidgets.QPushButton(tr("update.pause"))
        self.pause_button.clicked.connect(self.pause_requested.emit)
        buttons.addWidget(self.pause_button)
        self.cancel_button = QtWidgets.QPushButton(tr("ui.cancel"))
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    def set_progress(self, value):
        value = max(0, min(100, int(value)))
        self.progress_bar.setValue(value)
        self.percent_label.setText(f"{value}%")
        if value >= 96:
            self.status.setText(tr("update.progress_verifying"))

    def set_paused(self, paused):
        self.pause_button.setText(
            tr("update.resume") if paused else tr("update.pause")
        )
        self.status.setText(
            tr("update.progress_paused")
            if paused else tr("update.progress_downloading")
        )

    def set_cancelling(self):
        self.pause_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.status.setText(tr("update.progress_cancelling"))

    def allow_close(self):
        self._allow_close = True
        self.close()

    def closeEvent(self, event):
        if not self._allow_close:
            self.cancel_requested.emit()
            event.ignore()
            return
        super().closeEvent(event)


class SongNotesEditorDialog(QtWidgets.QDialog):
    """Edit a song and jump directly to a selected note."""

    song_saved = QtCore.pyqtSignal(str, int)
    seek_requested = QtCore.pyqtSignal(int)

    def __init__(self, song, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("player.edit_notes"))
        self.setMinimumSize(820, 560)
        self._was_timed = str(song or "").startswith(TIMED_MARKER)
        self._source_prefix = len(TIMED_MARKER) if self._was_timed else 0
        source = str(song or "")
        if self._was_timed:
            source = source[len(TIMED_MARKER):]

        root = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(tr("player.notes_click_hint"))
        hint.setWordWrap(True)
        hint.setObjectName("status_normal")
        root.addWidget(hint)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.note_list = QtWidgets.QListWidget()
        self.selected_note_offset = 0
        self.note_list.setMinimumWidth(210)
        self.note_list.currentRowChanged.connect(self._seek_selected_note)
        splitter.addWidget(self.note_list)

        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(source)
        splitter.addWidget(self.editor)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        self.note_count = QtWidgets.QLabel()
        self.note_count.setObjectName("status_normal")
        root.addWidget(self.note_count)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel = QtWidgets.QPushButton(tr("ui.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QtWidgets.QPushButton(tr("player.save_notes"))
        save.setProperty("role", "primary")
        save.clicked.connect(self._save)
        buttons.addWidget(save)
        root.addLayout(buttons)

        self._rebuild_timer = QtCore.QTimer(self)
        self._rebuild_timer.setSingleShot(True)
        self._rebuild_timer.setInterval(250)
        self._rebuild_timer.timeout.connect(self._rebuild_notes_list)
        self.editor.textChanged.connect(self._rebuild_timer.start)
        self._rebuild_notes_list()

    def _rebuild_notes_list(self):
        selected_offset = None
        current = self.note_list.currentItem()
        if current is not None:
            selected_offset = current.data(QtCore.Qt.ItemDataRole.UserRole)
        text = self.editor.toPlainText()
        self.note_list.blockSignals(True)
        self.note_list.clear()
        display_index = 0
        for match in MIXED_TOKEN_RE.finditer(text):
            token = match.group(1)
            if not token:
                continue
            if self._was_timed and (match.group(4) or "").casefold() == "release":
                continue
            display_index += 1
            offset = self._source_prefix + match.start()
            item = QtWidgets.QListWidgetItem(f"{display_index:04d}   {token[:56]}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, offset)
            self.note_list.addItem(item)
            if selected_offset == offset:
                self.note_list.setCurrentItem(item)
        self.note_list.blockSignals(False)
        self.note_count.setText(
            tr("player.notes_count", count=self.note_list.count())
        )

    def _seek_selected_note(self, row):
        if row < 0:
            return
        item = self.note_list.item(row)
        if item is not None:
            offset = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if offset is not None:
                self.selected_note_offset = int(offset)
                self.seek_requested.emit(self.selected_note_offset)

    def _save(self):
        content = sanitize_note_text(self.editor.toPlainText()).strip()
        if self._was_timed and not content.startswith(TIMED_MARKER):
            content = TIMED_MARKER + content
        if not content:
            QtWidgets.QMessageBox.warning(
                self, tr("ui.warning"), tr("recording.empty")
            )
            return
        self.song_saved.emit(content, self.selected_note_offset)
        self.accept()


class BotGUI(QtWidgets.QWidget):
    _update_requested = QtCore.pyqtSignal()


    def _fill_shared_search_types(self):
        if not hasattr(self, "shared_search_type"):
            return
        selected = self.shared_search_type.currentData()
        self.shared_search_type.blockSignals(True)
        self.shared_search_type.clear()
        self.shared_search_type.addItem(tr('playlist.search_title'), "title")
        self.shared_search_type.addItem(tr('playlist.search_trello'), "trello")
        self.shared_search_type.addItem(tr('playlist.search_label'), "label")
        index = self.shared_search_type.findData(selected)
        self.shared_search_type.setCurrentIndex(index if index >= 0 else 0)
        self.shared_search_type.blockSignals(False)

    def _build_help_text(self):
        hotkeys = self.bot.hotkeys
        labels = {
            "toggle_play": tr("help.toggle_play"),
            "restart": tr("help.restart"),
            "skip_fwd": tr("help.skip_fwd"),
            "skip_back": tr("help.skip_back"),
            "freeze": tr("help.freeze"),
            "next_mode": tr("help.next_mode"),
            "next_song": tr("help.next_song"),
            "stop": tr("help.stop"),
            "record": tr("help.record"),
        }
        parts = []
        for action, label in labels.items():
            combo = hotkeys.get(action, "")
            if combo:
                parts.append(f"{combo.upper()} {label}")
        return " · ".join(parts)

    def _debounce_save_settings(self):
        if self._save_settings_timer is not None:
            try:
                self._save_settings_timer.cancel()
            except Exception:
                pass
        self._save_settings_timer = threading.Timer(0.5, self.bot.save_app_settings)
        self._save_settings_timer.daemon = True
        self._save_settings_timer.start()

    def __init__(self, bot):
        super().__init__()
        self.bot = bot
        self.shared_catalog = []
        self.bundled_shared_catalog = []
        self.online_shared_catalog = []
        self._online_catalog_loaded = False
        self._shared_catalog_thread = None
        self._shared_catalog_worker = None
        self._i18n_widgets = {}
        self._animations = []
        self._rec_pulse_anim = None
        self._rec_pulse_effect = None
        self._last_status = None
        self._last_recording = False
        self._last_playback = False
        self._theme_anim = None
        self._status_flash_effect = None
        self._save_settings_timer = None
        self.update_progress = None
        self._update_dialog = None
        self._update_pause_event = None
        self._update_cancel_event = None
        self._local_playlist_search_names = []
        self._local_playlist_search_timer = QtCore.QTimer(self)
        self._local_playlist_search_timer.setSingleShot(True)
        self._local_playlist_search_timer.setInterval(120)
        self._local_playlist_search_timer.timeout.connect(
            self._apply_local_playlist_filter
        )

        self._update_requested.connect(self.on_state_changed, QtCore.Qt.ConnectionType.QueuedConnection)
        self.bot.input_warning.connect(
            self._show_input_warning,
            QtCore.Qt.ConnectionType.QueuedConnection,
        )
        self.bot.set_gui_update_callback(self._update_requested.emit)
        self._bug_report_shortcut = QtGui.QShortcut(
            QtGui.QKeySequence("Ctrl+Shift+B"), self
        )
        self._bug_report_shortcut.activated.connect(
            lambda: BugReportDialog(self).exec()
        )

        self.setWindowTitle(tr('app.title'))
        self.setWindowOpacity(0.0)
        primary_screen = QtWidgets.QApplication.primaryScreen()
        screen = (
            primary_screen.availableGeometry()
            if primary_screen is not None
            else QtCore.QRect(0, 0, 1280, 800)
        )
        max_width = max(1, screen.width() - 24)
        max_height = max(1, screen.height() - 24)
        minimum_width = min(760, max_width)
        minimum_height = min(600, max_height)
        self.setMinimumSize(minimum_width, minimum_height)
        width = min(960, max_width)
        height = min(800, max_height)
        self.setGeometry(
            screen.x() + max(0, (screen.width() - width) // 2),
            screen.y() + max(0, (screen.height() - height) // 2),
            width,
            height,
        )
        self.load_window_state()

        # A saved window position may belong to a monitor that is no longer
        # connected. Keep the entire window inside the current work area.
        current = self.geometry()
        width = min(max(minimum_width, current.width()), max_width)
        height = min(max(minimum_height, current.height()), max_height)
        x = min(
            max(current.x(), screen.x()),
            screen.x() + screen.width() - width,
        )
        y = min(
            max(current.y(), screen.y()),
            screen.y() + screen.height() - height,
        )
        self.setGeometry(x, y, width, height)

        self._build()
        self._update_mode_ui()

        self.overlay_window = NoteOverlayWindow(bot=self.bot, parent_gui=self)
        self.bot.set_overlay_window(self.overlay_window)

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.refresh)
        self.timer.start(150)

        self.draft_timer = QtCore.QTimer()
        self.draft_timer.timeout.connect(self._autosave_draft)
        self.draft_timer.start(2000)

        self.load_playlist()
        self._refresh_midi_ports()
        if self.bot.midi_out_enabled and self.bot.midi_port_name:
            ok, err = self.bot.open_midi_port(self.bot.midi_port_name)
            if ok:
                self.midi_status_label.setText(tr('midi.connected', name=self.bot.midi_port_name))
            else:
                self.bot.midi_out_enabled = False
                self.midi_enable_check.setChecked(False)
                self.midi_status_label.setText(tr('midi.error'))

        QtCore.QTimer.singleShot(80, self._fade_in)
        QtCore.QTimer.singleShot(300, self.apply_native_titlebar_theme)
        QtCore.QTimer.singleShot(600, self._restore_draft_if_any)

    def _lbl(self, key, parent_layout=None, min_width=None, obj_name=None):
        lbl = QtWidgets.QLabel(tr(key))
        if min_width is not None:
            lbl.setMinimumWidth(min_width)
        if obj_name:
            lbl.setObjectName(obj_name)
        self._i18n_widgets.setdefault(key, []).append(('text', lbl))
        if parent_layout is not None:
            parent_layout.addWidget(lbl)
        return lbl

    def _tr_btn(self, key, parent_layout=None):
        b = HoverButton(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('text', b))
        if parent_layout is not None:
            parent_layout.addWidget(b)
        return b

    def _tr_chk(self, key, parent_layout=None):
        c = QtWidgets.QCheckBox(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('text', c))
        if parent_layout is not None:
            parent_layout.addWidget(c)
        return c

    def _icon_btn(self, text, key, size=32):
        b = HoverButton(text)
        b.setProperty("role", "icon")
        b.setFixedSize(size, size)
        b.setToolTip(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('tooltip', b))
        return b

    def _keep_anim(self, anim, on_finished=None):
        self._animations.append(anim)
        def _cleanup():
            try:
                self._animations.remove(anim)
            except ValueError:
                pass
            if on_finished:
                try: on_finished()
                except Exception: pass
        anim.finished.connect(_cleanup)
        anim.start()

    def _fade_in(self):
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(420); anim.setStartValue(0.0); anim.setEndValue(1.0)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._keep_anim(anim)

    def _animate_theme(self, target_key, duration=260):
        global _current_theme_key
        if self._theme_anim is not None:
            try: self._theme_anim.stop()
            except Exception: pass
        from_theme = dict(get_theme())
        to_theme = dict(THEMES[target_key])
        _current_theme_key = target_key
        color_keys = [k for k, v in to_theme.items()
                        if isinstance(v, str) and (v.startswith('#') or v.startswith('rgb'))]
        from_parsed = {k: _parse_color(from_theme.get(k, to_theme[k])) for k in color_keys}
        to_parsed = {k: _parse_color(to_theme[k]) for k in color_keys}
        app = QtWidgets.QApplication.instance()
        if app is None: return
        anim = QtCore.QVariantAnimation()
        anim.setStartValue(0.0); anim.setEndValue(1.0)
        anim.setDuration(duration)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.InOutCubic)
        def tick(t):
            merged = dict(to_theme)
            for k in color_keys:
                merged[k] = _rgba_to_str(_lerp_rgba(from_parsed[k], to_parsed[k], t))
            app.setStyleSheet(build_qss(merged))
            if self.overlay_window:
                ov = self.overlay_window
                ov.bg_color = merged.get('overlay_bg', ov.bg_color)
                ov.text_color = merged.get('overlay_text', ov.text_color)
                ov.accent_color = merged.get('overlay_accent', ov.accent_color)
                ov.highlight_bg = merged.get('overlay_highlight', ov.highlight_bg)
                ov.apply_settings()
        def done():
            apply_theme(app)
            self.apply_native_titlebar_theme()
            if self.overlay_window:
                self.overlay_window._apply_theme_from_current()
                self.overlay_window.apply_settings()
            self.bot.save_app_settings()
            self._theme_anim = None
        anim.valueChanged.connect(tick)
        anim.finished.connect(done)
        self._theme_anim = anim
        anim.start()

    def apply_native_titlebar_theme(self):
        """Tint the native Windows caption to match the currently selected theme."""
        if os.name != "nt":
            return
        try:
            import ctypes

            theme = get_theme()
            window_handle = int(self.winId())
            dwmapi = ctypes.WinDLL("dwmapi")
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
            for attribute, key in (
                (35, "bg"),       # DWMWA_CAPTION_COLOR
                (36, "text"),     # DWMWA_TEXT_COLOR
                (34, "border"),   # DWMWA_BORDER_COLOR
            ):
                color = QtGui.QColor(theme[key])
                colorref = (
                    color.red() | (color.green() << 8) | (color.blue() << 16)
                )
                value = ctypes.c_uint(colorref)
                dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(window_handle),
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
        except Exception as exc:
            logger.debug("Native title-bar tint is unavailable: %s", exc)

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        tb = QtWidgets.QFrame()
        tb.setObjectName("titlebar"); tb.setFixedHeight(46)
        tbl = QtWidgets.QHBoxLayout(tb)
        tbl.setContentsMargins(18, 0, 14, 0); tbl.setSpacing(8)
        title = QtWidgets.QLabel("AstraKeys"); title.setObjectName("app_title")
        tbl.addWidget(title); tbl.addStretch()

        self.theme_btn = self._icon_btn("🎨", 'titlebar.theme_tooltip')
        self.theme_btn.clicked.connect(self._cycle_theme); tbl.addWidget(self.theme_btn)
        self.custom_theme_btn = self._icon_btn("🖌", 'titlebar.custom_theme')
        self.custom_theme_btn.clicked.connect(self._open_custom_theme); tbl.addWidget(self.custom_theme_btn)
        self.lang_combo = QtWidgets.QComboBox()
        for code in SUPPORTED_LANGS:
            self.lang_combo.addItem(LANG_LABELS[code], code)
        self.lang_combo.setCurrentIndex(SUPPORTED_LANGS.index(tr_obj.lang))
        self.lang_combo.setFixedWidth(120)
        self.lang_combo.currentIndexChanged.connect(self._change_lang)
        tbl.addWidget(self.lang_combo)
        self.bug_report_btn = self._tr_btn("bug.report")
        self.bug_report_btn.setMinimumWidth(132)
        self.bug_report_btn.setToolTip("Ctrl+Shift+B")
        self.bug_report_btn.clicked.connect(
            lambda: BugReportDialog(self).exec()
        )
        tbl.addWidget(self.bug_report_btn)
        self.log_btn = self._icon_btn("📋", 'titlebar.log_tooltip')
        self.log_btn.clicked.connect(lambda: LogViewerDialog(self).exec())
        tbl.addWidget(self.log_btn)
        self.about_btn = self._icon_btn("ⓘ", 'titlebar.about_tooltip')
        self.about_btn.clicked.connect(self.show_about)
        tbl.addWidget(self.about_btn)
        root.addWidget(tb)

        accent = QtWidgets.QFrame(); accent.setObjectName("accent_line"); accent.setFixedHeight(1)
        root.addWidget(accent)

        body = QtWidgets.QWidget()
        bl = QtWidgets.QHBoxLayout(body)
        bl.setContentsMargins(16, 14, 16, 14); bl.setSpacing(16)

        left_panel = QtWidgets.QWidget(body)
        left_panel.setMinimumWidth(280)
        left = QtWidgets.QVBoxLayout(left_panel)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)

        self.playlist_tabs = QtWidgets.QTabWidget()

        local_page = QtWidgets.QWidget()
        local_layout = QtWidgets.QVBoxLayout(local_page)
        local_layout.setContentsMargins(8, 8, 8, 8)
        local_layout.setSpacing(8)
        self.playlist_section_label = self._lbl('playlist.section', local_layout, obj_name='section_label')
        self.local_search_input = QtWidgets.QLineEdit()
        self.local_search_input.setPlaceholderText(
            tr('playlist.local_search_placeholder')
        )
        self.local_search_input.setClearButtonEnabled(True)
        self._i18n_widgets.setdefault(
            'playlist.local_search_placeholder', []
        ).append(('placeholder', self.local_search_input))
        self.local_search_input.textChanged.connect(
            self._queue_local_playlist_filter
        )
        local_layout.addWidget(self.local_search_input)

        self.local_playlist_count = QtWidgets.QLabel()
        self.local_playlist_count.setObjectName("status_normal")
        local_layout.addWidget(self.local_playlist_count)

        self.song_list = QtWidgets.QListWidget()
        self.song_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.song_list.model().rowsMoved.connect(self.handle_rows_moved)
        self.song_list.currentRowChanged.connect(self._on_song_selected)
        local_layout.addWidget(self.song_list, 1)

        pl_btns = (
            QtWidgets.QVBoxLayout()
            if BUILD_FLAVOR == "lite"
            else QtWidgets.QHBoxLayout()
        )
        pl_btns.setSpacing(4)
        playlist_actions = [
            ("＋", 'playlist.add_tooltip', 'playlist.action_add', self.add_song),
            ("🗑", 'playlist.remove_tooltip', 'playlist.action_remove', self.remove_song),
            ("✏", 'playlist.rename_tooltip', 'playlist.action_rename', self.rename_song),
            ("💾", 'playlist.save_tooltip', 'playlist.action_save', self.save_playlist),
            ("📂", 'playlist.load_tooltip', 'playlist.action_load', self.load_playlist_dialog),
            ("📚", 'playlist.bulk_import_tooltip', 'playlist.action_bulk', self.import_songs_bulk),
        ]
        lite_action_row = None
        for index, (symbol, tip_key, label_key, callback) in enumerate(playlist_actions):
            button = self._icon_btn(symbol, tip_key)
            button.clicked.connect(callback)
            if BUILD_FLAVOR == "lite":
                button.setText(tr(label_key))
                button.setFixedSize(96, 32)
                self._i18n_widgets.setdefault(label_key, []).append(('text', button))
                if index % 3 == 0:
                    lite_action_row = QtWidgets.QHBoxLayout()
                    lite_action_row.setSpacing(5)
                    pl_btns.addLayout(lite_action_row)
                lite_action_row.addWidget(button)
            else:
                pl_btns.addWidget(button)
        self.publish_song_btn = self._icon_btn("☁", 'playlist.publish_tooltip')
        self.publish_song_btn.clicked.connect(self.publish_selected_song)
        if BUILD_FLAVOR == "lite":
            self.publish_song_btn.hide()
        else:
            pl_btns.addWidget(self.publish_song_btn)
        pl_btns.addStretch()
        local_layout.addLayout(pl_btns)
        if BUILD_FLAVOR == "lite":
            lite_import_row = QtWidgets.QHBoxLayout()
            self.lite_vp_button = self._tr_btn('playlist.open_shared', lite_import_row)
            self.lite_vp_button.clicked.connect(self.open_shared_catalog)
            self.lite_clipboard_button = self._tr_btn('playlist.import_clipboard', lite_import_row)
            self.lite_clipboard_button.clicked.connect(self.import_shared_song_from_clipboard)
            local_layout.addLayout(lite_import_row)
        self.playlist_tabs.addTab(local_page, tr('playlist.local_tab'))

        shared_page = QtWidgets.QWidget()
        shared_layout = QtWidgets.QVBoxLayout(shared_page)
        shared_layout.setContentsMargins(8, 8, 8, 8)
        shared_layout.setSpacing(8)
        shared_intro = self._lbl(
            'playlist.shared_intro',
            shared_layout,
            obj_name='status_normal',
        )
        shared_intro.setWordWrap(True)

        search_row = QtWidgets.QHBoxLayout()
        self.shared_search_type = QtWidgets.QComboBox()
        self._fill_shared_search_types()
        self.shared_search_type.setMinimumWidth(128)
        search_row.addWidget(self.shared_search_type)

        self.shared_search_input = QtWidgets.QLineEdit()
        self.shared_search_input.setPlaceholderText(tr('playlist.shared_search_placeholder'))
        self._i18n_widgets.setdefault(
            'playlist.shared_search_placeholder', []
        ).append(('placeholder', self.shared_search_input))
        self.shared_search_input.textChanged.connect(self.refresh_shared_catalog)
        search_row.addWidget(self.shared_search_input, 1)
        shared_layout.addLayout(search_row)

        self.shared_catalog_info = QtWidgets.QLabel()
        self.shared_catalog_info.setObjectName("status_normal")
        shared_layout.addWidget(self.shared_catalog_info)

        self.shared_song_list = QtWidgets.QListWidget()
        self.shared_song_list.itemDoubleClicked.connect(
            lambda _item: self.add_shared_selected_to_local()
        )
        shared_layout.addWidget(self.shared_song_list, 1)

        self.shared_song_name_input = QtWidgets.QLineEdit()
        self.shared_song_name_input.setPlaceholderText(
            tr('playlist.shared_name_placeholder')
        )
        self._i18n_widgets.setdefault(
            'playlist.shared_name_placeholder', []
        ).append(('placeholder', self.shared_song_name_input))
        shared_layout.addWidget(self.shared_song_name_input)

        shared_buttons = QtWidgets.QHBoxLayout()
        shared_buttons.setSpacing(6)
        self.open_shared_btn = self._tr_btn(
            'playlist.open_shared', shared_buttons
        )
        self.open_shared_btn.clicked.connect(self.open_shared_catalog)
        self.add_shared_btn = self._tr_btn(
            'playlist.add_shared_selected', shared_buttons
        )
        self.add_shared_btn.clicked.connect(self.add_shared_selected_to_local)
        self.add_clipboard_btn = self._tr_btn(
            'playlist.import_clipboard', shared_buttons
        )
        self.add_clipboard_btn.clicked.connect(
            self.import_shared_song_from_clipboard
        )
        self.refresh_shared_btn = self._tr_btn(
            'playlist.refresh_online', shared_buttons
        )
        self.refresh_shared_btn.clicked.connect(
            self.refresh_online_shared_catalog
        )
        shared_layout.addLayout(shared_buttons)

        shared_note = self._lbl(
            'playlist.shared_api_note',
            shared_layout,
            obj_name='status_normal',
        )
        shared_note.setWordWrap(True)

        self.playlist_tabs.addTab(shared_page, tr('playlist.shared_tab'))
        self.playlist_tabs.currentChanged.connect(self._on_playlist_tab_changed)
        left.addWidget(self.playlist_tabs, 1)

        left_row_a = QtWidgets.QHBoxLayout()
        self.manage_btn = self._tr_btn('playlist.manage_recordings')
        self.manage_btn.clicked.connect(self.open_recordings_manager)
        left_row_a.addWidget(self.manage_btn)
        self.overlay_btn = self._tr_btn('playlist.overlay')
        self.overlay_btn.clicked.connect(self.toggle_overlay)
        left_row_a.addWidget(self.overlay_btn)
        left.addLayout(left_row_a)

        left_row_b = QtWidgets.QHBoxLayout()
        self.history_btn = self._tr_btn('playlist.history')
        self.history_btn.clicked.connect(self.open_history)
        left_row_b.addWidget(self.history_btn)
        self.hotkeys_btn = self._tr_btn('playlist.hotkeys')
        self.hotkeys_btn.clicked.connect(self.open_hotkeys)
        left_row_b.addWidget(self.hotkeys_btn)
        left.addLayout(left_row_b)

        self.converter_btn = self._tr_btn('converter.open', left)
        self.converter_btn.clicked.connect(self.open_converter)

        right_panel = QtWidgets.QWidget(body)
        right_panel.setMinimumWidth(360)
        right = QtWidgets.QVBoxLayout(right_panel)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        self._lbl('player.section', right, obj_name='section_label')
        self.song_input = QtWidgets.QTextEdit()
        self.song_input.setPlaceholderText(tr('player.input_placeholder'))
        self.song_input.setFixedHeight(60)
        self._i18n_widgets.setdefault('player.input_placeholder', []).append(('placeholder', self.song_input))
        right.addWidget(self.song_input)
        self.song_display = QtWidgets.QTextEdit()
        self.song_display.setObjectName("song_display")
        self.song_display.setReadOnly(True)
        self.song_display.setFixedHeight(76)
        right.addWidget(self.song_display)

        notes_tools = QtWidgets.QHBoxLayout()
        self.edit_notes_btn = self._tr_btn("player.edit_notes", notes_tools)
        self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)
        notes_tools.addStretch()
        right.addLayout(notes_tools)

        transport = QtWidgets.QHBoxLayout(); transport.setSpacing(6)
        self.play_btn = HoverButton("▶")
        self.play_btn.setProperty("role", "primary")
        self.play_btn.setFixedHeight(36); self.play_btn.setMinimumWidth(100)
        self.play_btn.setToolTip(tr('player.start_tooltip'))
        self._i18n_widgets.setdefault('player.start_tooltip', []).append(('tooltip', self.play_btn))
        self.play_btn.clicked.connect(self.toggle_play)
        transport.addWidget(self.play_btn)

        self.freeze_btn = HoverButton("❄ " + tr("player.freeze_label"))
        self.freeze_btn.setProperty("role", "icon")
        self.freeze_btn.setFixedHeight(36)
        self.freeze_btn.setCheckable(True)
        self.freeze_btn.setToolTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setStatusTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setAccessibleName(tr("player.freeze_tooltip"))
        self.freeze_btn.toggled.connect(self._on_freeze_toggled)
        transport.addWidget(self.freeze_btn)

        self.rec_btn = QtWidgets.QPushButton("●")
        self.rec_btn.setProperty("role", "icon")
        self.rec_btn.setFixedHeight(36); self.rec_btn.setMinimumWidth(110)
        self.rec_btn.setToolTip(tr('player.record_tooltip'))
        self._i18n_widgets.setdefault('player.record_tooltip', []).append(('tooltip', self.rec_btn))
        self.rec_btn.clicked.connect(self.toggle_recording)
        transport.addWidget(self.rec_btn)

        self.playback_btn = HoverButton("🎵 " + tr("player.btn_playback"))
        self.playback_btn.setProperty("role", "icon")
        self.playback_btn.setFixedHeight(36)
        self.playback_btn.setToolTip(tr('player.playback_tooltip'))
        self.playback_btn.setStatusTip(tr('player.playback_tooltip'))
        self.playback_btn.setAccessibleName(tr('player.playback_tooltip'))
        self._i18n_widgets.setdefault('player.playback_tooltip', []).append(('tooltip', self.playback_btn))
        self.playback_btn.clicked.connect(self.load_and_play)
        transport.addWidget(self.playback_btn)

        self.stop_btn = HoverButton("■ " + tr("player.btn_stop_playback"))
        self.stop_btn.setProperty("role", "icon")
        self.stop_btn.setFixedHeight(36)
        self.stop_btn.setToolTip(tr('player.stop_playback_tooltip'))
        self.stop_btn.setStatusTip(tr('player.stop_playback_tooltip'))
        self.stop_btn.setAccessibleName(tr('player.stop_playback_tooltip'))
        self._i18n_widgets.setdefault('player.stop_playback_tooltip', []).append(('tooltip', self.stop_btn))
        self.stop_btn.clicked.connect(self.bot.stop_playback)
        self.stop_btn.hide()
        transport.addWidget(self.stop_btn)

        self.pause_btn = HoverButton("⏸")
        self.pause_btn.setProperty("role", "icon")
        self.pause_btn.setFixedHeight(36); self.pause_btn.setMinimumWidth(110)
        self.pause_btn.setToolTip(tr('player.pause_tooltip'))
        self.pause_btn.setStatusTip(tr('player.pause_tooltip'))
        self.pause_btn.setAccessibleName(tr('player.pause_tooltip'))
        self._i18n_widgets.setdefault('player.pause_tooltip', []).append(('tooltip', self.pause_btn))
        self.pause_btn.clicked.connect(self.bot.toggle_playback_pause)
        self.pause_btn.hide()
        transport.addWidget(self.pause_btn)

        self.next_song_btn = self._icon_btn("⏭", 'player.next_song_tooltip', size=36)
        self.next_song_btn.setAccessibleName(tr('player.next_song_tooltip'))
        self.next_song_btn.setStatusTip(tr('player.next_song_tooltip'))
        self.next_song_btn.clicked.connect(lambda: (self.bot.next_song(), self.refresh()))
        transport.addWidget(self.next_song_btn)
        self.next_mode_btn = self._icon_btn("🔀", 'player.next_mode_tooltip', size=36)
        self.next_mode_btn.setAccessibleName(tr('player.next_mode_tooltip'))
        self.next_mode_btn.setStatusTip(tr('player.next_mode_tooltip'))
        self.next_mode_btn.clicked.connect(self.next_mode)
        transport.addWidget(self.next_mode_btn)
        transport.addStretch()
        right.addLayout(transport)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._settings_tab(), tr('settings.tab_params'))
        self.tabs.addTab(self._midi_tab(), tr('settings.tab_midi'))
        right.addWidget(self.tabs, 1)

        # A splitter makes the playlist and player independently resizable.
        # The right-hand player receives more space by default, while the
        # minimum widths keep controls readable on compact desktop windows.
        self.main_splitter = QtWidgets.QSplitter(
            QtCore.Qt.Orientation.Horizontal, body
        )
        self.main_splitter.setHandleWidth(6)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.addWidget(left_panel)
        self.main_splitter.addWidget(right_panel)
        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 5)
        self.main_splitter.setSizes([380, 620])
        bl.addWidget(self.main_splitter, 1)
        root.addWidget(body, 1)

        sb = QtWidgets.QFrame(); sb.setFixedHeight(26)
        sbl = QtWidgets.QHBoxLayout(sb); sbl.setContentsMargins(18, 0, 18, 0)
        self.status_label = QtWidgets.QLabel(tr('status.idle'))
        self.status_label.setObjectName("status_accent")
        sbl.addWidget(self.status_label)
        self.mode_lbl = QtWidgets.QLabel(""); self.mode_lbl.setObjectName("status_normal")
        sbl.addWidget(self.mode_lbl)
        self.tr_lbl = QtWidgets.QLabel(""); self.tr_lbl.setObjectName("status_normal")
        sbl.addWidget(self.tr_lbl)
        self.spd_lbl = QtWidgets.QLabel(""); self.spd_lbl.setObjectName("status_normal")
        sbl.addWidget(self.spd_lbl)
        self.auto_lbl = QtWidgets.QLabel(""); self.auto_lbl.setObjectName("status_normal")
        sbl.addWidget(self.auto_lbl)
        sbl.addStretch()
        self.pos_lbl = QtWidgets.QLabel("0/0"); self.pos_lbl.setObjectName("status_pos")
        sbl.addWidget(self.pos_lbl)
        root.addWidget(sb)

        self.hint = self._lbl('help.text', obj_name='status_normal')
        self.hint.setContentsMargins(18, 3, 18, 8)
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        self._configure_edition_ui()

    def _configure_edition_ui(self):
        """Keep Lite focused on playlist, playback and essential game controls."""
        # Mode is already selectable in Settings; the extra toolbar toggle did
        # the same thing and created a second place to change the same setting.
        self.next_mode_btn.hide()
        if BUILD_FLAVOR != "lite":
            return

        self.custom_theme_btn.hide()
        self.log_btn.hide()
        if self.playlist_tabs.count() > 1:
            self.playlist_tabs.removeTab(1)
        self.playlist_tabs.tabBar().hide()
        if self.tabs.count() > 1:
            self.tabs.removeTab(1)
        self.tabs.tabBar().hide()

        for widget in (
            self.manage_btn,
            self.history_btn,
            self.hotkeys_btn,
            self.converter_btn,
            self.rec_btn,
            self.playback_btn,
            self.stop_btn,
            self.pause_btn,
            self.audio_enable_check,
            self.hint,
            self.mode_lbl,
            self.spd_lbl,
            self.auto_lbl,
        ):
            widget.hide()

        self.publish_song_btn.hide()

    def _settings_tab(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(16, 14, 16, 14); v.setSpacing(8)
        row = QtWidgets.QHBoxLayout()
        self._lbl('settings.mode_label', row)
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems([tr('settings.mode1'), tr('settings.mode2')])
        self.mode_combo.setCurrentIndex(self.bot.mode - 1)
        self.mode_combo.currentIndexChanged.connect(self.mode_changed)
        row.addWidget(self.mode_combo, 1)
        v.addLayout(row)
        self.min_slider, self.min_lbl = self._slider_row(v, 'settings.min_delay', 0, 200,
                                                            self.bot.min_note_delay, self.min_delay_changed)
        self.max_slider, self.max_lbl = self._slider_row(v, 'settings.max_delay', 0, 500,
                                                            self.bot.max_note_delay, self.max_delay_changed)
        self.game_mistakes_check = self._tr_chk('settings.game_mistakes', v)
        self.game_mistakes_check.setChecked(self.bot.game_mistakes_enabled)
        self.game_mistakes_check.toggled.connect(self._on_game_mistakes_toggled)
        self.mistakes_hint = self._lbl(
            'settings.game_mistakes_hint', v, obj_name='status_normal'
        )
        self.mistakes_hint.setWordWrap(True)
        self.mistake_slider, self.mistake_percent_lbl = self._slider_row(
            v,
            'settings.mistake_percent',
            0,
            100,
            self.bot.game_mistake_percent,
            self._on_game_mistake_percent_changed,
        )
        self.mistake_percent_lbl.setText(f"{self.bot.game_mistake_percent}%")
        self._update_game_mistakes_ui()
        spd_row = QtWidgets.QHBoxLayout()
        self._lbl('settings.speed', spd_row, min_width=180)
        self.speed_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.speed_slider.setRange(50, 200)
        self.speed_slider.setValue(int(self.bot.speed * 100))
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        spd_row.addWidget(self.speed_slider, 1)
        self.speed_lbl = QtWidgets.QLabel(f"{self.bot.speed:.2f}×")
        self.speed_lbl.setMinimumWidth(60)
        spd_row.addWidget(self.speed_lbl)
        v.addLayout(spd_row)
        pedal_bpm_row = QtWidgets.QHBoxLayout()
        self.play_with_pedal_check = self._tr_chk(
            'audio.play_with_pedal', pedal_bpm_row
        )
        self.play_with_pedal_check.setChecked(
            not bool(self.bot.auto_play_no_pedal)
        )
        self.play_with_pedal_check.toggled.connect(
            self._on_play_with_pedal_toggled
        )

        self.bpm_controls_widget = QtWidgets.QWidget()
        bpm_layout = QtWidgets.QHBoxLayout(self.bpm_controls_widget)
        bpm_layout.setContentsMargins(0, 0, 0, 0)
        bpm_layout.setSpacing(6)
        self._lbl('settings.bpm', bpm_layout, min_width=88)
        self.bpm_spin = QtWidgets.QSpinBox()
        self.bpm_spin.setRange(1, 1000)
        self.bpm_spin.setValue(self.bot.bpm)
        self.bpm_spin.setMaximumWidth(92)
        self.bpm_spin.valueChanged.connect(self._on_bpm_changed)
        bpm_layout.addWidget(self.bpm_spin)
        self.bpm_lbl = QtWidgets.QLabel("")
        self.bpm_lbl.setMinimumWidth(112)
        bpm_layout.addWidget(self.bpm_lbl)
        pedal_bpm_row.addWidget(self.bpm_controls_widget, 1)
        v.addLayout(pedal_bpm_row)
        self._refresh_bpm_label(self.bot.bpm)
        self._update_pedal_bpm_visibility()
        self.audio_enable_check = self._tr_chk('settings.speaker_enable', v)
        self.audio_enable_check.setChecked(self.bot.audio_enabled)
        self.audio_enable_check.toggled.connect(self._on_audio_toggle)
        row2 = QtWidgets.QHBoxLayout()
        u = self._tr_btn('settings.update_btn', row2)
        u.clicked.connect(self.gui_update_client)
        p = self._tr_btn('settings.pedal_btn', row2)
        p.clicked.connect(self.open_pedal_settings)
        row2.addStretch()
        v.addLayout(row2)
        v.addStretch()
        return w

    def _midi_tab(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(16, 14, 16, 14); v.setSpacing(10)
        self.midi_enable_check = self._tr_chk('midi.enable', v)
        self.midi_enable_check.setChecked(self.bot.midi_out_enabled)
        self.midi_enable_check.toggled.connect(self._on_midi_toggle)
        row = QtWidgets.QHBoxLayout()
        self._lbl('midi.port', row)
        self.midi_port_combo = QtWidgets.QComboBox()
        row.addWidget(self.midi_port_combo, 1)
        ref = self._icon_btn("⟳", 'midi.refresh_tooltip'); ref.clicked.connect(self._refresh_midi_ports)
        row.addWidget(ref)
        v.addLayout(row)
        test = self._tr_btn('midi.test', v); test.clicked.connect(self._midi_test)
        self.midi_status_label = QtWidgets.QLabel(tr('midi.no_ports'))
        self.midi_status_label.setObjectName("status_normal")
        v.addWidget(self.midi_status_label)
        hint = self._lbl('midi.hint', v, obj_name='status_normal'); hint.setWordWrap(True)
        v.addStretch()
        return w

    def _slider_row(self, parent, key, lo, hi, val, cb):
        row = QtWidgets.QHBoxLayout()
        self._lbl(key, row, min_width=180)
        s = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        s.setRange(lo, hi); s.setValue(val)
        s.valueChanged.connect(cb)
        row.addWidget(s, 1)
        vl = QtWidgets.QLabel(str(val)); vl.setMinimumWidth(40)
        vl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        row.addWidget(vl)
        parent.addLayout(row)
        return s, vl

    def _update_mode_ui(self):
        is_delay_mode = (self.bot.mode == 2)
        for w in (self.min_slider, self.max_slider, self.min_lbl, self.max_lbl):
            w.setEnabled(is_delay_mode)

    def _retranslate_ui(self):
        for key, items in self._i18n_widgets.items():
            text = tr(key)
            for kind, widget in items:
                try:
                    if kind == 'text': widget.setText(text)
                    elif kind == 'tooltip': widget.setToolTip(text)
                    elif kind == 'placeholder': widget.setPlaceholderText(text)
                except Exception:
                    pass
        self.setWindowTitle(tr('app.title'))
        self.apply_native_titlebar_theme()
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        self.mode_combo.addItems([tr('settings.mode1'), tr('settings.mode2')])
        self.mode_combo.setCurrentIndex(self.bot.mode - 1)
        self.mode_combo.blockSignals(False)
        self.tabs.setTabText(0, tr('settings.tab_params'))
        self.tabs.setTabText(1, tr('settings.tab_midi'))
        self.playlist_tabs.setTabText(0, tr('playlist.local_tab'))
        self.playlist_tabs.setTabText(1, tr('playlist.shared_tab'))
        self._fill_shared_search_types()
        self.refresh_shared_catalog()
        self._refresh_midi_ports()
        if hasattr(self, 'overlay_window') and self.overlay_window:
            self.overlay_window.refresh_tooltips()
        self.refresh()

    def _autosave_draft(self):
        try: save_draft(self.song_input.toPlainText())
        except Exception: pass

    def _restore_draft_if_any(self):
        draft = load_draft()
        if not draft.strip(): return
        reply = QtWidgets.QMessageBox.question(
            self, tr('draft.title'), tr('draft.text'),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self.song_input.setPlainText(draft)
        else:
            save_draft("")

    def _change_lang(self, idx):
        code = self.lang_combo.itemData(idx)
        if not code: return
        tr_obj.set_lang(code)
        self.bot.save_app_settings()
        self._retranslate_ui()

    def _cycle_theme(self):
        keys = list(THEMES.keys())
        i = keys.index(_current_theme_key)
        self._animate_theme(keys[(i + 1) % len(keys)], duration=260)

    def _open_custom_theme(self):
        dlg = CustomThemeDialog(self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            accent, bg, text = dlg.get_colors()
            is_dark = QtGui.QColor(bg).lightness() < 128
            panel = QtGui.QColor(bg).lighter(115).name() if is_dark else QtGui.QColor(bg).darker(105).name()
            panel_alt = QtGui.QColor(bg).lighter(125).name() if is_dark else QtGui.QColor(bg).darker(110).name()
            inp = QtGui.QColor(bg).lighter(110).name() if is_dark else QtGui.QColor(bg).darker(103).name()
            border = QtGui.QColor(bg).lighter(150).name() if is_dark else QtGui.QColor(bg).darker(130).name()
            text_muted = QtGui.QColor(text).darker(140).name() if is_dark else QtGui.QColor(text).lighter(140).name()
            text_dim = QtGui.QColor(text).darker(180).name() if is_dark else QtGui.QColor(text).lighter(180).name()
            THEMES["custom"] = _mk_theme(
                "custom", "theme_custom.title", is_dark,
                bg, panel_alt, panel, panel_alt, inp, text, text_muted, text_dim,
                accent, accent, accent, text if is_dark else bg, border)
            self._animate_theme("custom", duration=200)

    def toggle_play(self):
        self.bot.toggle_play_smart()
        self.refresh()

    def _on_freeze_toggled(self, checked):
        self.bot.freeze_note = bool(checked)
        self.bot._gui_update()

    @staticmethod
    def _timed_playback_event_index(song, source_offset):
        """Map a timed-note text offset to its parsed playback event index."""
        if not isinstance(song, str) or not song.startswith(TIMED_MARKER):
            return 0

        content = song[len(TIMED_MARKER):]
        relative_offset = max(0, int(source_offset) - len(TIMED_MARKER))
        selected = next(
            (
                match for match in MIXED_TOKEN_RE.finditer(content)
                if match.start() >= relative_offset
                and (match.group(4) or "").casefold() != "release"
            ),
            None,
        )
        if selected is None:
            return 0

        raw_key = selected.group(1).strip()
        ctrl = "~" in raw_key
        raw_key = raw_key.replace("~", "").strip()
        if raw_key.startswith("[") and raw_key.endswith("]"):
            raw_key = "".join(raw_key[1:-1].split())
        keys = "".join(char for char in raw_key if char in ROBLOX_KEYS)
        target_time = (
            round(
                float(selected.group(2))
                * (0.0001 if (selected.group(3) or "").casefold() == "g" else 0.001),
                4,
            )
            if selected.group(2) is not None else None
        )
        events = parse_timed_note_text(content) or []

        for event_index, event in enumerate(events):
            if event.get("action") != "press" or event.get("key") != keys:
                continue
            if bool(event.get("ctrl")) != ctrl:
                continue
            if target_time is None or abs(float(event["time"]) - target_time) <= 0.0001:
                return event_index

        # A malformed or unusual legacy timed stream should still seek to a
        # nearby event instead of silently restarting from the beginning.
        if target_time is not None:
            for event_index, event in enumerate(events):
                if float(event["time"]) >= target_time:
                    return event_index
        return 0

    def open_song_notes_editor(self):
        index = self.song_list.currentRow()
        if not 0 <= index < len(self.bot.playlist):
            return
        _name, content = self.bot.playlist[index]
        dialog = SongNotesEditorDialog(content, self)
        dialog.seek_requested.connect(
            lambda offset: self._seek_song_note(index, offset)
        )
        dialog.song_saved.connect(
            lambda updated, start_offset: self._save_edited_song(
                index, updated, start_offset
            )
        )
        dialog.exec()

    def _seek_song_note(self, index, offset):
        if not 0 <= index < len(self.bot.playlist):
            return
        if index != self.bot.song_index:
            self._on_song_selected(index)
        self.bot.playing = False
        if self.bot.is_playback:
            self.bot.stop_playback()
        self.bot.release_all()
        self.bot.note_index = max(0, min(int(offset), len(self.bot.song)))
        self.bot.playback_start_index = self._timed_playback_event_index(
            self.bot.song, offset
        )
        self.bot.progress = (
            int(self.bot.note_index * 100 / len(self.bot.song))
            if self.bot.song else 0
        )
        self.bot._reset_ctrl_state()
        self.bot._gui_update()
        self.refresh()

    def _save_edited_song(self, index, updated, start_offset=0):
        if not 0 <= index < len(self.bot.playlist):
            return
        self.bot.playing = False
        if self.bot.is_playback:
            self.bot.stop_playback()
        self.bot.release_all()
        name, old_content = self.bot.playlist[index]
        self.bot.playlist[index] = (name, updated)
        item = self.song_list.item(index)
        if item is not None:
            item.setData(QtCore.Qt.ItemDataRole.UserRole, updated)
        if index == self.bot.song_index:
            self.bot.song = updated
            self.bot.note_index = max(0, min(int(start_offset), len(updated)))
            self.bot.playback_start_index = self._timed_playback_event_index(
                updated, start_offset
            )
            self.bot.progress = (
                int(self.bot.note_index * 100 / len(updated)) if updated else 0
            )
            self.bot.frozen_note_index = self.bot.note_index
            self.bot._reset_ctrl_state()
        if not self._save_playlist_silent():
            self.bot.playlist[index] = (name, old_content)
            if item is not None:
                item.setData(QtCore.Qt.ItemDataRole.UserRole, old_content)
            if index == self.bot.song_index:
                self.bot.song = old_content
                self.bot.note_index = 0
                self.bot.progress = 0
                self.bot.frozen_note_index = 0
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("playlist.save_failed")
            )
            self.refresh()
            return
        self._song_display_cache = None
        self._song_display_last_pos = -1
        self.refresh()
        self.status_label.setText(tr("player.notes_saved"))

    def toggle_recording(self):
        if self.bot.is_recording:
            name, ok = QtWidgets.QInputDialog.getText(
                self, tr('recording.name_title'), tr('recording.name_label'),
                text=self.bot.recording_song_name)
            if ok:
                self.bot.stop_recording(custom_name=name.strip() if name.strip() else None)
            else:
                self.bot.stop_recording()
        else:
            self.bot.start_recording()

    def load_and_play(self):
        RecordingsManagerDialog(self.bot, self).exec()

    def toggle_overlay(self):
        if self.overlay_window.isVisible():
            self.overlay_window.hide_with_fade()
            return

        # Предзаполняем данные оверлея ПЕРЕД показом,
        # чтобы окошко не было пустым, даже если песня ещё не играет.
        song = self.bot.song or ""
        if song and not song.startswith(TIMED_MARKER):
            self.overlay_window.update_notes(song, self.bot.note_index)

        self.overlay_window.update_metadata(
            self.bot.song_name,
            self.bot.progress,
            self.bot.playing,
            self.bot.is_playback,
        )

        self.overlay_window.show_with_fade()

    def open_history(self):
        PlayHistoryDialog(self.bot, self).exec()

    def open_hotkeys(self):
        HotkeySettingsDialog(self.bot, self).exec()

    def open_converter(self):
        dialog = ConverterDialog(self)
        dialog.add_to_player.connect(self._add_converted_song)
        dialog.exec()

    def _add_converted_song(self, content, suggested_name):
        sanitized = self.bot.sanitize_song(content)
        if not sanitized.strip():
            QtWidgets.QMessageBox.warning(
                self, tr('ui.error'), tr('recording.empty')
            )
            return

        base_name = (suggested_name or "MIDI").strip() or "MIDI"
        existing = {name.casefold() for name, _song in self.bot.playlist}
        name = base_name
        suffix = 2
        while name.casefold() in existing:
            name = f"{base_name} ({suffix})"
            suffix += 1

        self.bot.playlist.append((name, sanitized))
        self.bot.song_index = len(self.bot.playlist) - 1
        self.bot.song_name = name
        self.bot.song = sanitized
        self.bot.note_index = 0
        self.bot.frozen_note_index = 0
        self.bot.progress = 0
        self.bot._reset_ctrl_state()
        self.bot._apply_song_profile()
        self._song_display_cache = None
        self._song_display_last_pos = -1
        self.refresh_list()
        self._save_playlist_silent()
        self.song_input.clear()
        self.refresh()
        self.status_label.setText(tr('converter.added', name=name))

    def _apply_profile_to_ui(self):
        try:
            self.mode_combo.blockSignals(True); self.mode_combo.setCurrentIndex(self.bot.mode - 1); self.mode_combo.blockSignals(False)
            self.bpm_spin.blockSignals(True); self.bpm_spin.setValue(self.bot.bpm); self.bpm_spin.blockSignals(False)
            self._refresh_bpm_label(self.bot.bpm)
            self.speed_slider.blockSignals(True); self.speed_slider.setValue(int(self.bot.speed * 100)); self.speed_slider.blockSignals(False)
            self.speed_lbl.setText(f"{self.bot.speed:.2f}×")
            self._update_pedal_bpm_visibility()
            self._update_mode_ui()
        except Exception:
            pass

    def next_mode(self):
        self.bot.mode = 2 if self.bot.mode == 1 else 1
        self.mode_combo.setCurrentIndex(self.bot.mode - 1)
        self.bot.save_app_settings()
        self._update_mode_ui()
        self.refresh()

    def mode_changed(self, i):
        self.bot.mode = i + 1
        self.bot.save_app_settings()
        self._update_mode_ui()

    def _on_game_mistakes_toggled(self, checked):
        self.bot.game_mistakes_enabled = bool(checked)
        self.bot.save_app_settings()
        self._update_game_mistakes_ui()

    def _on_game_mistake_percent_changed(self, value):
        self.bot.game_mistake_percent = max(0, min(100, int(value)))
        self.mistake_percent_lbl.setText(f"{self.bot.game_mistake_percent}%")
        self._debounce_save_settings()

    def _update_game_mistakes_ui(self):
        enabled = bool(self.bot.game_mistakes_enabled)
        self.mistake_slider.setEnabled(enabled)
        self.mistake_percent_lbl.setEnabled(enabled)

    def min_delay_changed(self, v):
        self.bot.min_note_delay = v; self.min_lbl.setText(str(v))
        if v > self.bot.max_note_delay:
            self.bot.max_note_delay = v
            self.max_slider.setValue(v); self.max_lbl.setText(str(v))

    def max_delay_changed(self, v):
        self.bot.max_note_delay = v; self.max_lbl.setText(str(v))
        if v < self.bot.min_note_delay:
            self.bot.min_note_delay = v
            self.min_slider.setValue(v); self.min_lbl.setText(str(v))

    def _on_speed_changed(self, v):
        self.bot.speed = v / 100.0
        self.speed_lbl.setText(f"{self.bot.speed:.2f}×")
        self._debounce_save_settings()

    def _on_play_with_pedal_toggled(self, checked):
        self.bot.auto_play_no_pedal = not bool(checked)
        self._update_pedal_bpm_visibility()
        self.bot.save_app_settings()
        self.refresh()

    def _update_pedal_bpm_visibility(self):
        widget = getattr(self, "bpm_controls_widget", None)
        if widget is not None:
            play_with_pedal = not bool(
                getattr(self.bot, "auto_play_no_pedal", True)
            )
            widget.setVisible(
                should_show_bpm_controls(play_with_pedal)
            )

    def _refresh_bpm_label(self, v):
        if v > 0:
            self.bpm_lbl.setText(
                f"≈ {60.0 / v:.3f}{tr('settings.bpm_interval')}"
            )
        else: self.bpm_lbl.setText("")

    def _on_bpm_changed(self, v):
        self.bot.bpm = int(v); self._refresh_bpm_label(int(v)); self._debounce_save_settings()

    def _on_audio_toggle(self, checked):
        e = bool(checked)
        if e and (not HAS_AUDIO or not self.bot.audio_player):
            QtWidgets.QMessageBox.warning(self, tr('audio.warn_title'), tr('audio.warn_text'))
            self.audio_enable_check.setChecked(False)
            return
        self.bot.audio_enabled = e; self.bot.save_app_settings()

    def _on_auto_play_toggled(self, checked):
        self.bot.auto_play_no_pedal = bool(checked)
        self.bot.save_app_settings()
        self.refresh()

    def _on_auto_update_toggled(self, checked):
        self.bot.check_updates_on_start = bool(checked); self.bot.save_app_settings()

    def _auto_check_updates_if_enabled(self):
        if self.bot.check_updates_on_start and not self.bot.playing and not self.bot.is_playback:
            self.gui_update_client(automatic=True)

    def open_recordings_manager(self):
        RecordingsManagerDialog(self.bot, self).exec()

    def open_pedal_settings(self):
        PedalSettingsDialog(self.bot, self).exec()

    def import_songs_bulk(self):
        if getattr(self, "_bulk_import_thread", None) is not None:
            if self._bulk_import_thread.isRunning():
                return

        filters = (
            tr("playlist.bulk_file_filter")
        )
        paths, _selected = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            tr("playlist.bulk_dialog_title"),
            "",
            filters,
        )
        if not paths:
            return

        dialog = QtWidgets.QProgressDialog(
            tr("playlist.bulk_progress_prepare"),
            "",
            0,
            0,
            self,
        )
        dialog.setWindowTitle(tr("playlist.bulk_dialog_title"))
        dialog.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        dialog.setCancelButton(None)
        dialog.setMinimumDuration(0)
        dialog.show()
        self._bulk_import_dialog = dialog

        thread = QtCore.QThread(self)
        worker = _BulkPlaylistImportWorker(paths)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._update_bulk_import_progress)
        worker.completed.connect(self._finish_bulk_import)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._bulk_import_thread_finished)
        self._bulk_import_worker = worker
        self._bulk_import_thread = thread
        thread.start()

    def _update_bulk_import_progress(self, current, total, name):
        dialog = getattr(self, "_bulk_import_dialog", None)
        if dialog is None:
            return
        dialog.setRange(0, max(1, int(total)))
        dialog.setValue(int(current))
        dialog.setLabelText(tr("playlist.bulk_progress", current=current, total=total, name=name))

    def _bulk_import_thread_finished(self):
        self._bulk_import_thread = None
        self._bulk_import_worker = None

    def _finish_bulk_import(self, songs, errors):
        dialog = getattr(self, "_bulk_import_dialog", None)
        if dialog is not None:
            dialog.close()
            self._bulk_import_dialog = None

        self.bot.playlist = [
            (name, content) for name, content in self.bot.playlist if content.strip()
        ]
        existing_contents = {
            content.strip()
            for _name, content in self.bot.playlist
            if content.strip()
        }
        existing_names = {
            str(name).casefold() for name, _content in self.bot.playlist
        }
        next_name_suffixes = {}
        additions = []
        skipped = 0

        for raw_name, raw_content in songs:
            sanitized = self.bot.sanitize_song(raw_content)
            content = sanitized.strip()
            if not content or content in existing_contents:
                skipped += 1
                continue

            base_name = str(raw_name).strip() or f"Song {len(self.bot.playlist) + len(additions) + 1}"
            name = allocate_unique_song_name(
                base_name, existing_names, next_name_suffixes
            )
            additions.append((name, sanitized))
            existing_contents.add(content)

        was_empty = not self.bot.playlist
        self.bot.playlist.extend(additions)
        if was_empty and self.bot.playlist:
            self.bot.song_index = 0
            self.bot.song_name, self.bot.song = self.bot.playlist[0]
            self.bot.note_index = 0
            self.bot.frozen_note_index = 0
            self.bot.progress = 0
            self.bot._reset_ctrl_state()
            self.bot._apply_song_profile()

        if additions:
            self.refresh_list()
            self._save_playlist_silent()

        summary = (
            f"Добавлено песен: {len(additions)}\n"
            f"Пропущено повторов или пустых записей: {skipped}\n"
            f"Ошибок файлов: {len(errors)}"
        )
        if errors:
            details = "\n".join(errors[:8])
            if len(errors) > 8:
                details += f"\nИ ещё ошибок: {len(errors) - 8}"
            summary += f"\n\nПервые ошибки:\n{details}"

        QtWidgets.QMessageBox.information(
            self,
            "Импорт завершён",
            summary,
        )
        if additions:
            self.status_label.setText(
            tr("playlist.bulk_added", count=len(additions))
        )

    def add_song(self):
        text = self.song_input.toPlainText().strip()
        if not text: return
        default = tr('songs.default_name', n=len(self.bot.playlist) + 1)
        name, ok = QtWidgets.QInputDialog.getText(self, tr('songs.name_title'), tr('songs.name_label'), text=default)
        if not ok or not name.strip(): name = default
        sanitized = self.bot.sanitize_song(text)
        if not sanitized.strip():
            QtWidgets.QMessageBox.warning(self, tr('ui.error'), tr('recording.empty'))
            return
        existing_names = {
            str(existing_name).casefold()
            for existing_name, _content in self.bot.playlist
        }
        unique_name = allocate_unique_song_name(name.strip(), existing_names)
        was_empty = not self.bot.playlist
        self.bot.playlist.append((unique_name, sanitized))
        if was_empty:
            self.bot.song_index = 0
            self.bot.song_name = unique_name
            self.bot.song = sanitized
            self.bot.note_index = 0
            self.bot.frozen_note_index = 0
            self.bot.playback_start_index = 0
            self.bot.progress = 0
            self.bot._reset_ctrl_state()
            self.bot._apply_song_profile()
        self.local_search_input.clear()
        self._local_playlist_search_timer.stop()
        self.refresh_list()
        self.song_list.setCurrentRow(len(self.bot.playlist) - 1)
        self._save_playlist_silent()
        self.song_input.clear()
        save_draft("")

    def remove_song(self):
        row = self.song_list.currentRow()
        if 0 <= row < len(self.bot.playlist):
            reply = QtWidgets.QMessageBox.question(
                self, tr('songs.delete_title'),
                tr('songs.delete_text', name=self.bot.playlist[row][0]),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                return

            previous_index = self.bot.song_index
            removing_current = row == previous_index
            self.bot.playlist.pop(row)

            if row < previous_index:
                self.bot.song_index = previous_index - 1
            elif removing_current:
                self.bot.song_index = min(row, max(0, len(self.bot.playlist) - 1))

            if not self.bot.playlist:
                self.bot.playing = False
                if self.bot.is_playback:
                    self.bot.stop_playback()
                self.bot.release_all()
                self.bot.song_index = 0
                self.bot.song_name = ""
                self.bot.song = ""
                self.bot.note_index = 0
                self.bot.playback_start_index = 0
                self.song_display.clear()
            elif removing_current:
                self.bot.playing = False
                if self.bot.is_playback:
                    self.bot.stop_playback()
                self.bot.release_all()
                self.bot.song_name, self.bot.song = self.bot.playlist[self.bot.song_index]
                self.bot.note_index = 0
                self.bot.frozen_note_index = 0
                self.bot.playback_start_index = 0
                self.bot.progress = 0
                self.bot._reset_ctrl_state()
                self.bot._apply_song_profile()

            self.refresh_list()
            self._save_playlist_silent()

    def rename_song(self):
        row = self.song_list.currentRow()
        if 0 <= row < len(self.bot.playlist):
            name, content = self.bot.playlist[row]
            name = str(name or "Song")
            new_name, ok = QtWidgets.QInputDialog.getText(
                self, tr('recordings.rename'), tr('songs.new_name'), text=name
            )
            if ok and new_name.strip():
                existing_names = {
                    str(existing_name or "").casefold()
                    for index, (existing_name, _song) in enumerate(self.bot.playlist)
                    if index != row
                }
                unique_name = allocate_unique_song_name(
                    new_name.strip(), existing_names
                )
                self.bot.playlist[row] = (unique_name, content)
                if row == self.bot.song_index:
                    self.bot.song_name = unique_name
                item = self.song_list.item(row)
                if item:
                    item.setText(unique_name)
                    item.setData(QtCore.Qt.ItemDataRole.UserRole, content)
                if row < len(self._local_playlist_search_names):
                    self._local_playlist_search_names[row] = unique_name.casefold()
                self._apply_local_playlist_filter()
                self._save_playlist_silent()

    def _save_playlist_silent(self):
        try:
            backup_playlist()
            data = [{"name": n, "content": c} for n, c in self.bot.playlist]
            temporary = PLAYLIST_FILE + ".tmp"
            with open(temporary, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(temporary, PLAYLIST_FILE)
            return True
        except Exception as e:
            logger.error(f"save playlist: {e}")
            return False

    def save_playlist(self):
        try:
            self._save_playlist_silent()
            QtWidgets.QMessageBox.information(self, tr('ui.done'), PLAYLIST_FILE)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, tr('ui.error'), str(e))

    def _load_bundled_catalog(self):
        """Load release-bundled songs without mixing them into the local playlist."""
        self.bundled_shared_catalog = []
        if os.path.isfile(BUNDLED_PLAYLIST_FILE):
            try:
                bundled_songs, _catalogue_digest = load_bundled_playlist(
                    BUNDLED_PLAYLIST_FILE
                )
                self.bundled_shared_catalog = [
                    (str(name).strip() or "Song", self.bot.sanitize_song(content))
                    for name, content in bundled_songs
                    if isinstance(content, str) and content.strip()
                ]
                logger.info(
                    "Loaded %s release-bundled songs.",
                    len(self.bundled_shared_catalog),
                )
            except Exception as exc:
                logger.error("Could not load the bundled catalogue: %s", exc)
        self._combine_shared_catalogs()
        return len(self.bundled_shared_catalog)

    def _combine_shared_catalogs(self):
        combined = []
        seen = set()
        for name, content in (
            self.bundled_shared_catalog + self.online_shared_catalog
        ):
            clean_content = self.bot.sanitize_song(content).strip()
            fingerprint = clean_content.casefold()
            if not clean_content or fingerprint in seen:
                continue
            seen.add(fingerprint)
            combined.append((str(name).strip() or "Song", clean_content))
        self.shared_catalog = combined
        self.refresh_shared_catalog()

    def _on_playlist_tab_changed(self, index):
        if index == 1 and not self._online_catalog_loaded:
            self.refresh_online_shared_catalog()

    def refresh_online_shared_catalog(self):
        if self._shared_catalog_thread is not None:
            if self._shared_catalog_thread.isRunning():
                return

        self.refresh_shared_btn.setEnabled(False)
        self.shared_catalog_info.setText(tr('playlist.online_loading'))
        thread = QtCore.QThread(self)
        worker = _SharedCatalogWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_online_catalog_loaded)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(
            lambda: setattr(self, "_shared_catalog_thread", None)
        )
        self._shared_catalog_thread = thread
        self._shared_catalog_worker = worker
        thread.start()

    def _on_online_catalog_loaded(self, songs, error):
        if not error:
            self.online_shared_catalog = [
                (str(name).strip() or "Song", self.bot.sanitize_song(content))
                for name, content in songs
                if isinstance(content, str) and content.strip()
            ]
        self._online_catalog_loaded = not bool(error)
        self._combine_shared_catalogs()
        self.refresh_shared_btn.setEnabled(True)
        if error:
            logger.warning("Could not refresh the community catalogue: %s", error)
            self.shared_catalog_info.setText(
                tr('playlist.online_failed', error=str(error)[:180])
            )
        # refresh_shared_catalog() already displays the loaded count or an
        # explicit empty-catalogue message after _combine_shared_catalogs().

    def refresh_shared_catalog(self):
        if not hasattr(self, "shared_song_list"):
            return

        search_text = self.shared_search_input.text().strip().casefold()
        self.shared_song_list.blockSignals(True)
        self.shared_song_list.clear()
        visible = 0

        for name, content in self.shared_catalog:
            if search_text and (
                search_text not in name.casefold()
                and search_text not in content.casefold()
            ):
                continue
            item = QtWidgets.QListWidgetItem(name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, content)
            self.shared_song_list.addItem(item)
            visible += 1

        self.shared_song_list.blockSignals(False)
        if self._online_catalog_loaded and not self.shared_catalog:
            self.shared_catalog_info.setText(tr('playlist.online_empty'))
        else:
            self.shared_catalog_info.setText(
                tr('playlist.shared_count', total=len(self.shared_catalog), shown=visible)
            )

    def open_shared_catalog(self):
        if not HAS_WEBENGINE:
            QtWidgets.QMessageBox.information(
                self,
                tr("playlist.shared_tab"),
                tr("vp_browser.lite_notice"),
            )
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(VP_SHEETS_URL))
            return
        dialog = VPSheetsBrowserDialog(
            search_query=self.shared_search_input.text(),
            search_field=self.shared_search_type.currentData() or "title",
            parent=self,
        )
        dialog.song_added.connect(self._add_song_to_local)
        dialog.exec()
    
    def _add_song_to_local(self, raw_name, raw_content):
        try:
            original_name = str(raw_name or "")
            clean_name = normalize_vp_sheet_title(original_name)
            raw_content = normalize_vp_sheet_notes(
                str(raw_content or ""), title=original_name
            )
            raw_name = clean_name or raw_name
        except Exception as exc:
            logger.warning("VP Sheets import normalization skipped: %s", exc)
        sanitized = self.bot.sanitize_song(raw_content)
        content = sanitized.strip()
        if not content:
            QtWidgets.QMessageBox.warning(
                self, tr('ui.error'), tr('recording.empty')
            )
            return False

        if any(existing.strip() == content for _name, existing in self.bot.playlist):
            QtWidgets.QMessageBox.information(
                self,
                tr('ui.info'),
                tr('playlist.already_local'),
            )
            return False

        base_name = str(raw_name).strip() or f"Song {len(self.bot.playlist) + 1}"
        existing_names = {
            str(name or "").casefold() for name, _song in self.bot.playlist
        }
        name = allocate_unique_song_name(base_name, existing_names)

        was_empty = not self.bot.playlist
        self.bot.playlist.append((name, sanitized))
        if was_empty:
            self.bot.song_index = 0
            self.bot.song_name = name
            self.bot.song = sanitized
            self.bot.note_index = 0
            self.bot.frozen_note_index = 0
            self.bot.progress = 0
            self.bot._reset_ctrl_state()
            self.bot._apply_song_profile()

        if not self._save_playlist_silent():
            self.bot.playlist.pop()
            if was_empty:
                self.bot.song_index = 0
                self.bot.song_name = ""
                self.bot.song = ""
            QtWidgets.QMessageBox.warning(
                self, tr('ui.error'), tr('playlist.save_failed')
            )
            return False

        self.local_search_input.clear()
        self._local_playlist_search_timer.stop()
        self.refresh_list()
        self.playlist_tabs.setCurrentIndex(0)
        # Importing a sheet should select it immediately so Play always targets
        # the song the user has just added, not the previously selected track.
        self.song_list.setCurrentRow(len(self.bot.playlist) - 1)
        self.refresh()
        self.status_label.setText(tr('playlist.added_to_local', name=name))
        return True

    def publish_selected_song(self):
        row = self.song_list.currentRow()
        if row < 0 or row >= len(self.bot.playlist):
            QtWidgets.QMessageBox.information(
                self, tr('ui.info'), tr('songs.select_first')
            )
            return

        name, content = self.bot.playlist[row]
        try:
            url = build_catalog_submission_url(name, content)
        except ValueError:
            QtWidgets.QMessageBox.warning(
                self, tr('ui.error'), tr('playlist.publish_too_large')
            )
            return

        answer = QtWidgets.QMessageBox.question(
            self,
            tr('playlist.publish_tooltip'),
            tr('playlist.publish_confirm', name=name),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        if opened:
            self.status_label.setText(tr('playlist.publish_started'))
            QtWidgets.QMessageBox.information(
                self, tr('ui.done'), tr('playlist.publish_started')
            )
        else:
            QtWidgets.QApplication.clipboard().setText(url)
            QtWidgets.QMessageBox.information(
                self,
                tr('ui.info'),
                tr('playlist.publish_started') + "\nURL copied to clipboard.",
            )

    def add_shared_selected_to_local(self):
        item = self.shared_song_list.currentItem()
        if item is None:
            QtWidgets.QMessageBox.information(
                self, tr('ui.info'), tr('playlist.select_shared_song')
            )
            return

        self._add_song_to_local(
            item.text(),
            item.data(QtCore.Qt.ItemDataRole.UserRole) or "",
        )

    def import_shared_song_from_clipboard(self):
        content = QtWidgets.QApplication.clipboard().text().strip()
        if not content:
            QtWidgets.QMessageBox.information(
                self, tr('ui.info'), tr('playlist.clipboard_empty')
            )
            return

        name = normalize_vp_sheet_title(
            self.shared_song_name_input.text().strip()
        )
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self,
                tr('songs.name_title'),
                tr('songs.name_label'),
                text=f"VP Sheets {len(self.bot.playlist) + 1}",
            )
            if not ok:
                return

        try:
            name = normalize_vp_sheet_title(name) or name
            content = normalize_vp_sheet_notes(content, title=name)
        except Exception as exc:
            logger.warning("VP Sheets clipboard normalization skipped: %s", exc)

        if self._add_song_to_local(name, content):
            self.shared_song_name_input.clear()

    def load_playlist(self):
        try:
            if os.path.exists(PLAYLIST_FILE):
                with open(PLAYLIST_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.bot.playlist = [
                    (str(d.get('name') or 'Song').strip() or 'Song',
                        self.bot.sanitize_song(d.get('content') or d.get('song', '')))
                    for d in data
                    if isinstance(d, dict)
                ]
            self._load_bundled_catalog()
            self.bot.song_index = 0
            if self.bot.playlist:
                self.bot.song_name, self.bot.song = self.bot.playlist[0]
            else:
                self.bot.song_name = ""; self.bot.song = ""
            if (
                any(content.strip() for _name, content in self.bot.playlist)
                and not os.path.exists(PLAYLIST_FILE)
            ):
                self._save_playlist_silent()
            self.refresh_list()
        except Exception as e:
            logger.error(f"Load playlist error: {e}")

    def load_playlist_dialog(self):
        self.load_playlist(); self.refresh_list()

    def _queue_local_playlist_filter(self, *_args):
        self._local_playlist_search_timer.start()

    def _apply_local_playlist_filter(self):
        if not hasattr(self, "song_list") or not hasattr(self, "local_search_input"):
            return

        visible_rows = filter_playlist_indices(
            self._local_playlist_search_names,
            self.local_search_input.text(),
        )
        was_updates_enabled = self.song_list.updatesEnabled()
        was_signals_blocked = self.song_list.blockSignals(True)
        current_item = self.song_list.currentItem()
        self.song_list.setUpdatesEnabled(False)
        try:
            for row in range(self.song_list.count()):
                item = self.song_list.item(row)
                if item is not None:
                    should_hide = row not in visible_rows
                    if item.isHidden() != should_hide:
                        item.setHidden(should_hide)

            query_active = bool(self.local_search_input.text().strip())
            self.song_list.setDragDropMode(
                QtWidgets.QAbstractItemView.DragDropMode.NoDragDrop
                if query_active
                else QtWidgets.QAbstractItemView.DragDropMode.InternalMove
            )

            if query_active:
                if current_item is not None and current_item.isHidden():
                    self.song_list.setCurrentRow(-1)
            elif 0 <= self.bot.song_index < self.song_list.count():
                self.song_list.setCurrentRow(self.bot.song_index)

            self.local_playlist_count.setText(
                tr(
                    "playlist.local_count",
                    shown=len(visible_rows),
                    total=len(self._local_playlist_search_names),
                )
            )
        finally:
            self.song_list.blockSignals(was_signals_blocked)
            self.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                self.song_list.update()

    def refresh_list(self):
        was_updates_enabled = self.song_list.updatesEnabled()
        was_signals_blocked = self.song_list.blockSignals(True)
        self.song_list.setUpdatesEnabled(False)
        try:
            self.song_list.clear()
            names = [str(name) for name, _content in self.bot.playlist]
            self._local_playlist_search_names = [
                name.casefold() for name in names
            ]
            self.song_list.addItems(names)
            for row, (_name, content) in enumerate(self.bot.playlist):
                self.song_list.item(row).setData(
                    QtCore.Qt.ItemDataRole.UserRole, content
                )
            if 0 <= self.bot.song_index < len(self.bot.playlist):
                self.song_list.setCurrentRow(self.bot.song_index)
        finally:
            self.song_list.blockSignals(was_signals_blocked)
            self.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                self.song_list.update()
        self._apply_local_playlist_filter()

    def _on_song_selected(self, row):
        if row < 0 or row >= len(self.bot.playlist):
            return
        if row == self.bot.song_index:
            return
        self.bot._log_play_end()
        if self.bot.is_playback:
            self.bot.stop_playback()
        self.bot.playing = False
        self.bot.song_index = row
        self.bot.song_name, self.bot.song = self.bot.playlist[row]
        self.bot.note_index = 0
        self.bot.frozen_note_index = 0
        self.bot.progress = 0
        self.bot.playback_start_index = 0
        self.bot._reset_ctrl_state()
        self.bot._apply_song_profile()
        if self.bot.current_transpose != self.bot.initial_transpose:
            self.bot._handle_transpose(self.bot.initial_transpose)
        self._apply_profile_to_ui()

    def handle_rows_moved(self, *args):
        QtCore.QTimer.singleShot(0, self._rebuild_playlist_from_list)

    def _rebuild_playlist_from_list(self):
        was_updates_enabled = self.song_list.updatesEnabled()
        was_signals_blocked = self.song_list.blockSignals(True)
        self.song_list.setUpdatesEnabled(False)
        old_index = self.bot.song_index
        current_song = (self.bot.song_name, self.bot.song)
        try:
            new_playlist = []
            for row in range(self.song_list.count()):
                item = self.song_list.item(row)
                content = item.data(QtCore.Qt.ItemDataRole.UserRole) or ""
                new_playlist.append((item.text(), content))

            matching_rows = [
                row for row, song in enumerate(new_playlist)
                if song == current_song
            ]
            if matching_rows:
                selected_index = min(
                    matching_rows,
                    key=lambda row: abs(row - old_index),
                )
            else:
                selected_index = min(old_index, max(0, len(new_playlist) - 1))

            self.bot.playlist = new_playlist
            self.bot.song_index = selected_index
            if new_playlist:
                self.bot.song_name, self.bot.song = new_playlist[selected_index]
            else:
                self.bot.song_index = 0
                self.bot.song_name = ""
                self.bot.song = ""

            self._local_playlist_search_names = [
                name.casefold() for name, _content in new_playlist
            ]
            if new_playlist:
                self.song_list.setCurrentRow(selected_index)
        finally:
            self.song_list.blockSignals(was_signals_blocked)
            self.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                self.song_list.update()

        self._save_playlist_silent()
        self._apply_local_playlist_filter()

    def refresh(self):
        song_is_timed = bool(self.bot.song) and self.bot.song.startswith(TIMED_MARKER)
        if self.bot.is_recording: st = tr('status.recording')
        elif self.bot.is_playback and self.bot._preview_active: st = tr('status.preview')
        elif self.bot.is_playback: st = tr('status.playback')
        elif self.bot.playing: st = tr('status.playing')
        else: st = tr('status.idle')
        if self.bot.playback_paused: st += " ⏸"
        if self.bot.freeze_note: st += " ❄️ FROZEN"
        if st != self._last_status:
            self._last_status = st
            self._flash_status()
        self.status_label.setText(st)
        self.mode_lbl.setText(f"· {self.mode_combo.currentText()}")
        self.tr_lbl.setText(f"· tr {self.bot.current_transpose:+d}")
        self.spd_lbl.setText(f"· {self.bot.speed:.2f}×")
        self.auto_lbl.setText(
            "· " + tr(
                "status.auto_mode" if self.bot.auto_play_no_pedal else "status.pedal_mode"
            )
        )
        self.hint.setText(self._build_help_text())
        try:
            if song_is_timed:
                content = self.bot.song[len(TIMED_MARKER):]
                total = len(MIXED_TOKEN_RE.findall(content))
                self.pos_lbl.setText(tr("player.timed_position", total=total))
            else:
                self.pos_lbl.setText(f"{self.bot.note_index}/{len(self.bot.song)}")
        except Exception:
            self.pos_lbl.setText("0/0")
        if self.bot.freeze_note and (
            self.bot.playing or (song_is_timed and self.bot.is_playback)
        ):
            self.play_btn.setText(tr("player.frozen"))
            self.play_btn.setToolTip(tr("player.freeze_tooltip"))
        elif song_is_timed and self.bot.is_playback:
            if self.bot.playback_paused:
                self.play_btn.setText("▶ " + tr('player.btn_resume_playback'))
                self.play_btn.setToolTip(tr('player.pause_tooltip'))
            else:
                self.play_btn.setText("⏸ " + tr('player.btn_pause_playback'))
                self.play_btn.setToolTip(tr('player.pause_tooltip'))
        elif self.bot.playing:
            self.play_btn.setText("⏸ " + tr('player.btn_pause'))
            self.play_btn.setToolTip(tr('player.pause_tooltip'))
        else:
            self.play_btn.setText("▶ " + tr('player.btn_play'))
            self.play_btn.setToolTip(tr('player.start_tooltip'))
        if self.bot.is_recording:
            self.rec_btn.setText("■ " + tr('player.btn_stop_rec'))
        else:
            self.rec_btn.setText("● " + tr('player.btn_record'))
        if self.bot.playback_paused:
            self.pause_btn.setText("▶ " + tr('player.btn_resume_playback'))
        else:
            self.pause_btn.setText("⏸ " + tr('player.btn_pause_playback'))
        self.freeze_btn.blockSignals(True)
        self.freeze_btn.setChecked(bool(self.bot.freeze_note))
        self.freeze_btn.setText(
            "❄ " + (
                tr("player.frozen").replace("❄️ ", "")
                if self.bot.freeze_note else tr("player.freeze_label")
            )
        )
        self.playback_btn.setText("🎵 " + tr("player.btn_playback"))
        self.stop_btn.setText("■ " + tr("player.btn_stop_playback"))
        self.freeze_btn.setToolTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setStatusTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setAccessibleName(tr("player.freeze_tooltip"))
        self.freeze_btn.blockSignals(False)
        if self.bot.is_recording and not self._last_recording:
            self._start_record_pulse()
        elif not self.bot.is_recording and self._last_recording:
            self._stop_record_pulse()
        self._last_recording = self.bot.is_recording
        if BUILD_FLAVOR == "lite":
            self.rec_btn.hide()
            self.playback_btn.hide()
            self.stop_btn.hide()
            self.pause_btn.hide()
        elif self.bot.is_playback:
            self.playback_btn.hide(); self.stop_btn.show(); self.pause_btn.show()
        else:
            self.playback_btn.show(); self.stop_btn.hide(); self.pause_btn.hide()
        self._update_song_display()
        if self.overlay_window and self.overlay_window.isVisible():
            self.overlay_window.update_metadata(self.bot.song_name, self.bot.progress,
                                                    self.bot.playing, self.bot.is_playback)
        if self.song_list.currentRow() != self.bot.song_index:
            self.song_list.blockSignals(True)
            self.song_list.setCurrentRow(self.bot.song_index)
            self.song_list.blockSignals(False)

    def _flash_status(self):
        try:
            if self._status_flash_effect is not None:
                try: self.status_label.setGraphicsEffect(None)
                except Exception: pass
                self._status_flash_effect = None
            eff = QtWidgets.QGraphicsOpacityEffect(self.status_label)
            self._status_flash_effect = eff
            self.status_label.setGraphicsEffect(eff)
            anim = QtCore.QPropertyAnimation(eff, b"opacity")
            anim.setDuration(420)
            anim.setKeyValueAt(0.0, 0.35); anim.setKeyValueAt(1.0, 1.0)
            anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
            def _cleanup():
                try: self.status_label.setGraphicsEffect(None)
                except Exception: pass
                self._status_flash_effect = None
            self._keep_anim(anim, on_finished=_cleanup)
        except Exception:
            pass

    def _start_record_pulse(self):
        if self._rec_pulse_anim is not None: return
        try:
            self._rec_pulse_effect = QtWidgets.QGraphicsOpacityEffect(self.rec_btn)
            self.rec_btn.setGraphicsEffect(self._rec_pulse_effect)
            anim = QtCore.QPropertyAnimation(self._rec_pulse_effect, b"opacity")
            anim.setDuration(900)
            anim.setKeyValueAt(0.0, 1.0); anim.setKeyValueAt(0.5, 0.4); anim.setKeyValueAt(1.0, 1.0)
            anim.setLoopCount(-1); anim.setEasingCurve(QtCore.QEasingCurve.Type.InOutSine)
            self._rec_pulse_anim = anim
            anim.start()
        except Exception: pass

    def _stop_record_pulse(self):
        try:
            if self._rec_pulse_anim is not None:
                self._rec_pulse_anim.stop(); self._rec_pulse_anim = None
            self.rec_btn.setGraphicsEffect(None)
        except Exception: pass
        self._rec_pulse_effect = None

    def _show_input_warning(self, message):
        QtWidgets.QMessageBox.warning(self, tr("ui.error"), str(message))

    def on_state_changed(self):
        self.refresh()

    def _update_song_display(self):
        if not self.bot.song:
            self.song_display.setPlainText("")
            self._song_display_cache = None
            self._song_display_last_pos = -1
            return
        if self.bot.song.startswith(TIMED_MARKER):
            content = self.bot.song[len(TIMED_MARKER):]
            total = len(MIXED_TOKEN_RE.findall(content))
            preview = content[:400]
            self.song_display.setPlainText(f"[Timed notes · {total} events]\n{preview}")
            return

        pos = self.bot.note_index
        # Кэш по содержимому песни
        cached = getattr(self, '_song_display_cache', None)
        if cached is None or cached['song'] != self.bot.song:
            song = self.bot.song
            visible = []
            vis_to_orig = []
            i = 0
            while i < len(song):
                c = song[i]
                if c == TRANSPOSE_START:
                    end = song.find(TRANSPOSE_END, i)
                    if end != -1:
                        try:
                            val = int(song[i + 1:end])
                            marker_text = f'⟨{val:+d}⟩'
                        except Exception:
                            marker_text = '⟨?⟩'
                        for ch in marker_text:
                            visible.append(ch); vis_to_orig.append(i)
                        i = end + 1
                        continue
                visible.append(c); vis_to_orig.append(i); i += 1
            cached = {
                'song': self.bot.song,
                'vis_str': ''.join(visible),
                'vis_to_orig': vis_to_orig,
            }
            self._song_display_cache = cached
            # A new song can start at the same note index as the previous one.
            # Force one repaint even when the cursor position itself is unchanged.
            self._song_display_last_pos = -1

        # Пропускаем перерисовку, если позиция не изменилась
        last_pos = getattr(self, '_song_display_last_pos', -1)
        if last_pos == pos:
            return
        self._song_display_last_pos = pos

        vis_str = cached['vis_str']
        vis_to_orig = cached['vis_to_orig']
        cpl, lines = 45, 3
        total = cpl * lines
        vis_pos = len(vis_str)
        for vi, oi in enumerate(vis_to_orig):
            if oi >= pos:
                vis_pos = vi
                break
        start = max(0, vis_pos - total // 3)
        disp = vis_str[start:start + total]
        ci = vis_pos - start
        t = get_theme()
        if 0 <= ci < len(disp):
            before = html.escape(disp[:ci]); cur = html.escape(disp[ci:ci+1]); after = html.escape(disp[ci+1:])
            self.song_display.setHtml(
                f'<span style="color:{t["text_muted"]};">{before}</span>'
                f'<span style="background-color:{t["selection"]}; color:{t["accent_press"]}; '
                f'font-weight:bold; padding:0 4px; border-radius:3px;">{cur}</span>'
                f'<span style="color:{t["text_muted"]};">{after}</span>')
        else:
            self.song_display.setPlainText(disp)

    def show_about(self):
        flavor_label = tr("update.full") if BUILD_FLAVOR == "full" else tr("update.lite")
        QtWidgets.QMessageBox.about(
            self,
            tr('app.about_title'),
            tr('app.about_text', version=CURRENT_VERSION, flavor=flavor_label),
        )

    def _refresh_midi_ports(self):
        ports = self.bot.list_midi_ports()
        self.midi_port_combo.clear()
        if not ports:
            self.midi_port_combo.addItem(tr('midi.no_ports')); return
        for p in ports: self.midi_port_combo.addItem(p)
        saved = self.bot.midi_port_name
        if saved and saved in ports:
            self.midi_port_combo.setCurrentText(saved)

    def _on_midi_toggle(self, checked):
        enabled = bool(checked)
        if enabled:
            if not HAS_MIDI_OUT:
                QtWidgets.QMessageBox.warning(self, tr('midi.error'), tr('midi.no_lib'))
                self.midi_enable_check.setChecked(False); return
            port_name = self.midi_port_combo.currentText().strip()
            if not port_name or port_name.startswith("("):
                QtWidgets.QMessageBox.warning(self, tr('midi.error'), tr('midi.select_port'))
                self.midi_enable_check.setChecked(False); return
            ok, err = self.bot.open_midi_port(port_name)
            if not ok:
                QtWidgets.QMessageBox.critical(self, tr('midi.error'), str(err))
                self.midi_enable_check.setChecked(False); return
            self.bot.midi_out_enabled = True
            self.midi_status_label.setText(tr('midi.connected', name=port_name))
        else:
            self.bot.midi_out_enabled = False
            self.bot.close_midi_port()
            self.midi_status_label.setText(tr('midi.no_ports'))
        self.bot.save_app_settings()

    def _midi_test(self):
        if not (self.bot.midi_out_enabled and self.bot.midi_port): return
        def go():
            try:
                for n in [60, 62, 64, 65, 67, 69, 71, 72]:
                    with self.bot._midi_lock:
                        self.bot.midi_port.send(mido.Message('note_on', note=n, velocity=90))
                    time.sleep(0.15)
                    with self.bot._midi_lock:
                        self.bot.midi_port.send(mido.Message('note_off', note=n, velocity=0))
                    time.sleep(0.05)
            except Exception as e:
                logger.error(f"MIDI test error: {e}")
        threading.Thread(target=go, daemon=True).start()

    def gui_update_client(self, automatic=False):
        if os.name != "nt":
            if not automatic:
                QtGui.QDesktopServices.openUrl(
                    QtCore.QUrl(f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest")
                )
            return
        if getattr(self, "_update_in_progress", False):
            return
        if not IS_PACKAGED_EXECUTABLE:
            if not automatic:
                self.show_message_box(
                    tr("update.error"),
                    "Автообновление доступно только в EXE-сборке. "
                    "Скачайте подходящую редакцию из GitHub Releases.",
                )
            return

        self._update_in_progress = True
        self._update_automatic = bool(automatic)

        thread = QtCore.QThread(self)
        worker = _ReleaseCatalogWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_update_catalog_loaded)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(
            lambda: setattr(self, "_release_lookup_thread", None)
        )
        self._release_lookup_thread = thread
        self._release_lookup_worker = worker
        thread.start()

    def _on_update_catalog_loaded(self, releases, error):
        if error:
            logger.warning("Could not check AstraKeys updates: %s", error)
            self._finish_update(
                tr("update.error") + ": " + str(error),
                show_message=not self._update_automatic,
            )
            return
        if not releases:
            self._finish_update(
                tr("update.no_compatible"),
                show_message=not self._update_automatic,
            )
            return

        current_flavor = BUILD_FLAVOR
        if self._update_automatic:
            release = select_release(releases, current_flavor)
            flavor = current_flavor
            if not release or release["version_tuple"] <= version_tuple(CURRENT_VERSION):
                self._finish_update()
                return
        else:
            dialog = UpdateSelectionDialog(releases, current_flavor, self)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                self._finish_update()
                return
            release, flavor = dialog.selected_update()
            if not release or not flavor:
                self._finish_update(
                    tr("update.no_compatible"),
                    show_message=True,
                )
                return

            selected_version = release["version_tuple"]
            current_version = version_tuple(CURRENT_VERSION)
            if selected_version < current_version:
                answer = QtWidgets.QMessageBox.question(
                    self,
                    tr("update.choose_title"),
                    tr(
                        "update.downgrade",
                        selected=f"v{release['version']}",
                        current=f"v{CURRENT_VERSION}",
                    ),
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No,
                )
                if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                    self._finish_update()
                    return
            elif (
                selected_version == current_version
                and flavor == current_flavor
            ):
                self._finish_update(
                    tr("update.latest"),
                    show_message=True,
                )
                return

        self._start_update_download(release, flavor)

    def _start_update_download(self, release, flavor):
        self._update_pause_event = threading.Event()
        self._update_pause_event.set()
        self._update_cancel_event = threading.Event()
        edition = tr("update.full") if flavor == "full" else tr("update.lite")
        self._update_dialog = UpdateProgressDialog(
            release.get("version", CURRENT_VERSION), edition, self
        )
        self.update_progress = self._update_dialog.progress_bar
        self._update_dialog.pause_requested.connect(self.toggle_update_pause)
        self._update_dialog.cancel_requested.connect(self.cancel_update_download)
        self._update_dialog.show()

        thread = QtCore.QThread(self)
        worker = _UpdateDownloadWorker(
            release,
            flavor,
            pause_event=self._update_pause_event,
            cancel_event=self._update_cancel_event,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._update_dialog.set_progress)
        worker.completed.connect(self._on_update_download_completed)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(
            lambda: setattr(self, "_update_download_thread", None)
        )
        self._update_download_thread = thread
        self._update_download_worker = worker
        thread.start()

    def toggle_update_pause(self):
        pause_event = self._update_pause_event
        if pause_event is None or self._update_cancel_event is None:
            return
        if pause_event.is_set():
            pause_event.clear()
            paused = True
        else:
            pause_event.set()
            paused = False
        if self._update_dialog is not None:
            self._update_dialog.set_paused(paused)

    def cancel_update_download(self):
        cancel_event = self._update_cancel_event
        if cancel_event is not None:
            cancel_event.set()
        if self._update_dialog is not None:
            self._update_dialog.set_cancelling()

    def _on_update_download_completed(
        self,
        success,
        temporary_path,
        target_name,
        error,
    ):
        self._update_in_progress = False
        self._close_update_progress_dialog()
        if not success:
            if str(error) == "__cancelled__":
                logger.info("AstraKeys update was cancelled by the user.")
                self._finish_update()
                return
            logger.error("AstraKeys update failed: %s", error)
            self.show_message_box(tr("update.error"), str(error))
            return
        try:
            perform_replacement_and_restart(
                temporary_path,
                target_name,
                IS_PACKAGED_EXECUTABLE,
            )
        except Exception as exc:
            logger.exception("Could not restart after AstraKeys update")
            try:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)
            except OSError:
                pass
            self.show_message_box(tr("update.error"), str(exc))

    def _close_update_progress_dialog(self):
        dialog = self._update_dialog
        self._update_dialog = None
        self.update_progress = None
        if dialog is not None:
            dialog.allow_close()

    def _finish_update(self, message="", show_message=False):
        self._update_in_progress = False
        self._close_update_progress_dialog()
        if message and show_message:
            self.show_message_box(tr("settings.update_btn"), message)

    def show_message_box(self, title, text):
        QtCore.QTimer.singleShot(0, lambda: QtWidgets.QMessageBox.information(self, title, text))

    def save_window_state(self):
        try:
            state = {"geometry": {"x": self.x(), "y": self.y(),
                                    "width": self.width(), "height": self.height()},
                        "maximized": self.isMaximized()}
            atomic_write_json(WINDOW_FILE, state)
        except Exception: pass

    def load_window_state(self):
        try:    
            if os.path.exists(WINDOW_FILE):
                with open(WINDOW_FILE, "r", encoding="utf-8") as f:
                    state = json.load(f)
                if not state.get("maximized", False):
                    g = state.get("geometry", {})
                    if all(k in g for k in ["x", "y", "width", "height"]):
                        rect = QtCore.QRect(g["x"], g["y"], g["width"], g["height"])
                        screens = QtWidgets.QApplication.screens()
                        if any(s.availableGeometry().intersects(rect) for s in screens):
                            self.setGeometry(g["x"], g["y"], g["width"], g["height"])
        except Exception:
            pass

    
    def closeEvent(self, event):
        try:
            self.bot._log_play_end()
            if self.bot.is_recording:
                try:
                    self.bot.stop_recording()
                except Exception:
                    pass
            self.bot.save_app_settings()
            self.bot.save_recordings_index()
            self._save_playlist_silent()
            self.save_window_state()
            self._autosave_draft()
            self.bot.stop_playback()
            self.bot.release_all()
            try: self.bot.close_midi_port()
            except Exception: pass
            try:
                if self.bot.audio_player: self.bot.audio_player.close()
            except Exception: pass
            try:
                self.overlay_window.save_settings()
                self.overlay_window.close()
            except Exception: pass
        except Exception as e:
            logger.error(f"closeEvent: {e}")
        event.accept()


# ═══════════════════════════════════════════════════════════════════
#                            MAIN
# ═══════════════════════════════════════════════════════════════════



def _platform_input_warning_message(bot):
    """Explain desktop input permissions and compositor limitations to the user."""
    if Controller is None or Key is None or Listener is None or bot.keyboard is None:
        detail = bot.keyboard_error or PYNPUT_IMPORT_ERROR
        if tr_obj.lang == "ru":
            message = (
                "Не удалось подключить управление клавиатурой. Проверьте разрешения "
                "системы и доступность графической сессии."
            )
        else:
            message = (
                "AstraKeys could not initialize keyboard control. Check system "
                "permissions and that a supported graphical session is available."
            )
        if detail:
            message += f"\n\n{detail}"
        return message

    trusted = getattr(Listener, "IS_TRUSTED", None)
    notice = keyboard_input_notice(
        system=platform.system(),
        env=os.environ,
        is_macos_trusted=trusted,
    )
    if notice == "macos_permissions":
        if tr_obj.lang == "ru":
            return (
                "macOS не разрешила AstraKeys отслеживать нажатия клавиш. "
                "Откройте System Settings → Privacy & Security → Accessibility, "
                "разрешите AstraKeys и перезапустите приложение."
            )
        return (
            "macOS has not granted AstraKeys permission to monitor keyboard input. "
            "Open System Settings → Privacy & Security → Accessibility, allow "
            "AstraKeys, then restart the app."
        )
    if notice == "wayland_limited":
        if tr_obj.lang == "ru":
            return (
                "В Wayland глобальный ввод через pynput ограничен: приложение может "
                "не видеть клавиши в окнах, работающих напрямую через Wayland. "
                "Для надёжного управления используйте сеанс X11."
            )
        return (
            "Global keyboard input through pynput is limited under Wayland. "
            "AstraKeys may not receive events from native Wayland windows. "
            "Use an X11 session for reliable input."
        )
    if notice == "x_server_missing":
        if tr_obj.lang == "ru":
            return (
                "Не найден X-сервер. Для глобального ввода клавиатуры запустите "
                "AstraKeys внутри графической сессии X11 или XWayland."
            )
        return (
            "No X server was found. Run AstraKeys inside an X11 or XWayland "
            "graphical session to enable global keyboard input."
        )
    return None


def _run_packaged_self_test(report_path=None):
    """Check that the frozen application contains the runtime modules it needs."""
    checks = {
        "frozen_runtime": IS_PACKAGED_EXECUTABLE,
        "bundle_directory": bool(
            (getattr(sys, "_MEIPASS", None) and os.path.isdir(getattr(sys, "_MEIPASS", "")))
            or (IS_PACKAGED_EXECUTABLE and os.path.isfile(APP_EXECUTABLE_PATH))
        ),
        "pyqt6": QtWidgets is not None,
        "build_flavor_valid": BUILD_FLAVOR in UPDATE_FLAVORS,
        "executable_name_matches_flavor": (
            os.path.basename(APP_EXECUTABLE_PATH).casefold()
            .removesuffix(".bin")
            .removesuffix(".appimage")
            == (
                f"AstraKeys-{BUILD_FLAVOR}.exe" if os.name == "nt"
                else f"AstraKeys-{BUILD_FLAVOR}"
            ).casefold()
        ),
        "webengine_matches_edition": (
            HAS_WEBENGINE if BUILD_FLAVOR == "full" else not HAS_WEBENGINE
        ),
        "audio_stack": HAS_AUDIO,
        "midi_export": HAS_MIDI,
        "midi_output": HAS_MIDI_OUT,
        "windows_api": (
            os.name != "nt" or (win32gui is not None and win32con is not None)
        ),
        "keyboard_input": Controller is not None and Key is not None and Listener is not None,
        "modular_core": (
            callable(parse_timed_note_text)
            and callable(recording_events_to_midi_notes)
            and callable(synthesize_audio_block)
        ),
        "midi_converter": callable(convert_notes),
    }
    report = {
        "application": "AstraKeys",
        "version": CURRENT_VERSION,
        "flavor": BUILD_FLAVOR,
        "ok": all(checks.values()),
        "checks": checks,
    }

    if report_path:
        try:
            absolute_path = os.path.abspath(report_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            temporary_path = absolute_path + ".tmp"
            with open(temporary_path, "w", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(temporary_path, absolute_path)
        except OSError as exc:
            logger.exception("Could not write packaged self-test report: %s", exc)
            return 1

    for check_name, passed in checks.items():
        if not passed:
            logger.error("Packaged self-test failed: %s", check_name)
    if report["ok"]:
        logger.info("Packaged self-test passed for AstraKeys v%s", CURRENT_VERSION)
        return 0
    return 1


if __name__ == "__main__":
    if "--version" in sys.argv[1:]:
        if sys.stdout is not None:
            sys.stdout.write(f"AstraKeys v{CURRENT_VERSION}\n")
        raise SystemExit(0)

    if "--self-test" in sys.argv[1:]:
        report_path = None
        if "--self-test-report" in sys.argv[1:]:
            report_index = sys.argv.index("--self-test-report")
            if report_index + 1 >= len(sys.argv):
                raise SystemExit("--self-test-report requires a file path")
            report_path = sys.argv[report_index + 1]
        raise SystemExit(_run_packaged_self_test(report_path))

    # Пустой плейлист по умолчанию — никаких демок, Play на пустой песне ничего не делает.
    default_playlist = []

    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, encoding='utf-8') as f:
                _t = json.load(f).get('theme', 'gold')
            if _t in THEMES:
                _current_theme_key = _t
    except Exception:
        pass

    bot = RobloxPianoBot(default_playlist)
    threading.Thread(target=bot.play_song, daemon=True).start()

    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    if os.name == "nt":
        app.setFont(QtGui.QFont("Segoe UI", 9))
    else:
        app.setFont(
            QtGui.QFontDatabase.systemFont(
                QtGui.QFontDatabase.SystemFont.GeneralFont
            )
        )
    apply_theme(app)

    gui = BotGUI(bot)
    gui.show()
    input_warning = _platform_input_warning_message(bot)
    if input_warning:
        QtCore.QTimer.singleShot(
            700,
            lambda: QtWidgets.QMessageBox.information(
                gui, tr("app.about_title"), input_warning
            ),
        )
    logger.info("Application started")
    sys.exit(app.exec())


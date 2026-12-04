"""Pure music notation helpers used by AstraKeys.

This module deliberately has no Qt, Windows API, audio-device or keyboard-hook
dependencies so the parser and note mapping can be tested independently.
"""

import re

ROBLOX_KEYS = ("1234567890qwertyuiopasdfghjklzxcvbnm"
                "QWERTYUIOPASDFGHJKLZXCVBNM!@#$%^&*()_-+{}:;\"'<>,.?/|\\~")
KEY_TO_MIDI = {
    '1': 36, '2': 38, '3': 40, '4': 41, '5': 43, '6': 45, '7': 47,
    '8': 48, '9': 50, '0': 52, 'q': 53, 'w': 55, 'e': 57, 'r': 59,
    't': 60, 'y': 62, 'u': 64, 'i': 65, 'o': 67, 'p': 69, 'a': 71,
    's': 72, 'd': 74, 'f': 76, 'g': 77, 'h': 79, 'j': 81, 'k': 83,
    'l': 84, 'z': 86, 'x': 88, 'c': 89, 'v': 91, 'b': 93, 'n': 95, 'm': 96,
}
SHARP_ALIASES = {'!': '1', '@': '2', '#': '3', '$': '4', '%': '5',
                    '^': '6', '&': '7', '*': '8', '(': '9', ')': '0'}
# Windows virtual-key codes identify physical keys independently of the
# active input language. This prevents a Russian/Ukrainian/etc. layout from
# turning a QWERTY piano key into a Cyrillic character in the global listener.
_WINDOWS_VK_BASE_CHARS = {
    0xBA: ";",       # VK_OEM_1
    0xBB: "=",       # VK_OEM_PLUS
    0xBC: ",",       # VK_OEM_COMMA
    0xBD: "-",       # VK_OEM_MINUS
    0xBE: ".",       # VK_OEM_PERIOD
    0xBF: "/",       # VK_OEM_2
    0xC0: chr(96),   # VK_OEM_3
    0xDB: "[",       # VK_OEM_4
    0xDC: chr(92),   # VK_OEM_5
    0xDD: "]",       # VK_OEM_6
    0xDE: "'",       # VK_OEM_7
    0xE2: chr(92),   # VK_OEM_102 (ISO extra key)
}
_WINDOWS_VK_SHIFTED_CHARS = {
    0xBA: ":", 0xBB: "+", 0xBC: "<", 0xBD: "_",
    0xBE: ">", 0xBF: "?", 0xC0: "~", 0xDB: "{",
    0xDC: "|", 0xDD: "}", 0xDE: '"', 0xE2: ">",
}
_WINDOWS_SHIFTED_DIGITS = {
    0x30: ")", 0x31: "!", 0x32: "@", 0x33: "#", 0x34: "$",
    0x35: "%", 0x36: "^", 0x37: "&", 0x38: "*", 0x39: "(",
}


class KeyboardKeyState:
    """Remember the character chosen on key-down until that physical key is released."""

    def __init__(self):
        self._held = {}

    def press(self, identity, char, base):
        self._held[identity] = (char, base)

    def release(self, identity):
        return self._held.pop(identity, None)


def normalize_keyboard_char(
    char: object,
    virtual_key: object = None,
    *,
    shift_pressed: bool = False,
    windows: bool = False,
) -> str | None:
    """Normalize a global keyboard-listener key to the US QWERTY character.

    On Windows, virtual-key codes remain tied to the physical key when the
    active input language changes. On other platforms, retain the listener's
    character because their virtual-key namespaces are not Windows VK codes.
    """
    if windows:
        try:
            vk = int(virtual_key)
        except (TypeError, ValueError, OverflowError):
            vk = -1

        if 0x41 <= vk <= 0x5A:
            letter = chr(vk)
            # Preserve Caps Lock and Shift+Caps Lock as reported by the active
            # layout character; the virtual key still identifies the QWERTY key.
            if isinstance(char, str) and len(char) == 1 and char.isalpha():
                return letter if char.isupper() else letter.lower()
            return letter if shift_pressed else letter.lower()
        if 0x30 <= vk <= 0x39:
            if shift_pressed:
                return _WINDOWS_SHIFTED_DIGITS.get(vk, chr(vk))
            return chr(vk)
        if vk in _WINDOWS_VK_BASE_CHARS:
            if shift_pressed:
                return _WINDOWS_VK_SHIFTED_CHARS.get(
                    vk, _WINDOWS_VK_BASE_CHARS[vk]
                )
            return _WINDOWS_VK_BASE_CHARS[vk]

    if isinstance(char, str) and len(char) == 1:
        return char
    return None


SHIFT_SYMBOL_MAP = {
    '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6',
    '&': '7', '*': '8', '(': '9', ')': '0',
    '_': '-', '+': '=', '{': '[', '}': ']', ':': ';', '"': "'",
    '<': ',', '>': '.', '?': '/', '|': '\\', '~': '`',
}

# ═══════════════════════════════════════════════════════════════════
#                       TRANSPOSE MARKERS
# ═══════════════════════════════════════════════════════════════════

TRANSPOSE_RE = re.compile(r'Transpose\s+by\s*:\s*([+-]?\d+)', re.IGNORECASE)
TRANSPOSE_START = '\x01'
TRANSPOSE_END = '\x02'


def preprocess_song_text(text):
    if not text:
        return text
    def _repl(m):
        try:
            return f'{TRANSPOSE_START}{int(m.group(1))}{TRANSPOSE_END}'
        except ValueError:
            return ''
    return TRANSPOSE_RE.sub(_repl, text)


# ═══════════════════════════════════════════════════════════════════
#                    TIMED / MIXED NOTES FORMAT
# ═══════════════════════════════════════════════════════════════════

TIMED_MARKER = '\x03TIMED\x03'
# One grid cell is 0.1 ms. Integer cells avoid cumulative float drift while
# retaining the event precision used by the timed playback parser.
TIMED_GRID_STEP_MS = 0.1

TIMED_NOTE_RE = re.compile(
    r'(\[[^\]]+\]|[^\s{]+)'
    r'\s*\{\s*'
    r'(\d+(?:\.\d+)?)\s*(ms|g)\s+'
    r'(press|release)'
    r'\s*\}',
    re.IGNORECASE,
)

MIXED_TOKEN_RE = re.compile(
    r'(\[[^\]]+\]|[^\s{}]+)'
    r'(?:\s*\{\s*(\d+(?:\.\d+)?)\s*(ms|g)\s+(press|release)\s*\})?',
    re.IGNORECASE,
)


def is_timed_note_text(text):
    """Return whether text contains at least one explicit timed key event."""
    if not isinstance(text, str) or not text:
        return False
    return TIMED_NOTE_RE.search(text) is not None


def parse_timed_note_text(text, default_gap_ms=150, hold_ms=120):
    if not text:
        return None

    tokens = []
    ctrl_pending = False
    for m in MIXED_TOKEN_RE.finditer(text):
        keys_raw = m.group(1).strip()
        time_value = m.group(2)
        time_unit = m.group(3)
        action = m.group(4)

        # Ctrl-маркер, в т.ч. склеенный с нотой: ~e, [~e], e~
        if '~' in keys_raw:
            ctrl_pending = True
            keys_raw = keys_raw.replace('~', '').strip()
            if not keys_raw:
                continue

        if keys_raw.startswith('[') and keys_raw.endswith(']'):
            keys = ''.join(keys_raw[1:-1].split())
        else:
            keys = keys_raw
        keys = ''.join(ch for ch in keys if ch in ROBLOX_KEYS)
        if not keys:
            continue

        is_chord = len(keys) > 1
        tok = {
            'keys': keys,
            'time': (
                float(time_value) * (TIMED_GRID_STEP_MS if time_unit.lower() == "g" else 1.0)
                if time_value is not None else None
            ),
            'action': action.lower() if action else None,
        }
        if ctrl_pending:
            if not is_chord:
                tok['ctrl'] = True
            ctrl_pending = False
        tokens.append(tok)

    if not tokens:
        return None

    n = len(tokens)
    times = [None] * n
    anchors = [i for i, t in enumerate(tokens) if t['time'] is not None]
    for i in anchors:
        times[i] = tokens[i]['time']

    if not anchors:
        for i in range(n):
            times[i] = i * default_gap_ms
    else:
        first = anchors[0]
        if first > 0:
            if times[first] <= 0:
                step = default_gap_ms
                for i in range(first):
                    times[i] = times[first] - (first - i) * step
            else:
                step = times[first] / first
                for i in range(first):
                    times[i] = step * i

        for k in range(len(anchors) - 1):
            i1, i2 = anchors[k], anchors[k + 1]
            t1, t2 = times[i1], times[i2]
            span = i2 - i1
            if span > 0:
                step = (t2 - t1) / span
                for j in range(1, span):
                    times[i1 + j] = t1 + step * j

        last = anchors[-1]
        if len(anchors) >= 2:
            i1, i2 = anchors[-2], anchors[-1]
            if i2 > i1:
                rate = (times[i2] - times[i1]) / (i2 - i1)
            else:
                rate = default_gap_ms
        else:
            rate = default_gap_ms
        if rate <= 0:
            rate = default_gap_ms
        for i in range(last + 1, n):
            times[i] = times[last] + rate * (i - last)

    def _release_matches(press_keys, release_keys):
        # A partial release must not be treated as a release of the whole chord.
        return sorted(press_keys) == sorted(release_keys)

    events = []
    for i, tok in enumerate(tokens):
        t = times[i]
        if t is None:
            continue
        keys = tok['keys']
        action = tok['action']
        ctrl_flag = bool(tok.get('ctrl'))
        t_sec = round(t / 1000.0, 4)

        if action == 'release':
            events.append({'time': t_sec, 'key': keys,
                            'action': 'release', 'ctrl': ctrl_flag})
            continue

        events.append({'time': t_sec, 'key': keys,
                        'action': 'press', 'ctrl': ctrl_flag})

        release_ms = None
        for j in range(i + 1, n):
            tok2 = tokens[j]
            if _release_matches(keys, tok2['keys']) and tok2['action'] == 'release':
                if times[j] is not None:
                    release_ms = times[j]
                break
            if _release_matches(keys, tok2['keys']) and tok2['action'] in (None, 'press'):
                break

        # Explicit releases are emitted by their own token below.
        # Synthesize a release only if no matching explicit release exists.
        if release_ms is None:
            events.append({
                'time': round((t + hold_ms) / 1000.0, 4),
                'key': keys,
                'action': 'release',
                'ctrl': ctrl_flag,
            })

    events.sort(key=lambda e: e['time'])
    return events

def get_keyboard_parts(key):
    if not key or not isinstance(key, str) or len(key) != 1:
        return None, False
    if key.isupper() and key.isalpha():
        return key.lower(), True
    if key in SHIFT_SYMBOL_MAP:
        return SHIFT_SYMBOL_MAP[key], True
    if key.isalpha():
        return key.lower(), False
    return key, False


def key_to_midi(key):
    if not key or not isinstance(key, str) or len(key) != 1:
        return None
    sharp = False
    if key in SHARP_ALIASES:
        key = SHARP_ALIASES[key]
        sharp = True
    elif key.isupper():
        key = key.lower()
        sharp = True
    base = KEY_TO_MIDI.get(key)
    if base is None:
        return None
    return base + (1 if sharp else 0)


def is_valid_key(key):
    return bool(key and isinstance(key, str) and len(key) == 1 and key in ROBLOX_KEYS)

def analyze_song_range(song):
    if not song:
        return None
    notes = []
    i = 0
    while i < len(song):
        c = song[i]
        if c == TRANSPOSE_START:
            end = song.find(TRANSPOSE_END, i)
            i = end + 1 if end != -1 else i + 1
            continue
        if c == '[':
            end = song.find(']', i)
            if end == -1:
                i += 1
                continue
            for ch in song[i + 1:end]:
                n = key_to_midi(ch)
                if n is not None:
                    notes.append(n)
            i = end + 1
            continue
        n = key_to_midi(c)
        if n is not None:
            notes.append(n)
        i += 1
    if not notes:
        return None
    return (min(notes), max(notes))


def suggest_transpose(song, target_lo=48, target_hi=84):
    rng = analyze_song_range(song)
    if not rng:
        return None, None
    lo, hi = rng
    span = hi - lo
    target_center = (target_lo + target_hi) // 2
    song_center = (lo + hi) // 2
    tr = target_center - song_center
    if span > (target_hi - target_lo):
        return tr, (lo + tr, hi + tr)
    while lo + tr < target_lo:
        tr += 1
    while hi + tr > target_hi:
        tr -= 1
    return tr, (lo + tr, hi + tr)


# ─── DRAFT ───


def sanitize_note_text(song):
    """Normalize legacy note text while preserving the mixed timed format."""
    if not song:
        return song
    if song.startswith(TIMED_MARKER):
        return song
    song = preprocess_song_text(song)
    if is_timed_note_text(song):
        return TIMED_MARKER + song
    allowed = set(ROBLOX_KEYS + " \t\r[]" + TRANSPOSE_START + TRANSPOSE_END)
    song = "".join(ch for ch in song if ch in allowed)
    return song.replace("'", "")

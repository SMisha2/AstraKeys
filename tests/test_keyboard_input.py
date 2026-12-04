"""Regression tests for layout-independent global keyboard input."""

from astrakeys_core.notes import normalize_keyboard_char


def test_windows_vk_maps_russian_letter_to_physical_qwerty_key():
    assert normalize_keyboard_char("й", 0x51, windows=True) == "q"
    assert normalize_keyboard_char("ц", 0x57, windows=True) == "w"
    assert normalize_keyboard_char("ф", 0x41, windows=True) == "a"


def test_windows_vk_preserves_shifted_letter_for_black_keys():
    assert normalize_keyboard_char("Й", 0x51, shift_pressed=True, windows=True) == "Q"


def test_windows_vk_maps_shifted_digits_to_qwerty_symbols():
    assert normalize_keyboard_char("!", 0x31, shift_pressed=True, windows=True) == "!"
    assert normalize_keyboard_char("@", 0x32, shift_pressed=True, windows=True) == "@"
    assert normalize_keyboard_char(")", 0x30, shift_pressed=True, windows=True) == ")"


def test_windows_vk_maps_punctuation_including_shifted_variants():
    assert normalize_keyboard_char("ж", 0xBA, windows=True) == ";"
    assert normalize_keyboard_char("Ж", 0xBA, shift_pressed=True, windows=True) == ":"
    assert normalize_keyboard_char("х", 0xDB, windows=True) == "["
    assert normalize_keyboard_char("Х", 0xDB, shift_pressed=True, windows=True) == "{"


def test_non_windows_fallback_keeps_listener_character():
    assert normalize_keyboard_char("й", 0x51, windows=False) == "й"
    assert normalize_keyboard_char(None, None, windows=False) is None


def test_windows_unknown_vk_falls_back_to_listener_character():
    assert normalize_keyboard_char("ё", 0xFF, windows=True) == "ё"
    assert normalize_keyboard_char(None, 0xFF, windows=True) is None

def test_windows_vk_preserves_caps_lock_case_for_black_keys():
    assert normalize_keyboard_char("Й", 0x51, shift_pressed=False, windows=True) == "Q"
    assert normalize_keyboard_char("й", 0x51, shift_pressed=True, windows=True) == "q"

def test_key_release_uses_the_character_captured_when_shifted_key_was_pressed():
    from astrakeys_core.notes import KeyboardKeyState

    held = KeyboardKeyState()
    held.press(("vk", 0x31), "!", "!")
    # Shift is released before the physical 1 key. Key-up's newly normalized
    # value would now be "1", but the original press was the black key "!".
    assert held.release(("vk", 0x31)) == ("!", "!")
    assert held.release(("vk", 0x31)) is None

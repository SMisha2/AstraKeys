from __future__ import annotations

import pytest

from astrakeys_core.notes import TRANSPOSE_END, TRANSPOSE_START
from astrakeys_core.vp_sheets import (
    VP_RESPONSE_CAPTURE_SCRIPT,
    _plain_text,
    extract_vp_sheet_candidates,
    normalize_vp_sheet_notes,
)


def test_selected_text_is_importable():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets",
            "selectedText": "q w e [1Q] r t y",
            "activeValue": "",
            "elements": [],
            "network": [],
        }
    )

    assert candidates
    assert candidates[0][0] == "VP Sheets"
    assert candidates[0][1] == "q w e [1Q] r t y"


def test_api_responses_with_title_and_sheet_content_are_extracted():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets - Main Repository",
            "network": [
                {
                    "url": "/internal/search",
                    "data": {
                        "results": [
                            {
                                "title": "Moonlight Theme",
                                "content": "q w e r t y u i o p",
                            },
                            {
                                "title": "Another Song",
                                "notes": "1 2 3 4 5 6",
                            },
                        ]
                    },
                }
            ],
        }
    )

    assert ("Moonlight Theme", "q w e r t y u i o p") in candidates
    assert ("Another Song", "1 2 3 4 5 6") in candidates


def test_dom_note_fields_are_preferred_over_generic_page_text():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets",
            "elements": [
                {
                    "selector": "div.result-description",
                    "label": "Description",
                    "text": "A song written by a user, search results and labels",
                },
                {
                    "selector": "textarea.sheet-editor",
                    "label": "River Flows In You",
                    "value": "q w e r t y u i o",
                },
            ],
        }
    )

    assert candidates[0] == ("River Flows In You", "q w e r t y u i o")


def test_duplicate_payloads_are_deduplicated():
    response = {
        "title": "Theme",
        "sheet": "q w e r t y u i",
    }
    candidates = extract_vp_sheet_candidates(
        {
            "network": [
                {"data": response},
                {"data": response},
            ]
        }
    )

    assert candidates == [("Theme", "q w e r t y u i")]


def test_empty_or_non_note_payloads_are_ignored():
    assert extract_vp_sheet_candidates(
        {
            "selectedText": "",
            "network": [
                {"data": {"title": "Song", "description": "just a page description"}}
            ],
        }
    ) == []



def test_html_breaks_and_entities_are_normalized():
    assert _plain_text("<p>first<br>second</p>") == "first\nsecond"
    assert _plain_text("one&amp;two") == "one&two"


def test_page_heading_is_used_as_selected_song_title():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets - Main Repository",
            "sheetTitle": "Clair de Lune",
            "selectedText": "q w e r t y u i o p",
        }
    )

    assert candidates[0][0] == "Clair de Lune"



def test_import_removes_song_title_and_artist_and_moves_early_transpose():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets - Main Repository",
            "network": [
                {
                    "data": {
                        "title": "Golden Brown x Love Story",
                        "artist": "TommyMuzzic & Luke Muzzic",
                        "content": (
                            "Golden Brown x Love Story - TommyMuzzic & Luke Muzzic"
                            "X*⟨+1⟩*6 [qwe] r t y u i o"
                        ),
                    }
                }
            ],
        }
    )

    assert candidates
    name, notes = candidates[0]
    assert name == "Golden Brown x Love Story"
    assert notes == f"{TRANSPOSE_START}1{TRANSPOSE_END} X 6 [qwe] r t y u i o"


def test_transpose_by_header_is_applied_before_first_note():
    candidates = extract_vp_sheet_candidates(
        {
            "documentTitle": "VP Sheets",
            "network": [
                {
                    "data": {
                        "title": "Example Song",
                        "content": "Transpose by: +3\nq w e r t y u i o p",
                    }
                }
            ],
        }
    )

    assert candidates
    assert candidates[0][1] == f"{TRANSPOSE_START}3{TRANSPOSE_END} q w e r t y u i o p"


def test_numeric_transpose_metadata_is_preserved():
    candidates = extract_vp_sheet_candidates(
        {
            "network": [
                {
                    "data": {
                        "title": "Example Song",
                        "artist": "Composer",
                        "transpose": -2,
                        "content": "Example Song - Composer q w e r t y u i o p",
                    }
                }
            ]
        }
    )

    assert candidates
    assert candidates[0][1] == f"{TRANSPOSE_START}-2{TRANSPOSE_END} q w e r t y u i o p"


def test_transpose_outside_first_five_notes_stays_in_its_original_position():
    candidates = extract_vp_sheet_candidates(
        {
            "selectedText": "q w e r t y ⟨+2⟩ u i o p a s d",
            "documentTitle": "VP Sheets",
        }
    )

    assert candidates
    assert candidates[0][1] == f"q w e r t y {TRANSPOSE_START}2{TRANSPOSE_END} u i o p a s d"



def test_transpose_aliases_with_trans_substring_are_detected():
    cases = (
        "trans: +2",
        "trans +3",
        "transpose +4",
        "transposition by: -2",
        "mytransposition amount +1",
        "transposed is −3",
    )
    for instruction in cases:
        candidates = extract_vp_sheet_candidates(
            {
                "documentTitle": "VP Sheets",
                "selectedText": f"{instruction}\nq w e r t y u i o p",
            }
        )
        assert candidates, instruction
        expected = {
            "trans: +2": 2,
            "trans +3": 3,
            "transpose +4": 4,
            "transposition by: -2": -2,
            "mytransposition amount +1": 1,
            "transposed is −3": -3,
        }[instruction]
        assert candidates[0][1].startswith(
            f"{TRANSPOSE_START}{expected}{TRANSPOSE_END}"
        ), instruction



def test_clipboard_normalizer_preserves_transpose_instructions():
    notes = normalize_vp_sheet_notes("trans: -3\nq w e r t y u i o p")

    assert notes == f"{TRANSPOSE_START}-3{TRANSPOSE_END} q w e r t y u i o p"


def test_clipboard_normalizer_can_remove_title_and_detect_transpose():
    notes = normalize_vp_sheet_notes(
        "Clair de Lune\ntranspose: +2\nq w e r t y u i o p",
        title="Clair de Lune",
    )

    assert notes == f"{TRANSPOSE_START}2{TRANSPOSE_END} q w e r t y u i o p"

def test_vp_title_cleans_transpose_and_partial_markdown_emphasis():
    from astrakeys_core.vp_sheets import normalize_vp_sheet_title

    assert normalize_vp_sheet_title(
        "⟨+9⟩ Experience Flows in You - **T**ony AnnX"
    ) == "Experience Flows in You - Tony AnnX"


def test_title_transpose_is_moved_into_notes_and_heading_is_removed():
    candidates = extract_vp_sheet_candidates(
        {
            "network": [
                {
                    "data": {
                        "title": "⟨+9⟩ Experience Flows in You - **T**ony AnnX",
                        "content": (
                            "⟨+9⟩ Experience Flows in You - **T**ony AnnX"
                            "\n6 q w e r t y u i o p [1q] a s d"
                        ),
                    }
                }
            ]
        }
    )

    assert candidates
    name, notes = candidates[0]
    assert name == "Experience Flows in You - Tony AnnX"
    assert notes == f"{TRANSPOSE_START}9{TRANSPOSE_END} 6 q w e r t y u i o p [1q] a s d"


def test_selected_page_heading_is_not_imported_as_playable_notes():
    assert extract_vp_sheet_candidates(
        {
            "sheetTitle": "⟨+9⟩ Experience Flows in You - **T**ony AnnX",
            "selectedText": "⟨+9⟩ Experience Flows in You - **T**ony AnnX",
        }
    ) == []

def test_title_separates_first_note_glued_to_structured_artist():
    from astrakeys_core.vp_sheets import normalize_vp_sheet_title

    title = "⟨+9⟩ Experience Flows in You - **T**ony AnnX"
    assert normalize_vp_sheet_title(title, artist="Tony Ann") == (
        "Experience Flows in You - Tony Ann"
    )


def test_import_keeps_note_glued_to_artist_as_first_playable_note():
    candidates = extract_vp_sheet_candidates(
        {
            "network": [
                {
                    "data": {
                        "title": "⟨+9⟩ Experience Flows in You - **T**ony AnnX",
                        "artist": "Tony Ann",
                        "content": (
                            "⟨+9⟩ Experience Flows in You - **T**ony AnnX"
                            "*⟨+1⟩*6 [qwe] r t y u i o p"
                        ),
                    }
                }
            ]
        }
    )

    assert candidates
    name, notes = candidates[0]
    assert name == "Experience Flows in You - Tony Ann"
    assert notes == f"{TRANSPOSE_START}1{TRANSPOSE_END} X 6 [qwe] r t y u i o p"



def test_browser_response_capture_has_strict_memory_and_concurrency_limits():
    assert "MAX_RESPONSE_BYTES = 256 * 1024" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "MAX_CAPTURE_BYTES = 2 * 1024 * 1024" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "MAX_CAPTURE_ITEMS = 12" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "MAX_CONCURRENT_CAPTURES = 4" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "reader.cancel()" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "const measureJsonSize = (root)" in VP_RESPONSE_CAPTURE_SCRIPT
    assert "JSON.stringify(data)" not in VP_RESPONSE_CAPTURE_SCRIPT
    assert "response.clone().json()" not in VP_RESPONSE_CAPTURE_SCRIPT

@pytest.mark.parametrize("search_field", ["title", "trello", "label"])
def test_search_focus_script_targets_the_requested_official_site_field(search_field):
    from astrakeys_core.vp_sheets import build_vp_search_focus_script

    script = build_vp_search_focus_script(search_field)

    assert f"search by {search_field}" in script
    assert "input.focus()" in script
    assert "input.select()" in script


def test_search_focus_script_falls_back_to_title_for_unknown_fields():
    from astrakeys_core.vp_sheets import build_vp_search_focus_script

    script = build_vp_search_focus_script("unexpected")

    assert "search by title" in script
    assert "search by trello" not in script
    assert "search by label" not in script

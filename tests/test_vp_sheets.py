from __future__ import annotations

from astrakeys_core.vp_sheets import extract_vp_sheet_candidates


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

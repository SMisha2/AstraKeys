from __future__ import annotations

import pytest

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


def test_normalize_rejects_non_finite_time_and_invalid_keys():
    with pytest.raises(ValueError, match="out-of-range time"):
        normalize_recording_events([{"time": float("nan"), "key": "q", "action": "press"}])
    with pytest.raises(ValueError, match="invalid key"):
        normalize_recording_events([{"time": 0, "key": "💥", "action": "press"}])


def test_pair_recording_events_matches_press_and_release():
    events = normalize_recording_events([
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.2, "key": "q", "action": "release"},
        {"time": 0.3, "key": "we", "action": "press"},
        {"time": 0.6, "key": "we", "action": "release"},
    ])
    assert pair_recording_events(events) == {
        0: 1,
        1: 0,
        2: 3,
        3: 2,
    }


def test_finalize_closes_repeated_press_before_recording_the_next_one():
    events = finalize_recording_events([
        {"time": 0.1, "key": "q", "action": "press"},
        {"time": 0.4, "key": "q", "action": "press"},
        {"time": 0.5, "key": "q", "action": "release"},
    ], end_time=1.0)
    assert [(e["time"], e["action"]) for e in events] == [
        (0.1, "press"),
        (0.4, "release"),
        (0.4, "press"),
        (0.5, "release"),
    ]


def test_finalize_closes_all_held_chords_at_stop_time():
    events = finalize_recording_events([
        {"time": 0.1, "key": "q", "action": "press"},
        {"time": 0.2, "key": "we", "action": "press"},
    ], end_time=0.8)
    assert events[-2:] == [
        {"time": 0.8, "key": "q", "action": "release"},
        {"time": 0.8, "key": "we", "action": "release"},
    ]


def test_finalize_ignores_stray_release_events():
    events = finalize_recording_events([
        {"time": 0.1, "key": "q", "action": "release"},
        {"time": 0.2, "key": "w", "action": "press"},
    ], end_time=0.5)
    assert [event["key"] for event in events] == ["w", "w"]


def test_legacy_recording_reconstruction_preserves_duration():
    events = reconstruct_legacy_recording_events([
        {"time": 1.0, "key": "q", "action": "release", "duration": 0.4},
    ])
    assert events == [
        {"time": 0.6, "key": "q", "action": "press", "duration": 0.4},
        {"time": 1.0, "key": "q", "action": "release", "duration": 0.4},
    ]


def test_negative_shift_preserves_relative_timing_without_negative_values():
    shifted = shift_recording_events([
        {"time": 0.5, "key": "q", "action": "press"},
        {"time": 0.8, "key": "q", "action": "release"},
        {"time": 1.0, "key": "w", "action": "press"},
    ], -2.0)
    assert [event["time"] for event in shifted] == [0.0, 0.3, 0.5]


def test_quantize_moves_press_and_matching_release_by_same_delta():
    quantized = quantize_recording_events([
        {"time": 0.13, "key": "q", "action": "press"},
        {"time": 0.49, "key": "q", "action": "release"},
    ], 0.25)
    assert quantized[0]["time"] == 0.25
    assert quantized[1]["time"] == 0.61
    assert quantized[1]["time"] - quantized[0]["time"] == pytest.approx(0.36)


def test_quantize_keeps_a_minimum_positive_note_duration():
    quantized = quantize_recording_events([
        {"time": 0.13, "key": "q", "action": "press"},
        {"time": 0.14, "key": "q", "action": "release"},
    ], 0.25)
    assert quantized[1]["time"] > quantized[0]["time"]


def test_delete_removes_the_whole_paired_note_when_press_is_selected():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.2, "key": "q", "action": "release"},
        {"time": 0.3, "key": "w", "action": "press"},
        {"time": 0.4, "key": "w", "action": "release"},
    ]
    assert delete_recording_note(events, 0) == normalize_recording_events(events[2:])


def test_delete_removes_the_whole_paired_note_when_release_is_selected():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.2, "key": "q", "action": "release"},
    ]
    assert delete_recording_note(events, 1) == []


def test_editing_note_start_keeps_its_duration_and_changes_paired_key():
    edited = edit_recording_note([
        {"time": 0.1, "key": "q", "action": "press"},
        {"time": 0.5, "key": "q", "action": "release"},
    ], 0, new_key="we", new_start_time=0.3)
    assert edited == [
        {"time": 0.3, "key": "we", "action": "press"},
        {"time": 0.7, "key": "we", "action": "release"},
    ]


@pytest.mark.parametrize("grid", [0, -0.5, float("inf"), float("nan")])
def test_quantize_rejects_invalid_grid(grid):
    with pytest.raises(ValueError, match="grid"):
        quantize_recording_events([], grid)



def test_quantize_rejects_a_grid_that_would_overlap_repeated_same_key_notes():
    events = [
        {"time": 0.01, "key": "q", "action": "press"},
        {"time": 0.30, "key": "q", "action": "release"},
        {"time": 0.31, "key": "q", "action": "press"},
        {"time": 0.45, "key": "q", "action": "release"},
    ]
    with pytest.raises(ValueError, match="overlap"):
        quantize_recording_events(events, 0.25)


def test_editing_a_note_cannot_move_it_over_another_same_key_note():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.3, "key": "q", "action": "release"},
        {"time": 0.4, "key": "q", "action": "press"},
        {"time": 0.6, "key": "q", "action": "release"},
    ]
    with pytest.raises(ValueError, match="overlap"):
        edit_recording_note(events, 0, new_start_time=0.35)



def test_same_millisecond_press_and_release_keep_source_order_and_a_positive_duration():
    captured = [
        {"time": 0.123, "key": "q", "action": "press"},
        {"time": 0.123, "key": "q", "action": "release"},
    ]
    finalized = finalize_recording_events(captured, end_time=0.5)

    assert [event["action"] for event in finalized] == ["press", "release"]
    assert finalized[0]["time"] == 0.123
    assert finalized[1]["time"] == 0.128



def test_overlapping_notes_that_share_one_key_are_rejected():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.5, "key": "q", "action": "release"},
        {"time": 0.6, "key": "qw", "action": "press"},
        {"time": 0.8, "key": "qw", "action": "release"},
    ]
    with pytest.raises(ValueError, match="overlap"):
        edit_recording_note(events, 2, new_start_time=0.2)


def test_an_unpaired_release_cannot_be_edited_as_a_note():
    with pytest.raises(ValueError, match="no matching note press"):
        edit_recording_note([
            {"time": 0.4, "key": "q", "action": "release"},
        ], 0, new_key="w")



def test_recording_event_action_must_be_a_string():
    with pytest.raises(ValueError, match="invalid action"):
        normalize_recording_events([
            {"time": 0.1, "key": "q", "action": ["press"]},
        ])


def test_same_key_repeated_inside_one_chord_does_not_create_self_overlap():
    events = [
        {"time": 0.0, "key": "qq", "action": "press"},
        {"time": 0.2, "key": "qq", "action": "release"},
    ]
    edited = edit_recording_note(events, 0, new_key="qqq")
    assert edited[0]["key"] == "qqq"
    assert edited[1]["key"] == "qqq"



def test_legacy_recording_reconstruction_preserves_long_note_durations():
    events = reconstruct_legacy_recording_events([
        {"time": 180.0, "key": "q", "action": "release", "duration": 120.0},
    ])
    assert events == [
        {"time": 60.0, "key": "q", "action": "press", "duration": 120.0},
        {"time": 180.0, "key": "q", "action": "release", "duration": 120.0},
    ]



def test_normalizing_recording_events_does_not_mutate_the_caller_data():
    original = {
        "time": 0.1234,
        "key": "q",
        "action": "press",
        "custom": {"kept": True},
    }
    source = [original]

    normalized = normalize_recording_events(source)

    assert original["time"] == 0.1234
    assert original["custom"] == {"kept": True}
    assert normalized[0]["time"] == 0.123
    assert normalized[0]["custom"] is original["custom"]

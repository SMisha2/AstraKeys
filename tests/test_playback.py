from __future__ import annotations

import pytest

from astrakeys_core.playback import build_note_delay_schedule


def test_delay_is_generated_for_every_note_in_a_chord():
    draws = iter((12.0, 3.0, 27.0))

    schedule = build_note_delay_schedule(
        (("C", False), ("E", False), ("G", True)),
        0,
        30,
        uniform=lambda low, high: next(draws),
    )

    assert [item[0] for item in schedule] == [
        ("E", False),
        ("C", False),
        ("G", True),
    ]
    assert [item[1] for item in schedule] == [0.003, 0.012, 0.027]


def test_half_scale_is_applied_to_each_note_individually():
    draws = iter((20.0, 80.0))

    schedule = build_note_delay_schedule(
        ("C", "E"),
        10,
        100,
        scale=0.5,
        uniform=lambda low, high: next(draws),
    )

    assert schedule == [("C", 0.01), ("E", 0.04)]


def test_duplicate_note_occurrences_get_independent_delays():
    draws = iter((5.0, 15.0))

    schedule = build_note_delay_schedule(
        ("C", "C"),
        0,
        20,
        uniform=lambda low, high: next(draws),
    )

    assert schedule == [("C", 0.005), ("C", 0.015)]


def test_reversed_bounds_are_normalized():
    schedule = build_note_delay_schedule(
        ("C",),
        20,
        10,
        uniform=lambda low, high: high,
    )

    assert schedule == [("C", 0.02)]


@pytest.mark.parametrize(
    ("minimum", "maximum", "scale"),
    [(-1, 10, 1), (0, float("inf"), 1), (0, 10, -0.5)],
)
def test_invalid_delay_configuration_is_rejected(minimum, maximum, scale):
    with pytest.raises(ValueError):
        build_note_delay_schedule(("C",), minimum, maximum, scale=scale)

from __future__ import annotations

import pytest

from astrakeys_core.playback import (
    build_note_delay_schedule,
    build_timed_playback_schedule,
    choose_keyboard_mistake_keys,
    no_pedal_timing,
    normalize_bpm,
    should_show_bpm_controls,
    white_key_neighbors,
)


class _FixedRandom:
    def __init__(self, roll: float, count: int = 1):
        self.roll = roll
        self.count = count

    def random(self) -> float:
        return self.roll

    def choice(self, values):
        assert self.count in values
        return self.count

    def sample(self, population, count):
        return list(population[:count])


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


def test_release_delay_is_half_of_the_same_note_press_delay():
    from astrakeys_core.playback import build_note_release_schedule

    presses = [("C", 0.024), ("E", 0.008), ("G", 0.050)]
    releases = build_note_release_schedule(presses)

    assert releases == [("E", 0.004), ("C", 0.012), ("G", 0.025)]


def test_release_delay_is_calculated_per_note_not_per_chord():
    from astrakeys_core.playback import build_note_release_schedule

    presses = [("C", 0.010), ("E", 0.080)]
    releases = dict(build_note_release_schedule(presses))

    assert releases == {"C": 0.005, "E": 0.040}


@pytest.mark.parametrize("delay", [-0.001, float("inf"), float("nan")])
def test_release_schedule_rejects_invalid_note_delay(delay):
    from astrakeys_core.playback import build_note_release_schedule

    with pytest.raises(ValueError):
        build_note_release_schedule([("C", delay)])


def test_delayed_note_is_held_for_pedal_duration_minus_half_delay():
    from astrakeys_core.playback import delayed_note_deadlines

    timing = delayed_note_deadlines(
        press_origin=10.0,
        press_delay_seconds=0.1,
        release_origin=10.5,
    )

    assert timing is not None
    assert timing[0] == pytest.approx(10.1)
    assert timing[1] == pytest.approx(10.55)
    assert timing[1] - timing[0] == pytest.approx(0.45)


def test_delayed_note_can_start_after_pedal_up_when_hold_time_remains():
    from astrakeys_core.playback import delayed_note_deadlines

    timing = delayed_note_deadlines(
        press_origin=10.0,
        press_delay_seconds=0.1,
        release_origin=10.06,
    )

    assert timing is not None
    assert timing[0] == pytest.approx(10.1)
    assert timing[1] == pytest.approx(10.11)


@pytest.mark.parametrize("release_origin", [10.04, 10.05])
def test_delayed_note_is_skipped_when_its_release_is_not_after_its_press(
    release_origin,
):
    from astrakeys_core.playback import delayed_note_deadlines

    assert delayed_note_deadlines(
        press_origin=10.0,
        press_delay_seconds=0.1,
        release_origin=release_origin,
    ) is None


def test_delayed_note_without_pedal_release_has_no_key_up_deadline():
    from astrakeys_core.playback import delayed_note_deadlines

    assert delayed_note_deadlines(10.0, 0.1) == (10.1, None)



def test_white_key_neighbors_follow_staggered_rows_without_wrapping_edges():
    assert set(white_key_neighbors("q")) == {"1", "2", "w", "a"}
    assert set(white_key_neighbors("0")) == {"9", "o", "p"}
    assert "0" not in white_key_neighbors("q")
    assert "q" not in white_key_neighbors("0")
    assert "m" not in white_key_neighbors("1")


def test_mistake_probability_zero_and_disabled_settings_keep_the_original_key():
    rng = _FixedRandom(roll=0.0, count=2)

    assert choose_keyboard_mistake_keys("q", 0, rng=rng) == ("q",)
    assert choose_keyboard_mistake_keys("q", 100, enabled=False, rng=rng) == ("q",)
    assert choose_keyboard_mistake_keys("Q", 100, rng=rng) == ("Q",)
    assert choose_keyboard_mistake_keys("!", 100, rng=rng) == ("!",)


def test_mistake_can_replace_a_white_note_with_one_or_two_neighbours():
    one_key = choose_keyboard_mistake_keys(
        "q", 100, rng=_FixedRandom(roll=0.0, count=1)
    )
    two_keys = choose_keyboard_mistake_keys(
        "q", 100, rng=_FixedRandom(roll=0.0, count=2)
    )

    assert len(one_key) == 1
    assert len(two_keys) == 2
    assert len(set(two_keys)) == 2
    assert "q" not in one_key
    assert "q" not in two_keys
    assert set(one_key).issubset(set(white_key_neighbors("q")))
    assert set(two_keys).issubset(set(white_key_neighbors("q")))


def test_mistake_percentage_is_applied_as_a_per_note_probability():
    assert choose_keyboard_mistake_keys(
        "q", 50, rng=_FixedRandom(roll=0.49, count=1)
    ) != ("q",)
    assert choose_keyboard_mistake_keys(
        "q", 50, rng=_FixedRandom(roll=0.50, count=1)
    ) == ("q",)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(120, 120), (0, 120), (-5, 120), ("0", 120), ("90", 90), (2000, 1000), ("bad", 120)],
)
def test_normalize_bpm_removes_auto_hold_zero_mode(value, expected):
    assert normalize_bpm(value) == expected


def test_tempo_controls_are_visible_only_without_pedal():
    assert should_show_bpm_controls(False) is True
    assert should_show_bpm_controls(True) is False



@pytest.mark.parametrize(
    ("bpm", "speed", "expected_interval"),
    [(120, 1.0, 0.5), (60, 1.0, 1.0), (120, 2.0, 0.25), (240, 1.0, 0.25)],
)
def test_no_pedal_bpm_controls_note_spacing_not_key_hold(bpm, speed, expected_interval):
    interval, key_down = no_pedal_timing(bpm, speed)

    assert interval == pytest.approx(expected_interval)
    assert key_down <= 0.035
    assert key_down < interval



def test_timed_events_run_without_manual_pedal_in_auto_mode():
    from astrakeys_core.playback import should_wait_for_timed_event

    assert not should_wait_for_timed_event(
        "press", auto_play_no_pedal=True, pedal_down=False
    )
    assert not should_wait_for_timed_event(
        "release", auto_play_no_pedal=True, pedal_down=True
    )


def test_timed_events_wait_for_pedal_down_and_up_in_pedal_mode():
    from astrakeys_core.playback import should_wait_for_timed_event

    assert should_wait_for_timed_event(
        "press", auto_play_no_pedal=False, pedal_down=False
    )
    assert not should_wait_for_timed_event(
        "press", auto_play_no_pedal=False, pedal_down=True
    )
    assert should_wait_for_timed_event(
        "release", auto_play_no_pedal=False, pedal_down=True
    )
    assert not should_wait_for_timed_event(
        "release", auto_play_no_pedal=False, pedal_down=False
    )


def test_timed_events_respect_pause_and_freeze_in_both_pedal_modes():
    from astrakeys_core.playback import should_wait_for_timed_event

    for auto_play in (True, False):
        assert should_wait_for_timed_event(
            "press", auto_play_no_pedal=auto_play, pedal_down=True,
            playback_paused=True,
        )
        assert should_wait_for_timed_event(
            "release", auto_play_no_pedal=auto_play, pedal_down=False,
            frozen=True,
        )



def test_shared_timeline_rebases_selected_event_and_scales_speed():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.5, "key": "q", "action": "release"},
        {"time": 1.0, "key": "w", "action": "press"},
    ]

    schedule = build_timed_playback_schedule(
        events,
        speed=2.0,
        start_index=1,
    )

    assert [(item.key, item.action) for item in schedule] == [
        ("q", "release"),
        ("w", "press"),
    ]
    assert [item.deadline_seconds for item in schedule] == pytest.approx(
        [0.0, 0.25]
    )


def test_shared_timeline_sorts_events_stably_at_equal_timestamps():
    events = [
        {"time": 0.2, "key": "q", "action": "release"},
        {"time": 0.1, "key": "w", "action": "press"},
        {"time": 0.1, "key": "q", "action": "press"},
    ]

    schedule = build_timed_playback_schedule(events)

    assert [(item.key, item.action) for item in schedule] == [
        ("w", "press"),
        ("q", "press"),
        ("q", "release"),
    ]
    assert [item.deadline_seconds for item in schedule] == pytest.approx(
        [0.0, 0.0, 0.1]
    )


def test_shared_timeline_limit_uses_speed_adjusted_song_time():
    events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.5, "key": "q", "action": "release"},
        {"time": 1.0, "key": "w", "action": "press"},
    ]

    schedule = build_timed_playback_schedule(
        events,
        speed=2.0,
        limit_seconds=0.3,
    )

    assert [(item.key, item.action) for item in schedule] == [
        ("q", "press"),
        ("q", "release"),
    ]


def test_shared_timeline_returns_empty_for_out_of_range_start_or_empty_events():
    assert build_timed_playback_schedule([]) == []
    assert build_timed_playback_schedule(
        [{"time": 0.0, "key": "q", "action": "press"}],
        start_index=10,
    ) == []


@pytest.mark.parametrize(
    ("events", "kwargs"),
    [
        ([{"time": float("nan"), "key": "q", "action": "press"}], {}),
        ([{"time": -0.1, "key": "q", "action": "press"}], {}),
        ([{"time": 0.0, "key": "", "action": "press"}], {}),
        ([{"time": 0.0, "key": "q", "action": "note_on"}], {}),
        ([{"time": 0.0, "key": "q", "action": "press"}], {"speed": 0}),
        ([{"time": 0.0, "key": "q", "action": "press"}], {"limit_seconds": -1}),
    ],
)
def test_shared_timeline_rejects_invalid_events_and_clock_settings(events, kwargs):
    with pytest.raises(ValueError):
        build_timed_playback_schedule(events, **kwargs)

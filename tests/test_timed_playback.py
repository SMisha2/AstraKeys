from __future__ import annotations

from AstraKeys import RobloxPianoBot


def test_timed_playback_scopes_ctrl_to_the_matching_key_press():
    class FakePlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press", "ctrl": True},
                {"time": 0.0, "key": "w", "action": "press", "ctrl": False},
                {"time": 0.01, "key": "q", "action": "release", "ctrl": True},
                {"time": 0.01, "key": "w", "action": "release", "ctrl": False},
            ]
            self.pressed = []
            self.released = []

        def press_key(self, key):
            self.pressed.append((key, self._ctrl_active))

        def release_key(self, key):
            self.released.append((key, self._ctrl_active))

        def release_all(self):
            self._ctrl_active = False

        def _release_ctrl(self):
            self._ctrl_active = False

        def _gui_update(self):
            return None

    player = FakePlayer()
    RobloxPianoBot._playback_worker(player)

    assert player.pressed == [("q", True), ("w", False)]
    assert player.released == [("q", False), ("w", False)]
    assert player._ctrl_active is False



def test_timed_playback_can_start_at_a_later_event():
    class FakePlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        playback_start_index = 2
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press"},
                {"time": 0.1, "key": "q", "action": "release"},
                {"time": 0.2, "key": "w", "action": "press"},
                {"time": 0.3, "key": "w", "action": "release"},
            ]
            self.pressed = []
            self.released = []

        def press_key(self, key):
            self.pressed.append(key)

        def release_key(self, key):
            self.released.append(key)

        def release_all(self):
            return None

        def _release_ctrl(self):
            return None

        def _gui_update(self):
            return None

    player = FakePlayer()
    RobloxPianoBot._playback_worker(player)

    assert player.pressed == ["w"]
    assert player.released == ["w"]
    assert player.playback_start_index == 0

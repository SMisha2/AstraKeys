from types import SimpleNamespace

from AstraKeys import BotGUI


class _FakeSongDisplay:
    def __init__(self):
        self.html = None
        self.text = None

    def setHtml(self, value):
        self.html = value

    def setPlainText(self, value):
        self.text = value


def test_song_switch_repaints_even_when_the_new_song_starts_at_same_position():
    gui = SimpleNamespace(
        bot=SimpleNamespace(song="q w e", note_index=0),
        song_display=_FakeSongDisplay(),
        _song_display_cache={
            "song": "old song",
            "vis_str": "old song",
            "vis_to_orig": list(range(8)),
        },
        _song_display_last_pos=0,
    )

    BotGUI._update_song_display(gui)

    assert gui.song_display.html is not None
    assert "q" in gui.song_display.html
    assert gui._song_display_last_pos == 0

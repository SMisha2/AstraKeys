from astrakeys_platform.audio import AudioNotePlayer


class FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class FakeSoundDevice:
    def __init__(self):
        self.streams = []

    def OutputStream(self, **kwargs):
        stream = FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


class FakeNumpy:
    pass


def test_audio_player_is_gracefully_disabled_without_optional_dependencies():
    player = AudioNotePlayer(sounddevice_module=None, numpy_module=None)

    assert player.ok is False
    assert player._ensure_stream() is False
    player.note_on(60)
    player.note_off(60)
    player.all_notes_off()
    player.close()


def test_audio_player_opens_only_one_stream():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    assert player._ensure_stream() is True
    assert player._ensure_stream() is True
    assert len(sounddevice.streams) == 1
    assert sounddevice.streams[0].started
    assert sounddevice.streams[0].kwargs["samplerate"] == 44100


def test_audio_player_tracks_note_lifecycle_and_closes_stream():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        volume=1.5,
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )
    player.note_on(69, velocity=64)

    assert player.volume == 1.0
    assert player._voices[69]["freq"] == 440.0
    assert player._voices[69]["release_frame"] is None

    player.note_off(69)
    assert player._voices[69]["release_frame"] == player._frame

    player.note_on(60)
    player.all_notes_off()
    assert player._voices[60]["release_frame"] == player._frame

    stream = sounddevice.streams[0]
    player.close()
    assert stream.stopped
    assert stream.closed
    assert player._stream is None


def test_audio_player_limits_polyphony_to_oldest_voice():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )
    player.MAX_VOICES = 2
    player.note_on(60)
    player._frame = 100
    player.note_on(62)
    player._frame = 200
    player.note_on(64)

    assert 60 not in player._voices
    assert set(player._voices) == {62, 64}

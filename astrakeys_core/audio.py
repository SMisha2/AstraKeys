"""Pure block synthesizer for AstraKeys' built-in audio preview."""


def synthesize_audio_block(voices, current_frame, frames, sample_rate, volume, np):
    """Render a stereo float32 block and return voices whose release tail ended.

    The NumPy module is injected so this helper remains importable on systems
    where the optional audio dependency is not installed.
    """
    if np is None:
        return None, []
    if frames <= 0:
        return np.zeros((0, 2), dtype=np.float32), []

    samples = np.arange(frames, dtype=np.float32)
    mix = np.zeros(frames, dtype=np.float32)
    remove_notes = []
    attack, decay, sustain = 0.004, 0.08, 0.65

    for note, voice in voices.items():
        age_frames = current_frame + samples - voice["start_frame"]
        age = np.maximum(0.0, age_frames) / sample_rate
        envelope = np.full(frames, sustain, dtype=np.float32)

        attack_mask = age < attack
        if np.any(attack_mask):
            envelope[attack_mask] = age[attack_mask] / attack

        decay_mask = (age >= attack) & (age < attack + decay)
        if np.any(decay_mask):
            envelope[decay_mask] = 1.0 - (1.0 - sustain) * (
                (age[decay_mask] - attack) / decay
            )

        release_frame = voice.get("release_frame")
        if release_frame is not None:
            release_age = (current_frame + samples - release_frame) / sample_rate
            release_mask = release_age >= 0.0
            if np.any(release_mask):
                envelope *= np.where(
                    release_mask, np.exp(-8.0 * release_age), 1.0
                )
            if release_age[-1] > 0.3:
                remove_notes.append(note)

        phase = 2.0 * np.pi * voice["freq"] * age_frames / sample_rate
        wave = (
            np.sin(phase)
            + 0.35 * np.sin(2.0 * phase)
            + 0.18 * np.sin(3.0 * phase)
            + 0.08 * np.sin(4.0 * phase)
        )
        mix += wave * (0.22 * voice["velocity"] * envelope)

    mix *= max(0.0, min(1.0, float(volume)))
    mix = np.tanh(mix * 0.8) * 0.9
    stereo = np.empty((frames, 2), dtype=np.float32)
    stereo[:, 0] = mix
    stereo[:, 1] = mix
    return stereo, remove_notes

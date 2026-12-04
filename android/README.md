# AstraKeys for Android

This is a separate native Android companion app. It does not replace the Windows/PyQt desktop application.

## Build

The project uses Android Gradle Plugin 8.7.3, Kotlin 2.0.21, Java 17 and compile SDK 35.

From Android Studio, open the `android/` directory and sync Gradle.

GitHub Actions builds exactly one Android APK from the single app variant. There are no Full/Lite editions and no separate feature packages. After the Android PR is merged and CI passes, the workflow publishes the **AstraKeys Android v0.1.0** prerelease with one file: `AstraKeys-Android.apk`. The matching Actions artifact is also retained for 14 days. The APK is debug-signed for direct testing, not a Play Store production release. The Android tag uses its own `android-v` prefix and does not replace the Windows release.

## First prototype features

- Dark, phone-first Compose interface.
- Local playlist persisted on the device.
- Multi-file import through Android's document picker.
- Standard MIDI/KAR import with tempo maps, note-on/off and sustain CC64.
- MP3/WAV and other device-decodable audio are decoded locally and passed through an approximate spectral transcription pass. Sample-rate conversion preserves the source duration and does not pad short audio files.
- Playback speed range 0.1x–5x for the no-pedal mode.
- Editable 61-key C2–C7 screen coordinate profile.
- Floating accessibility overlay: a draggable note marker can be placed over the target piano key; `‹`, `›` select the MIDI pitch and `✓` saves its screen coordinate.
- Floating play/stop/pedal controls. The optional pedal coordinate is calibrated separately on the target piano.

## Android permissions and current limitations

The user must explicitly enable the AstraKeys Accessibility Service in Android Settings. It sends gestures only to the coordinates the user sets; it does not read other apps' screen contents.

Playback uses timed touch strokes: note-down and note-up follow each MIDI event's start and duration, including overlapping notes. Long holds are continued across short Android gesture windows so that a song is not limited to one system gesture. The pedal button holds the separately calibrated pedal coordinate while playback is active. Android and the target piano still impose a finite simultaneous-touch limit; when one same-time chord exceeds the available stroke capacity, excess notes are reported instead of being silently retimed. Device/game-specific touch behavior should be tested on the actual target piano.

The audio transcription is an offline spectral estimate, not a trained piano transcription model. It can miss quiet notes, confuse harmonics, and needs review. MIDI import is the accurate path for MIDI files.

No account, subscription, cloud transcription API or paid service is required. Imported audio and MIDI are processed locally.

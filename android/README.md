# AstraKeys for Android

This is a separate native Android companion app. It does not replace the Windows/PyQt desktop application.

## Build

The project uses Android Gradle Plugin 8.7.3, Kotlin 2.0.21, Java 17 and compile SDK 35.

From Android Studio, open the `android/` directory and sync Gradle.

A debug APK is built in GitHub Actions by the **Android APK** workflow. Open the successful workflow run and download the `AstraKeys-Android-debug` artifact. The APK is not automatically published as a GitHub Release.

## First prototype features

- Dark, phone-first Compose interface.
- Local playlist persisted on the device.
- Multi-file import through Android's document picker.
- Standard MIDI/KAR import with tempo maps, note-on/off and sustain CC64.
- MP3/WAV and other device-decodable audio are decoded locally and passed through an approximate spectral transcription pass.
- Playback speed range 0.1x–5x for the no-pedal mode.
- Editable 61-key C2–C7 screen coordinate profile.
- Floating accessibility overlay: a draggable note marker can be placed over the target piano key; `‹`, `›` select the MIDI pitch and `✓` saves its screen coordinate.
- Floating play/stop/pedal-mode controls.

## Android permissions and current limitations

The user must explicitly enable the AstraKeys Accessibility Service in Android Settings. It sends gestures only to the coordinates the user sets; it does not read other apps' screen contents.

This is an early prototype. Gesture playback currently sends short touch pulses grouped into chords. It does not yet guarantee independent overlapping key holds, true external-game sustain-pedal timing, or precise multi-touch on every Android device. The pedal control is a mode switch in this first build, not a fully mapped sustain pedal yet.

The audio transcription is an offline spectral estimate, not a trained piano transcription model. It can miss quiet notes, confuse harmonics, and needs review. MIDI import is the accurate path for MIDI files.

No account, subscription, cloud transcription API or paid service is required. Imported audio and MIDI are processed locally.

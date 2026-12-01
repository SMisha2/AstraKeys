# Changelog

## Unreleased — build, release and modular core

- Extract note parsing, key mapping and transposition helpers into `astrakeys_core/notes.py`.
- Extract safe recording archive validation into `astrakeys_core/recordings.py`.
- Extract MIDI export event conversion into `astrakeys_core/midi.py`.
- Extract deterministic stereo synthesis into `astrakeys_core/audio.py`.
- Add isolated unit tests for MIDI timing, legacy recording import and generated audio samples.
- Build the Windows executable through a dedicated, repeatable PyInstaller script.
- Stamp the EXE with the application version and product metadata shown in Windows file properties.
- Run a self-test against the packaged EXE before the build can be published.
- Publish a build manifest and SHA-256 checksum with every Windows build.
- Generate the README version badge and release summary from `CURRENT_VERSION` and this changelog.

## 1.3.2

- Store settings, playlists, recordings, logs, and backups in the user's AppData directory.
- Migrate existing user data from the application directory without deleting the originals.
- Validate recording ZIP archives before importing; reject unsafe paths and oversized archives.
- Prevent imported recordings from overwriting existing files.
- Fix duplicate release events and partial-chord matching in timed notation.
- Restore the missing ampersand key mapping.
- Restrict self-updates to packaged EXE builds and verify GitHub SHA-256 asset digests when provided.
- Add automated regression tests and dependency manifests.

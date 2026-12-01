# Changelog

## Unreleased — build, release and modular core

- Replace the PyInstaller one-file packer with Nuitka native compilation for the Windows x64 executable.
- Keep the EXE self-contained and independent of the Python installation on the target computer.
- Detect Nuitka-built applications correctly so AppData paths and self-updates continue to work.
- Verify the packaged executable can load PyQt6, audio, MIDI, keyboard input, Windows APIs, and the modular core.
- Add optional Authenticode signing through protected GitHub repository secrets.
- Publish releases automatically for matching semantic-version tags after the Windows build and smoke test pass.
- Generate a GitHub build-provenance attestation and publish the EXE, SHA-256 checksum, and build manifest.

- Extract note parsing, key mapping and transposition helpers into `astrakeys_core/notes.py`.
- Extract safe recording archive validation into `astrakeys_core/recordings.py`.
- Extract MIDI export event conversion into `astrakeys_core/midi.py`.
- Extract deterministic stereo synthesis into `astrakeys_core/audio.py`.
- Add isolated unit tests for MIDI timing, legacy recording import and generated audio samples.
- Build the Windows executable through a dedicated, repeatable Nuitka compiler script.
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

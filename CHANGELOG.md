# Changelog

## Unreleased

- Add OS-aware persistent data locations: AppData on Windows, Application Support on macOS, and XDG data directories on Linux.
- Add native Linux AppImage and macOS DMG build scripts for both Full and Lite desktop editions.
- Add Linux x86_64/ARM64 and macOS Apple Silicon/Intel CI build and test jobs.
- Keep Windows-only window targeting, native title-bar colors, and WinAPI pedal polling isolated; use pynput key events for pedal state on Linux and macOS.
- Explain Linux X11/XWayland keyboard limitations and the macOS Accessibility permission needed for global keyboard input.
- Keep automatic in-app replacement updates Windows-only until platform-specific update/install flows are implemented.


## 1.5.3

- Add a shared event timeline for timed playback and expand regression coverage for note scheduling.
- Make Windows piano input follow physical keyboard keys across Russian and English layouts; keep press/release pairs matched when modifier state changes.
- Improve Android permission onboarding and make first playback startup safer.
- Present VP Sheets imports as a clean title list and focus searches on the selected title field.
- Add bounded, sanitized `.log` / `.txt` attachments to bug reports, with credential and local-path redaction.
- Update repository, catalogue, issue and release links to the canonical `sqeuka/AstraKeys` location.
- Add feedback automation that groups incoming issues and suggestions into batches of three.

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.2

- Paginate the recording editor in 500-note pages and cache note-pair indexes between page changes, so large recordings do not create a huge widget list or repeatedly rebuild event pairs.
- Preserve legacy recording note durations up to the supported 24-hour limit instead of truncating long notes at one minute.

- Rework recording capture to be thread-safe and finalize real press/release pairs at stop time, including repeated and still-held notes.
- Add a pair-aware recording editor: edit the note key and start time, preserve note duration, delete both press/release events together, quantize without changing note lengths, undo/redo, preview, save changes in place, or save a separate copy.
- Save recording JSON and its index atomically, roll back failed edits, normalize damaged legacy index entries, and use unique case-insensitive recording names.
- Fix recording ZIP export so its archive layout round-trips through the built-in importer; skip unsafe paths and unrelated temporary files.
- Add a one-click in-app bug report shortcut (Ctrl+Shift+B) that opens a prefilled public GitHub issue; diagnostics are optional and limited to app/system versions and feature availability.
- Keep only Russian and English UI translations, align translation keys and placeholders, and localize bulk-import progress.
- Skip oversized application icons during packaging; the icon must not exceed 20 MB.
- Improve recording management with case-insensitive search, shown/total count, batched rendering, responsive selection, and rollback when index updates fail.

- Normalize blank or missing legacy playlist titles so search, rename and duplicate-name handling remain safe.

- Keep local search results synchronized after manual add, VP Sheets import, delete and rename; preserve the selected song when deleting or reordering, stop playback when deleting the active song, and persist drag order.

- Add debounced, case-insensitive local playlist title search with a live shown/total count; pause drag reordering while the list is filtered.

- Speed up large playlist imports by allocating duplicate titles incrementally and batching the playlist widget refresh.

- Handle MIDI All Notes Off, All Sound Off and Reset All Controllers so sustained notes close at the correct event time.

- Harden EXE updates: validate the release asset size, cap downloads, and remove partial files after failed or cancelled transfers.

- Add an optional exact-time MIDI conversion mode that preserves individual note starts and releases without running grid quantization.
- Add optional MIDI sustain-pedal (CC64) handling; keep legacy note-off behavior as the default and respect pedal events in audio-transcription MIDI output.
- Verify the ByteDance piano checkpoint against its pinned SHA-256 digest and exact file size before use; cache successful verification for the current process.
- Fix timed-note editor navigation so the note list excludes release events and playback can start directly at the selected note.
- Use monotonic clocks for recording and playback timing, and scope Ctrl to the note-on event during timed playback.
- Add regression tests for exact MIDI timing, overlapping repeated notes, sustain-pedal behavior, checkpoint integrity and timed-note seeking.

- Repair VP Sheets imports when song titles contain transpose prefixes or partial Markdown emphasis; clean the playlist title and move transpose into the note stream.
- Prefer actual sheet/editor/API data over selected page text so a song heading is not imported as a sequence of playable keys.
- Add a direct search bar and focused title search to the embedded VP Sheets browser, while keeping an external-browser fallback.
- Add a note editor with a clickable note list for choosing the playback start position.
- Add a themed, pausable and cancellable update progress window with checksum verification.
- Match the native Windows title bar to the selected application theme.
- Show F6 freeze and play-with-mistakes controls in Lite; streamline pedal/BPM controls, remove Initial Transpose and remove the Check Updates option.
- Add separate AstraKeys Full and Lite Windows executables. Lite excludes Qt WebEngine and uses a simpler game-focused interface.
- Keep local playlists, playback, speed and transpose controls, pedal/auto-play settings, the app-following notes overlay, external VP Sheets import and automatic updates in Lite.
- Keep advanced recording, recording history, MIDI tools, the converter and the shared community catalogue in Full.
- Improve VP Sheets import: strip song and artist labels, recognize `trans:`, `trans`, `transpose`, and other words containing `trans`, and apply early transpose instructions before the first note.
- Let the floating notes overlay follow a selected open Windows application and dock to one of its four corners.
- Add edition- and version-aware update selection, automatic same-edition updates, and mandatory SHA-256 verification before replacing the running executable.
- Publish both editions, checksums and per-edition build manifests in one release.

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.1

- Release build for AstraKeys v1.5.1.


## 1.5.0

- Release build for AstraKeys v1.5.0.


## 1.4.9

- Release build for AstraKeys v1.4.9.


## 1.4.8

- Release build for AstraKeys v1.4.8.


## 1.4.7

- Keep BPM controls limited to no-pedal playback. BPM now sets the interval between notes; notes are released after a short tap instead of being held for a full beat.
- Remove the obsolete automatic-hold timer and retain pedal-controlled note duration only in pedal mode.
- Make the embedded VP Sheets browser more reliable with JavaScript/local storage, a normalized browser user agent and an automatic external-browser fallback if the embedded page fails.
- Retry the AstraKeys community catalogue through public CDN mirrors and clearly distinguish its approved-song list from VP Sheets.
- Prefer GitHub's public Releases Atom feed for update checks, verify EXE downloads against SHA-256 sidecars and cache release metadata to avoid REST API rate limits.
- Fix the same-version release workflow so it can safely replace the existing v1.4.7 assets after a successful Windows build.


## 1.4.6

- Release build for AstraKeys v1.4.6.


## 1.4.5

- Add a public, shared community song catalogue with on-demand refresh and search.
- Allow users to submit local songs for review; only maintainer-approved, rights-confirmed submissions are published.
- Keep local playlists isolated from the shared catalogue and preserve VP Sheets search/import.


## 1.4.4

- Release build for AstraKeys v1.4.4.


## 1.4.3

- Release build for AstraKeys v1.4.3.


## 1.4.2

- Release build for AstraKeys v1.4.2.


## 1.4.0

- Integrate AstraConv into AstraKeys as a built-in MIDI-to-Roblox keyboard converter.
- Add MIDI/KAR parsing with tempo-map support, chord grouping, rhythm quantization and pitch-range handling.
- Add note filters, pause markers, chord-size limits, output formatting and direct import into the AstraKeys playlist.
- Preserve the original AstraConv keyboard layout and extended-range Ctrl markers.
- Add optional audio/video transcription through Transkun or ByteDance with FFmpeg; neural backends and model weights are not bundled in the standard EXE.
- Store converter preferences alongside other AstraKeys user data in AppData.
- Add isolated regression tests for MIDI reading, tempo changes, quantization, chord trimming and output tokens.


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

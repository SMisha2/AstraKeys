# AstraKeys built-in song catalogue

Put songs you are allowed to redistribute in this folder. The release workflow
automatically packages them into the downloaded AstraKeys executable.

Supported inputs (files or inside ZIP archives):

- MIDI and KAR files: converted to AstraKeys piano notation during the build
  using the standard converter defaults.
- TXT files: already-converted AstraKeys piano notation; the file name becomes
  the playlist title.
- JSON files: exported playlists containing name and content fields.

You can keep a large collection in one or more ZIP files, or split it into
subfolders. Do not put unrelated files here. ZIP files are read without being
extracted.

When a user launches a release for the first time, its built-in songs are merged
into the user's playlist. Existing songs are kept. When a later release contains
new songs, only tracks not previously imported from the built-in catalogue are
added; removing a song from a personal playlist will not cause it to reappear
on every launch.

Only add public-domain songs, your own compositions, or MIDI/text files for
which you have permission to redistribute them with AstraKeys. Do not place
commercial songs or other protected material in public releases without the
necessary rights.

For local testing, run:

    python scripts/build_playlist_catalog.py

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

Bundled songs appear in the **Shared catalogue** tab. They are not added to
a user's local playlist automatically. A user chooses a song and selects
**Add selected to local**; only then is it copied into the personal playlist.
This keeps the local playlist under the user's control and prevents a large
release catalogue from mixing with their own selections.

Only add public-domain songs, your own compositions, or MIDI/text files for
which you have permission to redistribute them with AstraKeys. Do not place
commercial songs or other protected material in public releases without the
necessary rights.

For local testing, run:

    python scripts/build_playlist_catalog.py

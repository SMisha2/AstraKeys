"""Create the compressed song catalogue embedded into AstraKeys.exe."""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astrakeys_core.playlist_library import (  # noqa: E402
    SUPPORTED_EXTENSIONS,
    load_playlist_sources,
    merge_bundled_songs,
)

SOURCE_DIR = ROOT / "assets" / "song_catalog"
OUTPUT_FILE = ROOT / "assets" / "bundled_playlist.json.gz"


def build() -> int:
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    sources = sorted(
        (
            path for path in SOURCE_DIR.rglob("*")
            if path.is_file() and path.suffix.casefold() in SUPPORTED_EXTENSIONS
        ),
        key=lambda path: str(path.relative_to(SOURCE_DIR)).casefold(),
    )

    if not sources:
        OUTPUT_FILE.unlink(missing_ok=True)
        print("No bundled songs found. The EXE will start with an empty playlist.")
        return 0

    print(f"Preparing {len(sources):,} source file(s) for the built-in playlist...")
    songs, errors = load_playlist_sources(sources)
    unique_songs, _fingerprints, added = merge_bundled_songs([], songs)

    for message in errors[:30]:
        print(f"WARNING: {message}")
    if len(errors) > 30:
        print(f"WARNING: plus {len(errors) - 30:,} more import warning(s).")

    if not unique_songs:
        raise SystemExit(
            "The song catalogue contains files, but no usable songs could be loaded."
        )

    payload = json.dumps(
        {
            "schema_version": 1,
            "songs": [
                {"name": name, "content": content}
                for name, content in unique_songs
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT_FILE.with_suffix(OUTPUT_FILE.suffix + ".tmp")
    with temporary.open("wb") as target:
        with gzip.GzipFile(
            filename="",
            mode="wb",
            compresslevel=9,
            fileobj=target,
            mtime=0,
        ) as compressed:
            compressed.write(payload)
    temporary.replace(OUTPUT_FILE)

    print(
        f"Bundled {added:,} unique song(s): "
        f"{OUTPUT_FILE.stat().st_size:,} compressed bytes."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(build())

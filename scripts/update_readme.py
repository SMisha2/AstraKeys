"""Update or verify version and release notes embedded in README.md."""

from __future__ import annotations

import argparse
from pathlib import Path

from release_metadata import read_app_version, render_readme

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail instead of writing when README.md is out of date",
    )
    args = parser.parse_args()

    app_file = ROOT / "AstraKeys.py"
    changelog_file = ROOT / "CHANGELOG.md"
    readme_file = ROOT / "README.md"

    version = read_app_version(app_file)
    current_readme = readme_file.read_text(encoding="utf-8")
    changelog = changelog_file.read_text(encoding="utf-8")
    generated = render_readme(current_readme, version, changelog)

    if args.check:
        if generated != current_readme:
            print("README.md is stale. Run: python scripts/update_readme.py")
            return 1
        print(f"README.md is up to date for AstraKeys v{version}.")
        return 0

    if generated != current_readme:
        readme_file.write_text(generated, encoding="utf-8", newline="\n")
        print(f"Updated README.md for AstraKeys v{version}.")
    else:
        print(f"README.md is already up to date for AstraKeys v{version}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from pathlib import Path

import pytest

from scripts.release_metadata import (
    CHANGELOG_END,
    CHANGELOG_START,
    VERSION_END,
    VERSION_START,
    changelog_sections,
    next_release_version,
    prepare_changelog_for_release,
    read_app_version,
    render_readme,
    render_windows_version_info,
    version_tuple,
)

CHANGELOG = """# Changelog

## Unreleased — tooling

- Add build verification.
- Generate README metadata.

## 1.3.2

- Fix recording imports.
- Improve timed notes.
"""


def test_reads_version_without_importing_the_application(tmp_path: Path):
    app_file = tmp_path / "AstraKeys.py"
    app_file.write_text('CURRENT_VERSION = "2.4.6"\n', encoding="utf-8")
    assert read_app_version(app_file) == "2.4.6"


def test_rejects_non_semantic_app_version(tmp_path: Path):
    app_file = tmp_path / "AstraKeys.py"
    app_file.write_text('CURRENT_VERSION = "development"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="semantic version"):
        read_app_version(app_file)


def test_changelog_sections_are_parsed_in_order():
    assert [name for name, _ in changelog_sections(CHANGELOG)] == [
        "Unreleased — tooling",
        "1.3.2",
    ]


def test_readme_uses_current_version_and_both_changelog_sections():
    template = (
        "top\n"
        f"{VERSION_START}\nold version\n{VERSION_END}\n"
        "middle\n"
        f"{CHANGELOG_START}\nold notes\n{CHANGELOG_END}\n"
        "bottom\n"
    )
    result = render_readme(template, "1.3.2", CHANGELOG)
    assert 'alt="Version v1.3.2"' in result
    assert "Current version: <code>v1.3.2</code>" in result
    assert "### 🚧 Unreleased" in result
    assert "### v1.3.2" in result
    assert "Improve timed notes." in result
    assert "old version" not in result
    assert "old notes" not in result


def test_readme_generation_requires_the_current_changelog_section():
    template = (
        f"{VERSION_START}\nversion\n{VERSION_END}\n"
        f"{CHANGELOG_START}\nnotes\n{CHANGELOG_END}\n"
    )
    with pytest.raises(ValueError, match="no section for current version"):
        render_readme(template, "9.9.9", CHANGELOG)


def test_readme_generation_rejects_missing_or_duplicate_markers():
    template = f"{VERSION_START}\nversion\n{VERSION_END}\n"
    with pytest.raises(ValueError, match="exactly one generated block"):
        render_readme(template, "1.3.2", CHANGELOG)


def test_windows_version_resource_contains_file_and_product_versions():
    output = render_windows_version_info("1.3.2")
    assert "filevers=(1, 3, 2, 0)" in output
    assert 'StringStruct("FileVersion", "1.3.2")' in output
    assert 'StringStruct("OriginalFilename", "AstraKeys.exe")' in output


def test_semantic_version_tuple():
    assert version_tuple("1.3.2") == (1, 3, 2)


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ("1.4.3", "1.4.4"),
        ("1.4.9", "1.5.0"),
        ("1.9.9", "2.0.0"),
        ("2.0.0", "2.0.1"),
        ("1.10.9", "1.11.0"),
    ],
)
def test_next_release_version_uses_requested_decimal_rollover(current, expected):
    assert next_release_version(current) == expected


def test_next_release_version_rejects_invalid_input():
    with pytest.raises(ValueError, match="Unsupported version"):
        next_release_version("v1.4.9")




def test_prepare_release_moves_unreleased_notes_into_versioned_section():
    result = prepare_changelog_for_release(CHANGELOG, "1.5.2")
    sections = changelog_sections(result)
    assert sections[0][0] == "1.5.2"
    assert "- Add build verification." in sections[0][1]
    assert "- Generate README metadata." in sections[0][1]
    assert "Include the native Android companion as one APK" in sections[0][1]
    assert "Unreleased" not in result
    assert "## 1.3.2" in result


def test_prepare_release_promotes_notes_above_existing_releases():
    existing = """# Changelog

## 1.5.1

- Previous stable release.

## Unreleased

- A new Windows improvement.

## 1.4.9

- Older release.
"""
    result = prepare_changelog_for_release(existing, "1.5.2")
    names = [name for name, _ in changelog_sections(result)]
    assert names == ["1.5.2", "1.5.1", "1.4.9"]
    assert "A new Windows improvement." in result


def test_prepare_release_rejects_duplicate_version_section():
    existing = """# Changelog

## 1.5.2

- Already released.
"""
    with pytest.raises(ValueError, match="already has a section"):
        prepare_changelog_for_release(existing, "1.5.2")


def test_prepare_release_creates_section_when_unreleased_is_missing():
    existing = """# Changelog

## 1.5.1

- Previous release.
"""
    result = prepare_changelog_for_release(existing, "1.5.2")
    sections = changelog_sections(result)
    assert sections[0][0] == "1.5.2"
    assert "Include the native Android companion as one APK" in sections[0][1]
    assert "## 1.5.1" in result

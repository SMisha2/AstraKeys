"""Shared version, changelog and Windows metadata helpers."""

from __future__ import annotations

import ast
import re
from pathlib import Path

VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
VERSION_START = "<!-- ASTRAKEYS:VERSION:START -->"
VERSION_END = "<!-- ASTRAKEYS:VERSION:END -->"
CHANGELOG_START = "<!-- ASTRAKEYS:CHANGELOG:START -->"
CHANGELOG_END = "<!-- ASTRAKEYS:CHANGELOG:END -->"


def read_app_version(app_file: str | Path) -> str:
    """Read CURRENT_VERSION as a literal from AstraKeys.py without importing the GUI."""
    source = Path(app_file).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(app_file))

    for node in ast.walk(tree):
        value_node = None
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
            value_node = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value_node = node.value

        if value_node is None:
            continue
        if any(isinstance(target, ast.Name) and target.id == "CURRENT_VERSION" for target in targets):
            version = ast.literal_eval(value_node)
            if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
                raise ValueError("CURRENT_VERSION must be a semantic version like 1.2.3")
            return version

    raise ValueError("CURRENT_VERSION was not found in AstraKeys.py")


def version_tuple(version: str) -> tuple[int, int, int]:
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Unsupported version: {version!r}")
    return tuple(int(part) for part in version.split("."))


def next_release_version(version: str) -> str:
    """Increment AstraKeys' decimal version counter with 9-to-0 rollover.

    Examples: 1.4.9 -> 1.5.0, 1.9.9 -> 2.0.0, 2.0.0 -> 2.0.1.
    """
    major, minor, patch = version_tuple(version)

    if patch == 9:
        patch = 0
        if minor == 9:
            minor = 0
            major += 1
        else:
            minor += 1
    else:
        patch += 1

    return f"{major}.{minor}.{patch}"


def changelog_sections(changelog: str) -> list[tuple[str, str]]:
    """Return second-level changelog headings and their contents, in file order."""
    sections: list[tuple[str, str]] = []
    current_heading: str | None = None
    current_lines: list[str] = []

    for line in changelog.splitlines():
        if line.startswith("## "):
            if current_heading is not None:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = line[3:].strip()
            current_lines = []
        elif current_heading is not None:
            current_lines.append(line)

    if current_heading is not None:
        sections.append((current_heading, "\n".join(current_lines).strip()))
    return sections


def prepare_changelog_for_release(changelog: str, version: str) -> str:
    """Move all Unreleased notes into a versioned release section."""
    version_tuple(version)
    sections = changelog_sections(changelog)
    if any(heading.strip().lstrip("vV") == version for heading, _ in sections):
        raise ValueError(f"CHANGELOG.md already has a section for version {version}")

    heading_pattern = re.compile(r"(?m)^##\\s+([^\\r\\n]+)\\s*$")
    matches = list(heading_pattern.finditer(changelog))
    unreleased = [
        match
        for match in matches
        if match.group(1).strip().casefold().startswith("unreleased")
    ]
    if len(unreleased) > 1:
        raise ValueError("CHANGELOG.md has more than one Unreleased section")

    release_note = (
        "- Include the native Android companion as one APK alongside the "
        "Windows Full and Lite builds in this release."
    )
    if unreleased:
        current = unreleased[0]
        next_heading = next(
            (match for match in matches if match.start() > current.start()),
            None,
        )
        body_end = next_heading.start() if next_heading else len(changelog)
        existing_notes = changelog[current.end():body_end].strip()
        section_body = (
            f"{existing_notes}\\n\\n{release_note}"
            if existing_notes
            else release_note
        )
        tail = changelog[body_end:].lstrip("\\r\\n")
        prefix = changelog[:current.start()]
        result = f"{prefix}## {version}\\n\\n{section_body}\\n"
        if tail:
            result += f"\\n{tail}"
        return result.rstrip() + "\\n"

    title = re.search(r"(?m)^# Changelog\\s*$", changelog)
    if not title:
        raise ValueError("CHANGELOG.md is missing its '# Changelog' heading")
    section = f"\\n\\n## {version}\\n\\n{release_note}\\n"
    return changelog[:title.end()] + section + changelog[title.end():].lstrip("\\r\\n")


def render_changelog_for_readme(changelog: str, version: str) -> str:
    sections = changelog_sections(changelog)
    unreleased = next(
        (
            body
            for heading, body in sections
            if heading.casefold().startswith("unreleased")
        ),
        "",
    )
    release = next(
        (
            body
            for heading, body in sections
            if heading.strip().lstrip("vV") == version
        ),
        None,
    )
    if release is None:
        raise ValueError(f"CHANGELOG.md has no section for current version {version}")

    rendered = [
        (
            f'<p><strong>Current version: <code>v{version}</code></strong> · '
            '<a href="CHANGELOG.md">Full changelog</a></p>'
        )
    ]
    if unreleased:
        rendered.extend(["", "### 🚧 Unreleased", "", unreleased])
    rendered.extend(["", f"### v{version}", "", release])
    return "\n".join(rendered).strip()


def replace_generated_block(
    document: str,
    start_marker: str,
    end_marker: str,
    replacement: str,
) -> str:
    if document.count(start_marker) != 1 or document.count(end_marker) != 1:
        raise ValueError(f"Expected exactly one generated block: {start_marker}")
    start = document.index(start_marker) + len(start_marker)
    end = document.index(end_marker)
    if end < start:
        raise ValueError(f"Generated block markers are in the wrong order: {start_marker}")
    return document[:start] + "\n" + replacement.strip() + "\n" + document[end:]


def render_readme(readme: str, version: str, changelog: str) -> str:
    version_badge = (
        f'<img src="https://img.shields.io/badge/version-v{version}-d4af37?'
        'style=flat-square&labelColor=0a0a0a" '
        f'alt="Version v{version}">'
    )
    readme = replace_generated_block(
        readme, VERSION_START, VERSION_END, version_badge
    )
    readme = replace_generated_block(
        readme,
        CHANGELOG_START,
        CHANGELOG_END,
        render_changelog_for_readme(changelog, version),
    )
    return readme


def render_windows_version_info(version: str) -> str:
    major, minor, patch = version_tuple(version)
    version_numbers = f"({major}, {minor}, {patch}, 0)"
    return f'''# UTF-8 version resource generated from AstraKeys.py
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={version_numbers},
    prodvers={version_numbers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        "040904B0",
        [
          StringStruct("CompanyName", "AstraKeys"),
          StringStruct("FileDescription", "AstraKeys desktop piano player"),
          StringStruct("FileVersion", "{version}"),
          StringStruct("InternalName", "AstraKeys"),
          StringStruct("OriginalFilename", "AstraKeys.exe"),
          StringStruct("ProductName", "AstraKeys"),
          StringStruct("ProductVersion", "{version}")
        ]
      )
    ]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])])
  ]
)
'''

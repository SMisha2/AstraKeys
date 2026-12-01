"""Build, stamp and smoke-test the portable Windows executable."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from release_metadata import read_app_version, render_windows_version_info

ROOT = Path(__file__).resolve().parents[1]
APP_FILE = ROOT / "AstraKeys.py"
ICON_FILE = ROOT / "assets" / "icon.ico"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build" / "pyinstaller"
SPEC_DIR = ROOT / "build" / "spec"
VERSION_INFO_FILE = ROOT / "build" / "AstraKeys-version-info.txt"
EXE_FILE = DIST_DIR / "AstraKeys.exe"
BUILD_INFO_FILE = DIST_DIR / "AstraKeys-build.json"
CHECKSUM_FILE = DIST_DIR / "AstraKeys.exe.sha256"
EXPECTED_PYINSTALLER = "6.22.3"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run() -> None:
    if sys.platform != "win32":
        raise SystemExit(
            "A Windows executable must be built on Windows. "
            "Run this script on Windows or use the GitHub Actions build workflow."
        )

    version = read_app_version(APP_FILE)
    tag_name = os.environ.get("GITHUB_REF_NAME", "")
    if tag_name.startswith("v") and tag_name[1:] != version:
        raise SystemExit(
            f"Release tag {tag_name!r} does not match CURRENT_VERSION {version!r}."
        )

    try:
        pyinstaller_version = importlib.metadata.version("pyinstaller")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit("PyInstaller is missing. Install requirements-build.txt.") from exc
    if pyinstaller_version != EXPECTED_PYINSTALLER:
        raise SystemExit(
            f"Expected PyInstaller {EXPECTED_PYINSTALLER}, got {pyinstaller_version}."
        )

    if not APP_FILE.is_file():
        raise SystemExit(f"Application entry point not found: {APP_FILE}")
    if not ICON_FILE.is_file():
        raise SystemExit(f"Application icon not found: {ICON_FILE}")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    SPEC_DIR.mkdir(parents=True, exist_ok=True)
    VERSION_INFO_FILE.parent.mkdir(parents=True, exist_ok=True)
    VERSION_INFO_FILE.write_text(
        render_windows_version_info(version), encoding="utf-8", newline="\n"
    )

    # Remove a previous build first so an old EXE can never pass the post-build checks.
    for stale_file in (EXE_FILE, BUILD_INFO_FILE, CHECKSUM_FILE):
        stale_file.unlink(missing_ok=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "AstraKeys",
        "--icon",
        str(ICON_FILE),
        "--version-file",
        str(VERSION_INFO_FILE),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(SPEC_DIR),
        "--hidden-import",
        "pynput.keyboard._win32",
        "--hidden-import",
        "pynput.mouse._win32",
        "--hidden-import",
        "mido.backends.rtmidi",
        "--hidden-import",
        "rtmidi",
        "--hidden-import",
        "win32gui",
        "--hidden-import",
        "win32con",
        "--hidden-import",
        "win32api",
        "--hidden-import",
        "win32timezone",
        "--collect-submodules",
        "pynput",
        "--collect-submodules",
        "mido.backends",
        "--collect-all",
        "sounddevice",
        "--collect-all",
        "rtmidi",
        "--collect-data",
        "midiutil",
        str(APP_FILE),
    ]

    print(f"Building AstraKeys v{version} with PyInstaller {pyinstaller_version}...")
    subprocess.run(command, cwd=ROOT, check=True)

    if not EXE_FILE.is_file():
        raise SystemExit("PyInstaller finished without producing dist/AstraKeys.exe.")
    with EXE_FILE.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise SystemExit("The generated file does not have a Windows PE header.")
    size_bytes = EXE_FILE.stat().st_size
    if size_bytes < 1024 * 1024:
        raise SystemExit(f"The generated EXE is suspiciously small ({size_bytes} bytes).")

    report_file = ROOT / "build" / "packaged-self-test.json"
    report_file.unlink(missing_ok=True)
    print("Running the packaged executable self-test...")
    result = subprocess.run(
        [
            str(EXE_FILE),
            "--self-test",
            "--self-test-report",
            str(report_file),
        ],
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    report = {}
    if report_file.is_file():
        try:
            report = json.loads(report_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}
    if result.returncode != 0 or not report.get("ok"):
        details = json.dumps(report, ensure_ascii=False, indent=2)
        raise SystemExit(
            "Packaged EXE self-test failed.\n"
            f"Exit code: {result.returncode}\n{details or 'No self-test report was created.'}"
        )

    digest = sha256_file(EXE_FILE)
    build_info = {
        "application": "AstraKeys",
        "version": version,
        "file": EXE_FILE.name,
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "pyinstaller": pyinstaller_version,
        "size_bytes": size_bytes,
        "sha256": digest,
        "self_test": report,
    }
    BUILD_INFO_FILE.write_text(
        json.dumps(build_info, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    CHECKSUM_FILE.write_text(
        f"{digest}  {EXE_FILE.name}\n", encoding="ascii", newline="\n"
    )

    print(f"Build completed: {EXE_FILE}")
    print(f"Version: {version}")
    print(f"Size: {size_bytes:,} bytes")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    run()

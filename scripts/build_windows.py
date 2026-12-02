"""Build, optionally sign, and smoke-test the portable Windows executable."""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from release_metadata import read_app_version

ROOT = Path(__file__).resolve().parents[1]
APP_FILE = ROOT / "AstraKeys.py"
ICON_FILE = ROOT / "assets" / "icon.ico"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build" / "nuitka"
EXE_FILE = DIST_DIR / "AstraKeys.exe"
BUILD_INFO_FILE = DIST_DIR / "AstraKeys-build.json"
CHECKSUM_FILE = DIST_DIR / "AstraKeys.exe.sha256"
COMPILATION_REPORT = BUILD_DIR / "nuitka-compilation-report.xml"
BUNDLED_CATALOG_FILE = ROOT / "assets" / "bundled_playlist.json.gz"
EXPECTED_NUITKA = "4.4"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_signtool() -> Path:
    candidates: list[Path] = []
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        kits_bin = Path(program_files_x86) / "Windows Kits" / "10" / "bin"
        if kits_bin.is_dir():
            candidates = sorted(
                kits_bin.glob("*/x64/signtool.exe"),
                key=lambda path: path.parent.parent.name,
                reverse=True,
            )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    on_path = shutil.which("signtool.exe") or shutil.which("signtool")
    if on_path:
        return Path(on_path)
    raise SystemExit(
        "A signing certificate was supplied, but signtool.exe was not found. "
        "Install the Windows SDK or remove the signing secrets."
    )


def sign_executable(exe_file: Path) -> bool:
    """Sign only when a trusted PFX certificate is explicitly configured in CI."""
    encoded_certificate = os.environ.get("ASTRAKEYS_SIGNING_PFX_BASE64", "").strip()
    certificate_password = os.environ.get("ASTRAKEYS_SIGNING_PFX_PASSWORD", "")

    if not encoded_certificate and not certificate_password:
        print("Authenticode signing: skipped (no signing certificate configured).")
        return False
    if not encoded_certificate or not certificate_password:
        raise SystemExit(
            "Both ASTRAKEYS_SIGNING_PFX_BASE64 and "
            "ASTRAKEYS_SIGNING_PFX_PASSWORD must be configured."
        )

    try:
        certificate_bytes = base64.b64decode(encoded_certificate, validate=True)
    except ValueError as exc:
        raise SystemExit("The signing certificate secret is not valid base64.") from exc

    certificate_file = BUILD_DIR / "release-signing.pfx"
    certificate_file.write_bytes(certificate_bytes)
    signtool = find_signtool()
    try:
        subprocess.run(
            [
                str(signtool),
                "sign",
                "/fd",
                "SHA256",
                "/tr",
                "http://timestamp.digicert.com",
                "/td",
                "SHA256",
                "/f",
                str(certificate_file),
                "/p",
                certificate_password,
                str(exe_file),
            ],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [str(signtool), "verify", "/pa", "/v", str(exe_file)],
            cwd=ROOT,
            check=True,
        )
    finally:
        certificate_file.unlink(missing_ok=True)

    print("Authenticode signing: verified.")
    return True


def run() -> None:
    if sys.platform != "win32":
        raise SystemExit(
            "A Windows executable must be built on Windows. "
            "Run this script on Windows or use the GitHub Actions workflow."
        )
    if struct.calcsize("P") != 8 or platform.machine().lower() not in {
        "amd64",
        "x86_64",
    }:
        raise SystemExit("The release build requires 64-bit x86 Python on Windows.")

    version = read_app_version(APP_FILE)
    tag_name = os.environ.get("ASTRAKEYS_RELEASE_TAG", "").strip()
    if not tag_name:
        tag_name = os.environ.get("GITHUB_REF_NAME", "")
    if tag_name.startswith("v") and tag_name[1:] != version:
        raise SystemExit(
            f"Release tag {tag_name!r} does not match CURRENT_VERSION {version!r}."
        )

    try:
        nuitka_version = importlib.metadata.version("Nuitka")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit("Nuitka is missing. Install requirements-build.txt.") from exc
    if nuitka_version != EXPECTED_NUITKA:
        raise SystemExit(
            f"Expected Nuitka {EXPECTED_NUITKA}, got {nuitka_version}."
        )

    if not APP_FILE.is_file():
        raise SystemExit(f"Application entry point not found: {APP_FILE}")
    if not ICON_FILE.is_file():
        raise SystemExit(f"Application icon not found: {ICON_FILE}")

    # Start clean so a stale binary can never pass the post-build checks.
    shutil.rmtree(DIST_DIR, ignore_errors=True)
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_playlist_catalog.py")],
        cwd=ROOT,
        check=True,
    )

    command = [
        sys.executable,
        "-m",
        "nuitka",
        "--mode=onefile",
        "--enable-plugin=pyqt6",
        "--msvc=latest",
        "--assume-yes-for-downloads",
        "--windows-console-mode=disable",
        f"--windows-icon-from-ico={ICON_FILE}",
        "--company-name=AstraKeys",
        "--product-name=AstraKeys",
        "--file-description=AstraKeys desktop piano player",
        f"--file-version={version}",
        f"--product-version={version}",
        f"--output-dir={DIST_DIR}",
        f"--report={COMPILATION_REPORT}",
        "--include-package=astrakeys_core",
        "--include-module=astrakeys_converter",
        "--include-package=pynput",
        "--include-module=pynput.keyboard._win32",
        "--include-module=pynput.mouse._win32",
        "--include-package=mido",
        "--include-module=mido.backends.rtmidi",
        "--include-package=midiutil",
        "--include-module=sounddevice",
        "--include-module=rtmidi",
        "--include-module=win32gui",
        "--include-module=win32con",
        "--include-module=win32api",
        "--include-module=win32timezone",
        "--include-package-data=certifi",
        str(APP_FILE),
    ]
    if BUNDLED_CATALOG_FILE.is_file():
        relative_target = BUNDLED_CATALOG_FILE.relative_to(ROOT).as_posix()
        command.append(f"--include-data-files={BUNDLED_CATALOG_FILE}={relative_target}")

    print(f"Building AstraKeys v{version} with Nuitka {nuitka_version}...")
    print("Target: Windows x64, self-contained one-file executable.")
    subprocess.run(command, cwd=ROOT, check=True)

    if not EXE_FILE.is_file():
        raise SystemExit("Nuitka finished without producing dist/AstraKeys.exe.")
    with EXE_FILE.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise SystemExit("The generated file does not have a Windows PE header.")
    if EXE_FILE.stat().st_size < 1024 * 1024:
        raise SystemExit(
            f"The generated EXE is suspiciously small ({EXE_FILE.stat().st_size} bytes)."
        )

    report_file = BUILD_DIR / "packaged-self-test.json"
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
        timeout=240,
        check=False,
    )
    report: dict = {}
    if report_file.is_file():
        try:
            report = json.loads(report_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}
    if result.returncode != 0 or not report.get("ok"):
        details = json.dumps(report, ensure_ascii=False, indent=2)
        raise SystemExit(
            "Packaged EXE self-test failed.\n"
            f"Exit code: {result.returncode}\n"
            f"{details or 'No self-test report was created.'}"
        )

    # Sign before calculating the public checksum and release manifest.
    signed = sign_executable(EXE_FILE)
    size_bytes = EXE_FILE.stat().st_size
    digest = sha256_file(EXE_FILE)
    build_info = {
        "application": "AstraKeys",
        "version": version,
        "file": EXE_FILE.name,
        "target": "windows-x64",
        "architecture": platform.machine(),
        "operating_system": platform.platform(),
        "python_build_runtime": platform.python_version(),
        "compiler": "Nuitka",
        "nuitka_version": nuitka_version,
        "build_mode": "onefile",
        "authenticode_signed": signed,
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
    print(f"Authenticode signed: {signed}")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    run()

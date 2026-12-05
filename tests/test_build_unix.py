from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
_SPEC = importlib.util.spec_from_file_location(
    "astrakeys_build_unix", SCRIPTS_DIR / "build_unix.py"
)
assert _SPEC is not None and _SPEC.loader is not None
build_unix = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_unix)


def test_target_detection_accepts_linux_and_macos():
    assert build_unix.detect_target("linux") == "linux"
    assert build_unix.detect_target("darwin") == "macos"


def test_target_detection_rejects_windows():
    try:
        build_unix.detect_target("win32")
    except SystemExit as exc:
        assert "Linux AppImage and macOS DMG" in str(exc)
    else:
        raise AssertionError("Windows must continue to use build_windows.py")


def test_artifact_names_are_platform_specific():
    assert build_unix.artifact_name("linux", "full") == "AstraKeys-full.AppImage"
    assert build_unix.artifact_name("macos", "lite") == "AstraKeys-lite.dmg"


def test_linux_command_creates_appimage_without_windows_imports(tmp_path):
    installer = tmp_path / "AstraKeys-full.AppImage"
    command = build_unix.build_command(
        "linux", "full", "1.6.0", tmp_path, installer
    )
    joined = "\n".join(command)
    assert "--mode=standalone" in command
    assert "--linux-create-installer" in command
    assert f"--linux-installer-output={installer}" in command
    assert "--enable-plugin=pyqt6" in command
    assert "--include-package=pynput" in command
    assert "--noinclude-dlls=*.dll" in command
    assert "--include-module=pynput.keyboard._win32" not in joined
    assert "--include-module=win32gui" not in joined
    assert "--windows-console-mode=disable" not in joined


def test_macos_command_uses_app_mode_and_creates_dmg(tmp_path):
    installer = tmp_path / "AstraKeys-lite.dmg"
    command = build_unix.build_command(
        "macos", "lite", "1.6.0", tmp_path, installer
    )
    assert "--mode=app" in command
    assert "--mode=standalone" not in command
    assert "--macos-create-app-bundle" not in command
    assert "--macos-create-installer" in command
    assert "--macos-app-macos-min-version=13.0" in command
    assert "--linux-create-installer" not in command
    assert "--nofollow-import-to=PyQt6.QtWebEngineWidgets" in command


def test_full_build_keeps_qt_webengine(tmp_path):
    command = build_unix.build_command(
        "macos", "full", "1.6.0", tmp_path, tmp_path / "AstraKeys-full.dmg"
    )
    assert not any(
        item.startswith("--nofollow-import-to=PyQt6.QtWebEngine")
        for item in command
    )



def test_macos_bundle_discovery_uses_nuitka_product_name(tmp_path):
    app_bundle = tmp_path / "AstraKeys.app"
    app_bundle.mkdir()

    assert build_unix.find_mac_app_bundle(tmp_path, "full") == app_bundle
    assert build_unix.find_mac_app_bundle(tmp_path, "lite") == app_bundle


def test_build_metadata_mode_matches_platform():
    assert build_unix.build_mode("linux") == "standalone"
    assert build_unix.build_mode("macos") == "app"

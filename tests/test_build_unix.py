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


def test_architecture_names_are_normalized():
    assert build_unix.normalize_architecture("AMD64") == "x86_64"
    assert build_unix.normalize_architecture("x86_64") == "x86_64"
    assert build_unix.normalize_architecture("arm64") == "aarch64"
    assert build_unix.normalize_architecture("aarch64") == "aarch64"


def test_unsupported_architecture_is_rejected():
    try:
        build_unix.normalize_architecture("mips")
    except ValueError as exc:
        assert "Unsupported desktop architecture" in str(exc)
    else:
        raise AssertionError("Unsupported architecture must be rejected")


def test_target_names_cover_linux_and_both_macos_architectures():
    assert build_unix.detect_target("linux", "x86_64") == "linux-x86_64"
    assert build_unix.detect_target("linux", "aarch64") == "linux-aarch64"
    assert build_unix.detect_target("darwin", "arm64") == "macos-arm64"
    assert build_unix.detect_target("darwin", "x86_64") == "macos-x86_64"


def test_windows_is_not_accepted_by_the_unix_builder():
    try:
        build_unix.detect_target("win32", "AMD64")
    except ValueError as exc:
        assert "not supported" in str(exc)
    else:
        raise AssertionError("Windows must use the existing Windows build script")


def test_linux_command_uses_native_appimage_and_xorg_backends(tmp_path):
    command = build_unix.build_command(
        "full", "1.6.0", target="linux-x86_64",
        output_dir=tmp_path, build_dir=tmp_path / "build",
    )
    assert "--mode=standalone" in command
    assert "--output-folder-name=AstraKeys-full.dist" in command
    assert "--linux-create-installer" in command
    assert any(arg.startswith("--linux-installer-output=") for arg in command)
    assert "--include-module=pynput.keyboard._xorg" in command
    assert "--include-module=pynput.mouse._xorg" in command
    assert "--unstripped" in command
    assert any(
        arg.replace("\\", "/").endswith("scripts/nuitka-package.config.yml")
        for arg in command
    )
    assert not any("win32" in arg.lower() or "msvc" in arg.lower() for arg in command)
    assert "--output-filename=AstraKeys-full.bin" in command




def test_only_linux_full_build_keeps_system_webengine_library_unstripped(tmp_path):
    linux_full = build_unix.build_command(
        "full", "1.6.0", target="linux-x86_64",
        output_dir=tmp_path, build_dir=tmp_path / "linux-full",
    )
    linux_lite = build_unix.build_command(
        "lite", "1.6.0", target="linux-x86_64",
        output_dir=tmp_path, build_dir=tmp_path / "linux-lite",
    )
    macos_full = build_unix.build_command(
        "full", "1.6.0", target="macos-arm64",
        output_dir=tmp_path, build_dir=tmp_path / "macos-full",
    )

    assert "--unstripped" in linux_full
    assert "--unstripped" not in linux_lite
    assert "--unstripped" not in macos_full


def test_linux_lite_does_not_load_full_webengine_dll_config(tmp_path):
    command = build_unix.build_command(
        "lite", "1.6.0", target="linux-x86_64",
        output_dir=tmp_path, build_dir=tmp_path / "build",
    )
    assert not any(
        "nuitka-package.config.yml" in arg
        for arg in command
    )


def test_macos_command_uses_darwin_backends_without_windows_options(tmp_path):
    command = build_unix.build_command(
        "full", "1.6.0", target="macos-arm64",
        output_dir=tmp_path, build_dir=tmp_path / "build",
    )
    assert "--mode=app" in command
    assert "--output-folder-name=AstraKeys-full.app" in command
    assert "--include-module=pynput.keyboard._darwin" in command
    assert "--include-module=pynput.mouse._darwin" in command
    assert "--linux-create-installer" not in command
    assert not any("win32" in arg.lower() or "msvc" in arg.lower() for arg in command)
    assert "--output-filename=AstraKeys-full" in command


def test_lite_build_excludes_qt_webengine_for_each_unix_target(tmp_path):
    for target in ("linux-x86_64", "macos-arm64"):
        command = build_unix.build_command(
            "lite", "1.6.0", target=target,
            output_dir=tmp_path, build_dir=tmp_path / "build",
        )
        assert "--nofollow-import-to=PyQt6.QtWebEngine" in command
        assert "--nofollow-import-to=PyQt6.QtWebEngineCore" in command
        assert "--nofollow-import-to=PyQt6.QtWebEngineWidgets" in command


def test_unknown_flavor_is_rejected(tmp_path):
    try:
        build_unix.build_command(
            "standard", "1.6.0", target="linux-x86_64",
            output_dir=tmp_path, build_dir=tmp_path / "build",
        )
    except ValueError as exc:
        assert "Unknown build edition" in str(exc)
    else:
        raise AssertionError("Unknown edition must be rejected")


def test_unix_commands_exclude_foreign_windows_dlls(tmp_path):
    for target in ("linux-x86_64", "linux-aarch64", "macos-arm64", "macos-x86_64"):
        command = build_unix.build_command(
            "full", "1.6.0", target=target,
            output_dir=tmp_path, build_dir=tmp_path / "build",
        )
        assert "--noinclude-dlls=*.dll" in command


def test_linux_executable_is_resolved_inside_distribution_folder():
    executable, app_bundle = build_unix._find_executable("full", "linux-x86_64")
    assert executable == build_unix.DIST_DIR / "AstraKeys-full.dist" / "AstraKeys-full.bin"
    assert app_bundle is None


def test_linux_full_build_requires_bundled_minizip_runtime(tmp_path):
    executable = tmp_path / "AstraKeys-full.dist" / "AstraKeys-full.bin"
    executable.parent.mkdir()
    executable.touch()

    try:
        build_unix._verify_linux_full_webengine_dependency(
            executable, "full", "linux-aarch64"
        )
    except SystemExit as exc:
        assert "libminizip.so.1" in str(exc)
    else:
        raise AssertionError("Linux Full must bundle Qt WebEngine's minizip dependency")

    # A copy elsewhere in the bundle does not satisfy Qt WebEngine's loader.
    wrong_location = executable.parent / "other" / "libminizip.so.1"
    wrong_location.parent.mkdir(parents=True)
    wrong_location.touch()
    try:
        build_unix._verify_linux_full_webengine_dependency(
            executable, "full", "linux-aarch64"
        )
    except SystemExit as exc:
        assert "PyQt6/Qt6/lib" in str(exc)
    else:
        raise AssertionError("The minizip library must be beside the bundled Qt libraries")

    qt_library_dir = executable.parent / "PyQt6" / "Qt6" / "lib"
    qt_library_dir.mkdir(parents=True)
    (qt_library_dir / "libminizip.so.1").touch()
    build_unix._verify_linux_full_webengine_dependency(
        executable, "full", "linux-aarch64"
    )


def test_minizip_runtime_is_optional_for_lite_and_macos(tmp_path):
    executable = tmp_path / "AstraKeys.bin"
    executable.touch()
    build_unix._verify_linux_full_webengine_dependency(
        executable, "lite", "linux-x86_64"
    )
    build_unix._verify_linux_full_webengine_dependency(
        executable, "full", "macos-arm64"
    )


def test_appimage_self_test_uses_extract_and_run_before_self_test(tmp_path):
    package = tmp_path / "AstraKeys-full-linux-x86_64.AppImage"
    report = tmp_path / "appimage-self-test.json"
    command = build_unix.packaged_self_test_command(
        package,
        report,
        system="linux",
        xvfb_runner="/usr/bin/xvfb-run",
        appimage=True,
    )
    assert command[:2] == ["/usr/bin/xvfb-run", "-a"]
    assert str(package) in command
    assert "--appimage-extract-and-run" in command
    assert "--self-test" in command
    assert str(report) in command


def test_standard_executable_self_test_does_not_use_appimage_runtime(tmp_path):
    executable = tmp_path / "AstraKeys-full.bin"
    report = tmp_path / "self-test.json"
    command = build_unix.packaged_self_test_command(
        executable, report, system="linux", xvfb_runner="/usr/bin/xvfb-run"
    )
    assert "--appimage-extract-and-run" not in command


def test_packaged_self_test_uses_xvfb_only_on_linux(tmp_path):
    executable = tmp_path / "AstraKeys-full.bin"
    report = tmp_path / "self-test.json"
    linux_command = build_unix.packaged_self_test_command(
        executable, report, system="linux", xvfb_runner="/usr/bin/xvfb-run"
    )
    assert linux_command[:2] == ["/usr/bin/xvfb-run", "-a"]
    assert str(executable) in linux_command

    mac_command = build_unix.packaged_self_test_command(
        executable, report, system="darwin", xvfb_runner="/usr/bin/xvfb-run"
    )
    assert mac_command[0] == str(executable)
    assert "/usr/bin/xvfb-run" not in mac_command

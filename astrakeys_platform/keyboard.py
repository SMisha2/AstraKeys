"""Keyboard I/O adapter boundary for desktop AstraKeys.

The application talks to this small interface rather than importing pynput
throughout the playback engine. Platform-specific implementations can replace
this adapter without changing note scheduling or recording logic.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol


_DEFAULT_KEYBOARD_MODULE = object()


class KeyboardBackend(Protocol):
    """Contract consumed by the playback/input controller."""

    controller: Any | None
    key: Any | None

    @property
    def listener_available(self) -> bool: ...

    def listen(
        self,
        *,
        on_press: Callable[[Any], Any],
        on_release: Callable[[Any], Any],
    ) -> bool: ...


class PynputKeyboardBackend:
    """Thin, optional adapter around pynput.keyboard.

    Controller creation and global-listener availability are tracked
    independently. This matters on desktop platforms where a listener can be
    available while synthetic input is blocked, or vice versa.
    """

    name = "pynput"

    def __init__(
        self,
        *,
        keyboard_module: Any = _DEFAULT_KEYBOARD_MODULE,
    ):
        if keyboard_module is _DEFAULT_KEYBOARD_MODULE:
            try:
                from pynput import keyboard as keyboard_module
            except Exception as exc:  # noqa: BLE001 - platform/display/permission failures vary
                self.import_error: Exception | None = exc
                keyboard_module = None
            else:
                self.import_error = None
        else:
            self.import_error = None

        self.key = None
        self.controller = None
        self._listener_factory = None
        self.controller_error: Exception | None = None

        if keyboard_module is None:
            return

        self.key = getattr(keyboard_module, "Key", None)
        self._listener_factory = getattr(keyboard_module, "Listener", None)
        controller_factory = getattr(keyboard_module, "Controller", None)

        if callable(controller_factory):
            try:
                self.controller = controller_factory()
            except Exception as exc:  # noqa: BLE001 - backend may reject synthetic input
                self.controller_error = exc

    @property
    def controller_available(self) -> bool:
        return self.controller is not None and self.key is not None

    @property
    def listener_available(self) -> bool:
        return self.key is not None and callable(self._listener_factory)

    @property
    def available(self) -> bool:
        return self.controller_available and self.listener_available

    def listen(
        self,
        *,
        on_press: Callable[[Any], Any],
        on_release: Callable[[Any], Any],
    ) -> bool:
        """Run the global listener until it is stopped.

        Returns False when the platform backend is not available. Listener
        startup errors intentionally propagate so the application can log the
        actual platform/permission problem instead of silently hiding it.
        """
        if not self.listener_available:
            return False

        listener = self._listener_factory(
            on_press=on_press,
            on_release=on_release,
        )
        with listener as active_listener:
            active_listener.join()
        return True

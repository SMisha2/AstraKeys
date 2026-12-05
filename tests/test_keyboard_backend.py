from types import SimpleNamespace
from typing import ClassVar

from astrakeys_platform.keyboard import PynputKeyboardBackend


class FakeController:
    def press(self, key):
        return None

    def release(self, key):
        return None


class FakeListener:
    instances: ClassVar[list["FakeListener"]] = []

    def __init__(self, *, on_press, on_release):
        self.on_press = on_press
        self.on_release = on_release
        self.joined = False
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def join(self):
        self.joined = True


class FakeKeyboardModule:
    Key = SimpleNamespace(shift="shift", ctrl_l="ctrl_l")
    Controller = FakeController
    Listener = FakeListener


def test_backend_exposes_controller_and_key_enum():
    backend = PynputKeyboardBackend(keyboard_module=FakeKeyboardModule)

    assert backend.controller_available
    assert backend.listener_available
    assert backend.available
    assert isinstance(backend.controller, FakeController)
    assert backend.key.shift == "shift"


def test_backend_listener_receives_both_callbacks():
    FakeListener.instances.clear()
    backend = PynputKeyboardBackend(keyboard_module=FakeKeyboardModule)
    pressed = []
    released = []
    on_press = pressed.append
    on_release = released.append

    result = backend.listen(
        on_press=on_press,
        on_release=on_release,
    )

    assert result is True
    assert len(FakeListener.instances) == 1
    listener = FakeListener.instances[0]
    assert listener.joined
    assert listener.on_press is on_press
    assert listener.on_release is on_release


def test_backend_can_report_listener_without_controller():
    class ControllerFailure:
        def __init__(self):
            raise RuntimeError("synthetic input unavailable")

    class ListenerModule:
        Key = FakeKeyboardModule.Key
        Controller = ControllerFailure
        Listener = FakeListener

    backend = PynputKeyboardBackend(keyboard_module=ListenerModule)

    assert backend.controller_available is False
    assert backend.listener_available is True
    assert backend.available is False
    assert isinstance(backend.controller_error, RuntimeError)


def test_missing_keyboard_module_is_a_supported_degraded_state():
    backend = PynputKeyboardBackend(keyboard_module=None)

    assert backend.controller_available is False
    assert backend.listener_available is False
    assert backend.available is False
    assert backend.listen(on_press=lambda _key: None, on_release=lambda _key: None) is False


def test_listener_startup_errors_propagate():
    class BrokenListenerModule:
        Key = FakeKeyboardModule.Key
        Controller = FakeController

        @staticmethod
        def Listener(**_callbacks):
            raise PermissionError("global input permission denied")

    backend = PynputKeyboardBackend(keyboard_module=BrokenListenerModule)

    try:
        backend.listen(on_press=lambda _key: None, on_release=lambda _key: None)
    except PermissionError as exc:
        assert "permission denied" in str(exc)
    else:
        raise AssertionError("listener startup error should propagate")

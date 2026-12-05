from astrakeys_platform.midi import MidiOutputService


class FakeMessage:
    def __init__(self, message_type, *, note, velocity):
        self.type = message_type
        self.note = note
        self.velocity = velocity


class FakePort:
    def __init__(self, name):
        self.name = name
        self.messages = []
        self.closed = False

    def send(self, message):
        if self.closed:
            raise RuntimeError("port is closed")
        self.messages.append(message)

    def close(self):
        self.closed = True


class FakeMido:
    Message = FakeMessage

    def __init__(self, names=("Virtual Piano",)):
        self.names = list(names)
        self.ports = []
        self.fail_open = False

    def get_output_names(self):
        return self.names

    def open_output(self, name):
        if self.fail_open:
            raise RuntimeError("device unavailable")
        port = FakePort(name)
        self.ports.append(port)
        return port


def test_midi_service_lists_and_opens_output_ports():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)

    assert service.available
    assert service.list_ports() == ["Virtual Piano"]
    assert service.open_port("Virtual Piano") == (True, None)
    assert service.port is mido.ports[0]
    assert service.port_name == "Virtual Piano"


def test_midi_service_balances_overlapping_note_references():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)

    service.note_on(60)
    service.note_on(60)
    service.note_off(60)

    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60)
    ]

    service.note_off(60)
    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60),
        ("note_off", 60),
    ]


def test_midi_service_all_notes_off_sends_one_release_per_pitch():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    service.open_port("Virtual Piano")
    service.note_on(60)
    service.note_on(64)
    service.note_on(64)

    service.all_notes_off()

    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60),
        ("note_on", 64),
        ("note_off", 60),
        ("note_off", 64),
    ]


def test_midi_service_closes_previous_port_when_switching():
    mido = FakeMido(("Port A", "Port B"))
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Port A") == (True, None)
    first = service.port
    service.note_on(72)

    assert service.open_port("Port B") == (True, None)
    assert first.closed
    assert service.port is mido.ports[1]
    assert service.port_name == "Port B"
    assert first.messages[-1].type == "note_off"


def test_midi_service_reports_missing_backend_and_open_errors():
    missing = MidiOutputService(mido_module=None)
    assert missing.available is False
    assert missing.list_ports() == []
    assert missing.open_port("Virtual Piano") == (False, "mido not installed")

    mido = FakeMido()
    mido.fail_open = True
    service = MidiOutputService(mido_module=mido)
    ok, error = service.open_port("Virtual Piano")
    assert ok is False
    assert error == "device unavailable"
    assert service.port is None
    assert service.port_name == ""

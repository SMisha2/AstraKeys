from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

import AstraKeys


def test_song_notes_editor_emits_updated_text_and_start_offset():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = AstraKeys.SongNotesEditorDialog("q w e")

    emitted = []
    dialog.song_saved.connect(
        lambda content, offset: emitted.append((content, offset))
    )
    dialog.editor.setPlainText("q w e r")
    dialog.selected_note_offset = 4
    dialog.accept = lambda: None

    dialog._save()

    assert emitted == [("q w e r", 4)]
    dialog.deleteLater()
    app.processEvents()



def test_timed_note_editor_lists_notes_not_release_events():
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    song = (
        TIMED_MARKER
        + "q {0ms press} q {250ms release} w {300ms press} w {500ms release}"
    )
    dialog = AstraKeys.SongNotesEditorDialog(song)

    assert dialog.note_list.count() == 2
    assert dialog.note_list.item(0).data(QtCore.Qt.ItemDataRole.UserRole) == len(TIMED_MARKER)
    assert dialog.note_list.item(1).data(QtCore.Qt.ItemDataRole.UserRole) > len(TIMED_MARKER)

    dialog.deleteLater()
    app.processEvents()


def test_timed_note_editor_cursor_maps_to_the_matching_playback_event():
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    song = (
        TIMED_MARKER
        + "q {0ms press} q {250ms release} w {300ms press} w {500ms release}"
    )
    offset = len(TIMED_MARKER) + song[len(TIMED_MARKER):].index("w {300ms press}")

    assert AstraKeys.BotGUI._timed_playback_event_index(song, offset) == 2

    app.processEvents()

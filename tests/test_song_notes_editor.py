from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets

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

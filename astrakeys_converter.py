"""PyQt6 dialog that integrates AstraConv conversion into AstraKeys."""

from __future__ import annotations

import json
import os
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.converter import (
    ConversionOptions,
    ConversionResult,
    convert_notes,
    read_midi,
)
from astrakeys_core.transcription import (
    AUDIO_EXTENSIONS,
    VIDEO_EXTENSIONS,
    available_transcription_backends,
    transcribe_audio,
)
from astrakeys_core.platform_support import app_data_directory

MIDI_EXTENSIONS = {".mid", ".midi", ".kar"}
SUPPORTED_EXTENSIONS = MIDI_EXTENSIONS | AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


def _settings_path() -> Path:
    """Keep converter settings beside the other OS-specific AstraKeys data."""
    return app_data_directory() / "converter_settings.json"


def _load_settings() -> dict:
    try:
        with _settings_path().open("r", encoding="utf-8") as source:
            data = json.load(source)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_settings(data: dict) -> None:
    target = _settings_path()
    temporary = target.with_suffix(target.suffix + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)


class _ConversionWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)
    log = QtCore.pyqtSignal(str)

    def __init__(
        self,
        path: str,
        options: ConversionOptions,
        backend: str,
        device: str,
    ):
        super().__init__()
        self.path = path
        self.options = options
        self.backend = backend
        self.device = device

    @QtCore.pyqtSlot()
    def run(self) -> None:
        try:
            extension = Path(self.path).suffix.lower()
            if extension in MIDI_EXTENSIONS:
                self.log.emit("Читаю MIDI…")
                notes = read_midi(
                    self.path,
                    include_drums=self.options.include_drums,
                    respect_sustain=self.options.respect_sustain,
                )
            elif extension in AUDIO_EXTENSIONS or extension in VIDEO_EXTENSIONS:
                self.log.emit("Запускаю распознавание аудио/видео…")
                notes = transcribe_audio(
                    self.path,
                    self.backend,
                    self.device,
                    log=self.log.emit,
                )
            else:
                raise ValueError(f"Формат файла {extension or '(без расширения)'} не поддерживается.")
            if not notes:
                raise ValueError("В выбранном файле не найдено нот.")
            self.log.emit(f"Получено нот: {len(notes)}. Конвертирую…")
            self.completed.emit(convert_notes(notes, self.options))
        except Exception as exc:  # noqa: BLE001 - prevent a worker exception from killing the GUI process
            self.failed.emit(str(exc))


class ConverterDialog(QtWidgets.QDialog):
    """Full-featured MIDI/audio converter embedded in the AstraKeys app."""

    add_to_player = QtCore.pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AstraKeys · MIDI-конвертер")
        self.setMinimumSize(980, 680)
        self.resize(1120, 760)

        self.settings = _load_settings()
        self.source_path = ""
        self.result: ConversionResult | None = None
        self._thread: QtCore.QThread | None = None
        self._worker: _ConversionWorker | None = None

        self._build_ui()
        self._restore_settings()
        self._update_audio_hint()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        heading = QtWidgets.QLabel("MIDI → Roblox Piano")
        heading.setObjectName("app_title")
        heading.setStyleSheet("font-size: 16pt;")
        root.addWidget(heading)

        description = QtWidgets.QLabel(
            "Преобразуйте MIDI, аудио или видео в нотацию для AstraKeys. "
            "Тайминг всегда сохраняется в педальной сетке с шагом 0,1 мс: "
            "отдельно записываются нажатия и отпускания каждой клавиши."
        )
        description.setWordWrap(True)
        description.setObjectName("status_normal")
        root.addWidget(description)

        file_group = QtWidgets.QGroupBox("Исходный файл")
        file_row = QtWidgets.QHBoxLayout(file_group)
        self.file_label = QtWidgets.QLabel("Файл не выбран")
        self.file_label.setObjectName("status_normal")
        self.file_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        file_row.addWidget(self.file_label, 1)
        self.open_button = QtWidgets.QPushButton("📂 Открыть…")
        self.open_button.clicked.connect(self._open_file)
        file_row.addWidget(self.open_button)
        root.addWidget(file_group)

        content = QtWidgets.QHBoxLayout()
        content.setSpacing(12)

        settings_group = QtWidgets.QGroupBox("Параметры")
        settings_group.setMinimumWidth(310)
        settings_group.setMaximumWidth(360)
        settings_layout = QtWidgets.QFormLayout(settings_group)
        settings_layout.setContentsMargins(12, 16, 12, 12)
        settings_layout.setSpacing(9)

        self.bpm_spin = QtWidgets.QSpinBox()
        self.bpm_spin.setRange(20, 400)
        self.bpm_spin.setSuffix(" BPM")
        settings_layout.addRow("Темп:", self.bpm_spin)

        self.div_spin = QtWidgets.QSpinBox()
        self.div_spin.setRange(1, 16)
        self.div_spin.setSuffix(" / долю")
        settings_layout.addRow("Делений сетки:", self.div_spin)

        self.chord_window_spin = QtWidgets.QSpinBox()
        self.chord_window_spin.setRange(0, 500)
        self.chord_window_spin.setSuffix(" мс")
        settings_layout.addRow("Окно аккорда:", self.chord_window_spin)

        self.max_chord_spin = QtWidgets.QSpinBox()
        self.max_chord_spin.setRange(0, 10)
        self.max_chord_spin.setSpecialValueText("Без лимита")
        settings_layout.addRow("Нот в аккорде:", self.max_chord_spin)

        self.range_combo = QtWidgets.QComboBox()
        self.range_combo.addItem("С Ctrl (полный диапазон)", "ctrl")
        self.range_combo.addItem("Переносить в диапазон", "fold")
        self.range_combo.addItem("Отбрасывать лишние ноты", "drop")
        settings_layout.addRow("Вне диапазона:", self.range_combo)

        self.wrap_spin = QtWidgets.QSpinBox()
        self.wrap_spin.setRange(0, 500)
        self.wrap_spin.setSpecialValueText("Без переноса")
        settings_layout.addRow("Токенов в строке:", self.wrap_spin)

        self.min_velocity_spin = QtWidgets.QSpinBox()
        self.min_velocity_spin.setRange(0, 127)
        settings_layout.addRow("Мин. velocity:", self.min_velocity_spin)

        self.min_duration_spin = QtWidgets.QSpinBox()
        self.min_duration_spin.setRange(0, 5000)
        self.min_duration_spin.setSuffix(" мс")
        settings_layout.addRow("Мин. длительность:", self.min_duration_spin)

        self.rests_check = QtWidgets.QCheckBox("Сохранять длинные паузы символом |")
        settings_layout.addRow("", self.rests_check)

        self.timing_label = QtWidgets.QLabel("Всегда включена · 0,1 мс")
        self.timing_label.setToolTip(
            "Все конвертации используют педальную сетку. "
            "Она отдельно сохраняет нажатия и отпускания и не подгоняет "
            "исходные события под один BPM."
        )
        settings_layout.addRow("Педальная сетка:", self.timing_label)

        # These controls only affect the legacy BPM-quantized mode. Keep the
        # values in settings for backwards compatibility, but do not expose
        # misleading controls when every conversion uses the pedal grid.
        for widget in (
            self.bpm_spin,
            self.div_spin,
            self.chord_window_spin,
            self.max_chord_spin,
        ):
            widget.hide()
            label = settings_layout.labelForField(widget)
            if label is not None:
                label.hide()
        self.rests_check.hide()

        self.drums_check = QtWidgets.QCheckBox("Включать ударные (канал 10)")
        settings_layout.addRow("", self.drums_check)

        self.sustain_check = QtWidgets.QCheckBox(
            "Учитывать MIDI-педаль sustain (CC64)"
        )
        self.sustain_check.setToolTip(
            "Продлевает MIDI-ноты после note_off, пока педаль удерживается"
        )
        settings_layout.addRow("", self.sustain_check)

        audio_group = QtWidgets.QGroupBox("Распознавание аудио / видео")
        audio_layout = QtWidgets.QFormLayout(audio_group)
        self.backend_combo = QtWidgets.QComboBox()
        self.backend_combo.addItem("Авто", "auto")
        self.backend_combo.addItem("Transkun", "transkun")
        self.backend_combo.addItem("ByteDance", "bytedance")
        audio_layout.addRow("Модель:", self.backend_combo)

        self.device_combo = QtWidgets.QComboBox()
        self.device_combo.addItem("Авто", "auto")
        self.device_combo.addItem("CPU", "cpu")
        self.device_combo.addItem("CUDA", "cuda")
        audio_layout.addRow("Устройство:", self.device_combo)
        settings_layout.addRow(audio_group)

        self.audio_hint = QtWidgets.QLabel()
        self.audio_hint.setWordWrap(True)
        self.audio_hint.setObjectName("status_normal")
        settings_layout.addRow(self.audio_hint)

        content.addWidget(settings_group, 0)

        output_group = QtWidgets.QGroupBox("Результат конвертации")
        output_layout = QtWidgets.QVBoxLayout(output_group)
        output_layout.setContentsMargins(12, 16, 12, 12)
        self.result_edit = QtWidgets.QPlainTextEdit()
        self.result_edit.setReadOnly(True)
        self.result_edit.setPlaceholderText(
            "Выберите MIDI-файл и нажмите «Конвертировать»…"
        )
        self.result_edit.setLineWrapMode(
            QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth
        )
        self.result_edit.setStyleSheet(
            "font-family: Consolas, 'Courier New', monospace; font-size: 10pt;"
        )
        output_layout.addWidget(self.result_edit, 1)

        self.stats_label = QtWidgets.QLabel("")
        self.stats_label.setWordWrap(True)
        self.stats_label.setObjectName("status_normal")
        output_layout.addWidget(self.stats_label)

        content.addWidget(output_group, 1)
        root.addLayout(content, 1)

        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("Готов к работе")
        self.status_label.setObjectName("status_accent")
        footer.addWidget(self.status_label, 1)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setMaximumWidth(150)
        self.progress.hide()
        footer.addWidget(self.progress)
        root.addLayout(footer)

        buttons = QtWidgets.QHBoxLayout()
        self.process_button = QtWidgets.QPushButton("⚙ Конвертировать")
        self.process_button.setProperty("role", "primary")
        self.process_button.clicked.connect(self._start_conversion)
        buttons.addWidget(self.process_button)

        self.copy_button = QtWidgets.QPushButton("Копировать")
        self.copy_button.clicked.connect(self._copy_result)
        self.copy_button.setEnabled(False)
        buttons.addWidget(self.copy_button)

        self.save_button = QtWidgets.QPushButton("Сохранить .txt")
        self.save_button.clicked.connect(self._save_result)
        self.save_button.setEnabled(False)
        buttons.addWidget(self.save_button)

        self.send_button = QtWidgets.QPushButton("Добавить в плейлист AstraKeys")
        self.send_button.setProperty("role", "primary")
        self.send_button.clicked.connect(self._send_to_player)
        self.send_button.setEnabled(False)
        buttons.addWidget(self.send_button)

        close_button = QtWidgets.QPushButton("Закрыть")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

    def _restore_settings(self) -> None:
        defaults = {
            "bpm": 120,
            "div": 4,
            "cw_ms": 30,
            "max_chord": 0,
            "range_mode": "ctrl",
            "wrap": 0,
            "rests": False,
            "timing_mode": "pedal_grid",
            "min_vel": 0,
            "min_dur_ms": 0,
            "include_drums": False,
            "respect_sustain": True,
            "backend": "auto",
            "device": "auto",
        }
        defaults.update(self.settings)
        # Every conversion from the application UI must use pedal-grid timing,
        # regardless of settings saved by an older version.
        defaults["timing_mode"] = "pedal_grid"

        self.bpm_spin.setValue(int(defaults["bpm"]))
        self.div_spin.setValue(int(defaults["div"]))
        self.chord_window_spin.setValue(int(defaults["cw_ms"]))
        self.max_chord_spin.setValue(int(defaults["max_chord"]))
        self.wrap_spin.setValue(int(defaults["wrap"]))
        self.min_velocity_spin.setValue(int(defaults["min_vel"]))
        self.min_duration_spin.setValue(int(defaults["min_dur_ms"]))
        self.rests_check.setChecked(bool(defaults["rests"]))
        self.drums_check.setChecked(bool(defaults["include_drums"]))
        self.sustain_check.setChecked(bool(defaults["respect_sustain"]))

        self._set_combo_data(self.range_combo, defaults["range_mode"])
        self._set_combo_data(self.backend_combo, defaults["backend"])
        self._set_combo_data(self.device_combo, defaults["device"])

        self.backend_combo.currentIndexChanged.connect(self._update_audio_hint)

    @staticmethod
    def _set_combo_data(combo: QtWidgets.QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _update_audio_hint(self, *_args) -> None:
        available = available_transcription_backends()
        if available:
            self.audio_hint.setText(
                "Доступно распознавание: " + ", ".join(available) +
                ". Для MP3/WAV/видео также нужен FFmpeg."
            )
        else:
            self.audio_hint.setText(
                "Аудио/видео требует отдельной нейросетевой модели. "
                "Конвертация MIDI доступна сразу, без дополнительных моделей."
            )

    def _open_file(self) -> None:
        filters = (
            "Поддерживаемые файлы (*.mid *.midi *.kar *.mp3 *.wav *.flac "
            "*.m4a *.ogg *.aac *.wma *.mp4 *.mkv *.mov *.webm *.avi *.m4v);;"
            "MIDI (*.mid *.midi *.kar);;Аудио (*.mp3 *.wav *.flac *.m4a *.ogg);;"
            "Видео (*.mp4 *.mkv *.mov *.webm *.avi *.m4v);;Все файлы (*)"
        )
        path, _selected = QtWidgets.QFileDialog.getOpenFileName(
            self, "Открыть файл", "", filters
        )
        if path:
            self._set_source(path)

    def _set_source(self, path: str) -> None:
        self.source_path = str(Path(path).resolve())
        self.file_label.setText(f"📄 {Path(path).name}")
        self.status_label.setText("Файл загружен — можно конвертировать")
        self.result = None
        self.result_edit.clear()
        self.stats_label.clear()
        self.copy_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.send_button.setEnabled(False)

    def _collect_options(self) -> ConversionOptions:
        return ConversionOptions(
            bpm=float(self.bpm_spin.value()),
            subdivisions=int(self.div_spin.value()),
            chord_window_ms=float(self.chord_window_spin.value()),
            max_chord=int(self.max_chord_spin.value()),
            range_mode=str(self.range_combo.currentData()),
            wrap=int(self.wrap_spin.value()),
            rests=self.rests_check.isChecked(),
            timing_mode="pedal_grid",
            min_velocity=int(self.min_velocity_spin.value()),
            min_duration_ms=float(self.min_duration_spin.value()),
            include_drums=self.drums_check.isChecked(),
            respect_sustain=self.sustain_check.isChecked(),
        )

    def _save_preferences(self) -> None:
        self.settings = {
            "bpm": self.bpm_spin.value(),
            "div": self.div_spin.value(),
            "cw_ms": self.chord_window_spin.value(),
            "max_chord": self.max_chord_spin.value(),
            "range_mode": self.range_combo.currentData(),
            "wrap": self.wrap_spin.value(),
            "rests": self.rests_check.isChecked(),
            "timing_mode": "pedal_grid",
            "min_vel": self.min_velocity_spin.value(),
            "min_dur_ms": self.min_duration_spin.value(),
            "include_drums": self.drums_check.isChecked(),
            "respect_sustain": self.sustain_check.isChecked(),
            "backend": self.backend_combo.currentData(),
            "device": self.device_combo.currentData(),
        }
        _save_settings(self.settings)

    def _start_conversion(self) -> None:
        if not self.source_path:
            QtWidgets.QMessageBox.warning(
                self, "Файл не выбран", "Сначала выберите MIDI, аудио или видеофайл."
            )
            return
        if self._thread is not None:
            return

        try:
            options = self._collect_options()
            options.validate()
        except (TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "Проверьте параметры", str(exc))
            return

        self._save_preferences()
        self.result = None
        self.result_edit.setPlainText("Обработка…")
        self.stats_label.clear()
        self.status_label.setText("Обработка…")
        self.progress.show()
        self.process_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.send_button.setEnabled(False)

        self._thread = QtCore.QThread(self)
        self._worker = _ConversionWorker(
            self.source_path,
            options,
            str(self.backend_combo.currentData()),
            str(self.device_combo.currentData()),
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._on_worker_log)
        self._worker.completed.connect(self._on_conversion_complete)
        self._worker.failed.connect(self._on_conversion_failed)
        self._worker.completed.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

    @QtCore.pyqtSlot(str)
    def _on_worker_log(self, message: str) -> None:
        self.status_label.setText(message)

    @QtCore.pyqtSlot(object)
    def _on_conversion_complete(self, result: ConversionResult) -> None:
        self.result = result
        self.result_edit.setPlainText(result.text)
        self.stats_label.setText(result.stats)
        self.status_label.setText("Готово")
        self.copy_button.setEnabled(bool(result.text))
        self.save_button.setEnabled(bool(result.text))
        self.send_button.setEnabled(bool(result.text))

    @QtCore.pyqtSlot(str)
    def _on_conversion_failed(self, message: str) -> None:
        self.result = None
        self.result_edit.setPlainText(f"Ошибка: {message}")
        self.status_label.setText("Ошибка конвертации")
        QtWidgets.QMessageBox.critical(self, "Ошибка конвертации", message)

    @QtCore.pyqtSlot()
    def _on_thread_finished(self) -> None:
        self.progress.hide()
        self.process_button.setEnabled(True)
        self.open_button.setEnabled(True)
        self._thread = None
        self._worker = None

    def _copy_result(self) -> None:
        if self.result and self.result.text:
            QtWidgets.QApplication.clipboard().setText(self.result.text)
            self.status_label.setText("Скопировано в буфер обмена")

    def _save_result(self) -> None:
        if not self.result or not self.result.text:
            return
        default_name = Path(self.source_path).stem + "_roblox.txt"
        path, _selected = QtWidgets.QFileDialog.getSaveFileName(
            self, "Сохранить результат", default_name, "Текст (*.txt);;Все файлы (*)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".txt":
            target = target.with_suffix(".txt")
        try:
            target.write_text(self.result.text, encoding="utf-8")
            self.status_label.setText(f"Сохранено: {target.name}")
        except OSError as exc:
            QtWidgets.QMessageBox.critical(
                self, "Не удалось сохранить файл", str(exc)
            )

    def _send_to_player(self) -> None:
        if not self.result or not self.result.text.strip():
            return
        suggested_name = Path(self.source_path).stem or "MIDI"
        self.add_to_player.emit(self.result.text, suggested_name)
        self.accept()

    def reject(self) -> None:
        if self._thread is not None:
            QtWidgets.QMessageBox.information(
                self,
                "Конвертация выполняется",
                "Дождитесь завершения текущей конвертации перед закрытием окна.",
            )
            return
        self._save_preferences()
        super().reject()

    def closeEvent(self, event) -> None:
        if self._thread is not None:
            QtWidgets.QMessageBox.information(
                self,
                "Конвертация выполняется",
                "Дождитесь завершения текущей конвертации перед закрытием окна.",
            )
            event.ignore()
            return
        self._save_preferences()
        event.accept()

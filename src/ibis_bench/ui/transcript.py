from __future__ import annotations

import xml.etree.ElementTree as ET

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.model import TRANSCRIPT_LIMIT, TranscriptRow


class TranscriptPanel(QWidget):
    send_requested = Signal(str, str, str)

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[TranscriptRow] = []
        self._post_body = ""
        self.method = QComboBox()
        self.method.addItems(["GET", "POST"])
        self.method.currentTextChanged.connect(self._method_changed)
        self.url = QLineEdit()
        self.url.setPlaceholderText("http://ip:puerto/servicio/operación")
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("Cuerpo XML")
        self.body.setFont(QFont("Consolas"))
        self.body.setMaximumHeight(120)
        self.send_button = QPushButton("Enviar")
        self.send_button.clicked.connect(self._send)
        self.validate_box = QCheckBox("Validar con XSD")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Hora", "Dirección", "URL", "HTTP", "Aviso"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setFont(QFont("Consolas"))
        editor = QHBoxLayout()
        editor.addWidget(QLabel("Método"))
        editor.addWidget(self.method)
        editor.addWidget(self.url, 1)
        editor.addWidget(self.send_button)
        editor.addWidget(self.validate_box)
        layout = QVBoxLayout(self)
        layout.addLayout(editor)
        layout.addWidget(self.body)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.viewer, 1)

    def set_request(self, method: str, url: str, body: str, post_body: str = "") -> None:
        self._post_body = post_body or body
        self.method.blockSignals(True)
        self.method.setCurrentText(method.upper())
        self.method.blockSignals(False)
        self.url.setText(url)
        self.body.setPlainText(body)

    def request(self) -> tuple[str, str, str]:
        return self.method.currentText(), self.url.text().strip(), self.body.toPlainText()

    def validate_enabled(self) -> bool:
        return self.validate_box.isChecked()

    def set_validate(self, enabled: bool) -> None:
        self.validate_box.setChecked(enabled)

    def append(self, row: TranscriptRow) -> None:
        self._rows.append(row)
        while len(self._rows) > TRANSCRIPT_LIMIT:
            self._rows.pop(0)
            self.table.removeRow(0)
        index = self.table.rowCount()
        self.table.insertRow(index)
        values = [row.when, row.direction, row.url, row.status, row.notice]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 4 and row.notice:
                item.setToolTip(row.notice)
            self.table.setItem(index, column, item)
        self.table.scrollToBottom()
        self.table.selectRow(index)

    def _method_changed(self, method: str) -> None:
        if method == "POST" and not self.body.toPlainText().strip() and self._post_body:
            self.body.setPlainText(self._post_body)
        if method == "GET":
            self._post_body = self.body.toPlainText()
            self.body.clear()

    def _send(self) -> None:
        method, url, body = self.request()
        self.send_requested.emit(method, url, body)

    def _show_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        index = rows[0].row()
        if 0 <= index < len(self._rows):
            self.viewer.setPlainText(_pretty(self._rows[index].body))


def _pretty(body: str) -> str:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return body
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")

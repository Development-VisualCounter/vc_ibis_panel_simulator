from __future__ import annotations

from datetime import datetime

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ibis_bench.model import TRANSCRIPT_LIMIT
from ibis_bench.sntp import SntpEvent, describe


class SntpLogDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Solicitudes SNTP")
        self.resize(900, 460)
        self._events: list[SntpEvent] = []
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Hora", "Dirección", "IP", "Puerto", "IP local", "Detalle"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self._show_selected)
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setFont(QFont("Consolas"))
        self.viewer.setPlaceholderText("Paquete en hexadecimal")
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.viewer)

    def set_events(self, events: list[SntpEvent]) -> None:
        self._events.clear()
        self.table.setRowCount(0)
        for event in events:
            self.append(event)

    def append(self, event: SntpEvent) -> None:
        self._events.append(event)
        while len(self._events) > TRANSCRIPT_LIMIT:
            self._events.pop(0)
            self.table.removeRow(0)
        row = self.table.rowCount()
        self.table.insertRow(row)
        when = datetime.fromtimestamp(event.when).strftime("%H:%M:%S")
        values = [
            when,
            event.direction,
            event.ip,
            str(event.port),
            event.local_ip,
            describe(event.packet),
        ]
        for column, value in enumerate(values):
            self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.scrollToBottom()

    def _show_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        index = rows[0].row()
        if 0 <= index < len(self._events):
            packet = self._events[index].packet
            self.viewer.setPlainText(packet.hex(" "))

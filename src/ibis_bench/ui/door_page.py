from __future__ import annotations

from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.model import DoorStateRow, Parsed

COLUMNS = ("Puerta", "Apertura", "Operación", "Hora")


class DoorPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.door_edit = QLineEdit("1")
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        form = QFormLayout()
        form.addRow("DoorID", self.door_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(self.error)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        self._rows: dict[str, int] = {}

    def clear(self) -> None:
        self.error.clear()
        self.table.setRowCount(0)
        self._rows.clear()

    def door_ids(self) -> list[str]:
        chunks = self.door_edit.text().replace(";", ",").replace(" ", ",").split(",")
        return [chunk for chunk in (part.strip() for part in chunks) if chunk]

    def apply(self, parsed: Parsed) -> None:
        if parsed.parse_error:
            self.error.setText("sin datos interpretados")
            return
        if parsed.operation_error:
            self.error.setText(parsed.operation_error)
            return
        self.error.clear()
        for row in parsed.door_states:
            self._put(row)
        for row in parsed.counts:
            if row.open_state or row.operation_state:
                self._put(
                    DoorStateRow(row.door_id, row.open_state, row.operation_state, row.timestamp)
                )
        if not parsed.door_states and not parsed.counts and parsed.subscribe_active is None:
            self.error.setText("sin datos interpretados")

    def _put(self, row: DoorStateRow) -> None:
        index = self._rows.get(row.door_id)
        if index is None:
            index = self.table.rowCount()
            self.table.insertRow(index)
            self._rows[row.door_id] = index
            self.table.setItem(index, 0, QTableWidgetItem(row.door_id))
        if row.open_state:
            self.table.setItem(index, 1, QTableWidgetItem(row.open_state))
        if row.operation_state:
            self.table.setItem(index, 2, QTableWidgetItem(row.operation_state))
        if row.timestamp:
            self.table.setItem(index, 3, QTableWidgetItem(row.timestamp))

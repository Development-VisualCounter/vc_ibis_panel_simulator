from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.model import CountRow, Parsed

CLASSES = ("Adult", "Child", "Bike", "WheelChair", "Pram", "Unidentified", "Other")
QUALITIES = ("", "Regular", "Defect", "Sabotage", "Other")
COLUMNS = ("Puerta", "Clase", "Entradas", "Salidas", "Calidad", "Conteo", "Apertura", "Operación", "Hora")


class ApcPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.accepted = QLabel("")
        self.door_edit = QLineEdit("1")
        self.object_class = QComboBox()
        self.object_class.addItems(CLASSES)
        self.in_count = QSpinBox()
        self.in_count.setRange(-1_000_000, 1_000_000)
        self.out_count = QSpinBox()
        self.out_count.setRange(-1_000_000, 1_000_000)
        self.quality = QComboBox()
        self.quality.addItems(QUALITIES)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        form = QFormLayout()
        form.addRow("DoorID", self.door_edit)
        form.addRow("Clase", self.object_class)
        counts = QHBoxLayout()
        counts.addWidget(QLabel("Entradas"))
        counts.addWidget(self.in_count)
        counts.addWidget(QLabel("Salidas"))
        counts.addWidget(self.out_count)
        counts.addWidget(QLabel("Calidad"))
        counts.addWidget(self.quality)
        layout = QVBoxLayout(self)
        layout.addWidget(self.error)
        layout.addWidget(self.accepted)
        layout.addLayout(form)
        layout.addLayout(counts)
        layout.addWidget(self.table, 1)
        self._rows: dict[tuple[str, str], int] = {}

    def clear(self) -> None:
        self.error.clear()
        self.accepted.clear()
        self.table.setRowCount(0)
        self._rows.clear()

    def door_ids(self) -> list[str]:
        return _door_ids(self.door_edit.text())

    def apply(self, parsed: Parsed) -> None:
        if parsed.parse_error:
            self.error.setText("sin datos interpretados")
            return
        if parsed.operation_error:
            self.error.setText(parsed.operation_error)
            return
        self.error.clear()
        if parsed.data_accepted is not None:
            text = "aceptado" if parsed.data_accepted else "rechazado"
            if parsed.error_information:
                text = f"{text}: {parsed.error_information}"
            self.accepted.setText(text)
        for row in parsed.counts:
            self._put_count(row)
        for state in parsed.counting_states:
            self._put_state(state.door_id, state.state)
        if (
            not parsed.counts
            and not parsed.counting_states
            and parsed.data_accepted is None
            and parsed.subscribe_active is None
        ):
            self.error.setText("sin datos interpretados")

    def _put_count(self, row: CountRow) -> None:
        key = (row.door_id, row.object_class)
        index = self._rows.get(key)
        if index is None:
            index = self.table.rowCount()
            self.table.insertRow(index)
            self._rows[key] = index
        values = [
            row.door_id,
            row.object_class,
            _with_error(row.in_count, row.in_error),
            _with_error(row.out_count, row.out_error),
            row.quality,
            self.table.item(index, 5).text() if self.table.item(index, 5) else "",
            row.open_state,
            row.operation_state,
            row.timestamp,
        ]
        for column, value in enumerate(values):
            self.table.setItem(index, column, QTableWidgetItem(value))

    def _put_state(self, door_id: str, state: str) -> None:
        matched = [index for (door, _), index in self._rows.items() if door == door_id]
        if not matched:
            key = (door_id, "")
            index = self.table.rowCount()
            self.table.insertRow(index)
            self._rows[key] = index
            matched = [index]
            self.table.setItem(index, 0, QTableWidgetItem(door_id))
        for index in matched:
            self.table.setItem(index, 5, QTableWidgetItem(state))


def _door_ids(text: str) -> list[str]:
    chunks = text.replace(";", ",").replace(" ", ",").split(",")
    return [chunk for chunk in (part.strip() for part in chunks) if chunk]


def _with_error(value: str, error: str) -> str:
    if error:
        return f"{value} ({error})"
    return value

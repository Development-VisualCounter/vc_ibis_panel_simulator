from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLabel, QVBoxLayout, QWidget

from ibis_bench.model import Parsed


class DevicePage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.name = QLabel("")
        self.manufacturer = QLabel("")
        self.serial = QLabel("")
        self.device_class = QLabel("")
        self.web = QLabel("")
        self.state = QLabel("")
        self.versions = QLabel("")
        self.versions.setWordWrap(True)
        self.errors = QLabel("")
        self.errors.setWordWrap(True)
        self.services = QLabel("")
        self.services.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Nombre", self.name)
        form.addRow("Fabricante", self.manufacturer)
        form.addRow("Serie", self.serial)
        form.addRow("Clase", self.device_class)
        form.addRow("Web", self.web)
        form.addRow("Estado", self.state)
        form.addRow("Versiones", self.versions)
        form.addRow("Errores", self.errors)
        form.addRow("Servicios", self.services)
        layout = QVBoxLayout(self)
        layout.addWidget(self.error)
        layout.addLayout(form)
        layout.addStretch(1)

    def clear(self) -> None:
        for label in (
            self.error,
            self.name,
            self.manufacturer,
            self.serial,
            self.device_class,
            self.web,
            self.state,
            self.versions,
            self.errors,
            self.services,
        ):
            label.clear()

    def apply(self, parsed: Parsed) -> None:
        if parsed.parse_error:
            self.error.setText("sin datos interpretados")
            return
        if parsed.operation_error:
            self.error.setText(parsed.operation_error)
            return
        self.error.clear()
        updated = False
        if parsed.device_name:
            self.name.setText(parsed.device_name)
            updated = True
        if parsed.manufacturer:
            self.manufacturer.setText(parsed.manufacturer)
            updated = True
        if parsed.serial_number:
            self.serial.setText(parsed.serial_number)
            updated = True
        if parsed.device_class:
            self.device_class.setText(parsed.device_class)
            updated = True
        if parsed.web_interface:
            self.web.setText(parsed.web_interface)
            updated = True
        if parsed.device_state:
            self.state.setText(parsed.device_state)
            updated = True
        if parsed.versions:
            self.versions.setText(
                "\n".join(f"{item.data_type}  {item.version_ref}" for item in parsed.versions)
            )
            updated = True
        if parsed.errors:
            self.errors.setText(
                "\n".join(
                    f"{item.message_id}  {item.timestamp}  {item.message_type}  {item.text}"
                    for item in parsed.errors
                )
            )
            updated = True
        if parsed.services:
            self.services.setText(
                "\n".join(
                    f"{item.name}  {item.version}  arranque={item.autostart or '-'}  {item.state}"
                    for item in parsed.services
                )
            )
            updated = True
        if not updated and parsed.subscribe_active is None:
            self.error.setText("sin datos interpretados")

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
)

from ibis_bench.gnss import GnssFix, GnssSettings


def _whole(low: int, high: int, value: float, step: int = 1) -> QSpinBox:
    box = QSpinBox()
    box.setRange(low, high)
    box.setSingleStep(step)
    box.setValue(round(value))
    return box


def _spin(low: float, high: float, decimals: int, value: float, step: float = 1.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(low, high)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(value)
    return box


class GnssDialog(QDialog):
    def __init__(self, settings: GnssSettings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Posición GNSS")
        fix = settings.fix
        self.latitude = _spin(-90.0, 90.0, 5, fix.latitude, 0.0001)
        self.longitude = _spin(-180.0, 180.0, 5, fix.longitude, 0.0001)
        self.speed = _whole(0, 300, fix.speed_kmh)
        self.heading = _whole(0, 359, fix.heading_deg, 5)
        self.heading.setWrapping(True)
        self.satellites = QSpinBox()
        self.satellites.setRange(0, 64)
        self.satellites.setValue(fix.satellites)
        self.interval = _spin(0.1, 60.0, 1, settings.interval_s, 0.5)
        self.group = QLineEdit(settings.group)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(settings.port)
        form = QFormLayout(self)
        form.addRow("Latitud (grados, + norte)", self.latitude)
        form.addRow("Longitud (grados, + este)", self.longitude)
        form.addRow("Velocidad (km/h)", self.speed)
        form.addRow("Rumbo (grados, 0 = norte)", self.heading)
        form.addRow("Satélites", self.satellites)
        form.addRow("Intervalo (s)", self.interval)
        form.addRow("Grupo multicast", self.group)
        form.addRow("Puerto UDP", self.port)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> GnssSettings:
        fix = GnssFix(
            latitude=float(self.latitude.value()),
            longitude=float(self.longitude.value()),
            speed_kmh=float(self.speed.value()),
            heading_deg=float(self.heading.value()),
            satellites=int(self.satellites.value()),
        )
        return GnssSettings(
            fix=fix,
            interval_s=float(self.interval.value()),
            group=self.group.text().strip(),
            port=int(self.port.value()),
        )

"""Ventana de APC_simulator."""

from __future__ import annotations

import queue
import sys
import threading
from pathlib import Path
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from apc_simulator.door_http import ReplyHolder, ReplySettings, prepare_door
from apc_simulator.http_in import Arrival, PortListener
from apc_simulator.publish import DEFAULT_HOSTNAME, DEFAULT_PORT, Publisher, outbound_ip
from apc_simulator.time_sync import SyncResult, TimeBrowser, TimeSighting, sync_once
from ibis_bench.net import list_interfaces


def _stamp(message: str) -> str:
    moment = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S")
    return f"{moment} - {message}"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("APC_simulator")
        self.resize(980, 680)
        self._publisher: Publisher | None = None
        self._browser: TimeBrowser | None = None
        self._target: tuple[str, int] | None = None
        self._interval = 1024
        self._ticks = 0
        self._offset = 0.0
        self._synced = False
        self._busy = False
        self._results: queue.Queue[SyncResult] = queue.Queue()
        self._arrivals: queue.Queue[Arrival] = queue.Queue()
        self._http: PortListener | None = None
        self._reply = ReplyHolder()
        self._closing = False

        self.ip_box = QComboBox()
        self.ip_box.addItem("Automática", "")
        for name, ip in list_interfaces():
            self.ip_box.addItem(f"{name}  {ip}", ip)
        self.hostname = QLineEdit(DEFAULT_HOSTNAME)
        self.publish_box = QCheckBox("Publicar PassengerCountingService")
        self.publish_box.toggled.connect(self._publish_toggled)
        self.sync_box = QCheckBox("Buscar TimeService y sincronizar")
        self.sync_box.toggled.connect(self._sync_toggled)
        self.publish_state = QLabel("sin anuncio")
        self.sync_state = QLabel("sin búsqueda")
        self.clock = QLabel("--:--:--")
        self.clock.setFont(QFont("Consolas", 28))
        self.human = QLabel("sin sincronizar")
        self.interval_label = QLabel("1024 s")
        self.service_label = QLabel("ningún TimeService")
        self.service_label.setWordWrap(True)
        self.door_edit = QLineEdit("1")
        self.class_box = QComboBox()
        self.class_box.addItems(("Adult", "Child", "Bike", "WheelChair", "Pram", "Unidentified", "Other"))
        self.in_spin = QSpinBox()
        self.out_spin = QSpinBox()
        for spin in (self.in_spin, self.out_spin):
            spin.setRange(-1_000_000, 1_000_000)
        self.quality_box = QComboBox()
        self.quality_box.addItems(("Regular", "Defect", "Sabotage", "Other"))
        self.open_box = QComboBox()
        self.open_box.addItems(("SingleDoorOpen", "SingleDoorClosed", "DoorsOpen", "AllDoorsClosed"))
        self.operation_box = QComboBox()
        self.operation_box.addItems(("Normal", "Locked", "EmergencyRelease"))
        self.accepted_box = QCheckBox("Aceptar datos")
        self.accepted_box.setChecked(True)
        self.error_edit = QLineEdit()
        self.error_edit.setPlaceholderText("Texto si se rechaza")
        self.error_edit.setEnabled(False)
        self.core_box = QCheckBox("Leer conteo del núcleo al pedir una puerta")
        for widget in (
            self.door_edit,
            self.class_box,
            self.in_spin,
            self.out_spin,
            self.quality_box,
            self.open_box,
            self.operation_box,
            self.accepted_box,
            self.error_edit,
            self.core_box,
        ):
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(self._store_reply)
            elif isinstance(widget, QCheckBox):
                widget.toggled.connect(self._store_reply)
            elif isinstance(widget, QSpinBox):
                widget.valueChanged.connect(self._store_reply)
            else:
                widget.currentTextChanged.connect(self._store_reply)
        self.accepted_box.toggled.connect(lambda checked: self.error_edit.setEnabled(not checked))
        reply_form = QFormLayout()
        reply_form.addRow("Puerta", self.door_edit)
        reply_form.addRow("Clase", self.class_box)
        counts = QHBoxLayout()
        counts.addWidget(QLabel("Entradas"))
        counts.addWidget(self.in_spin)
        counts.addWidget(QLabel("Salidas"))
        counts.addWidget(self.out_spin)
        reply_form.addRow(counts)
        reply_form.addRow("Calidad", self.quality_box)
        reply_form.addRow("Apertura", self.open_box)
        reply_form.addRow("Operación", self.operation_box)
        reply_form.addRow(self.accepted_box, self.error_edit)
        reply_form.addRow(self.core_box)
        reply_box = QGroupBox("Respuesta del puerto 8080")
        reply_box.setLayout(reply_form)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFont("Consolas"))
        self.log.setPlaceholderText("Registro de anuncio, descubrimiento, SNTP y puerto 8080")

        form = QFormLayout()
        form.addRow("IP de anuncio", self.ip_box)
        form.addRow("Hostname", self.hostname)
        form.addRow("Puerto HTTP", QLabel(str(DEFAULT_PORT)))
        form.addRow(self.publish_box, self.publish_state)
        form.addRow(self.sync_box, self.sync_state)
        form.addRow("Reloj UTC", self.clock)
        form.addRow("Hora aplicada", self.human)
        form.addRow("Intervalo", self.interval_label)
        form.addRow("TimeService", self.service_label)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addLayout(form)
        layout.addWidget(reply_box)
        layout.addWidget(self.log, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("APC_simulator")

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._tick)
        self._clock_timer.start()
        self._event_timer = QTimer(self)
        self._event_timer.setInterval(200)
        self._event_timer.timeout.connect(self._drain)
        self._event_timer.start()
        self._show_clock()
        self._store_reply()
        self._start_http()
        threading.Thread(target=self._prepare_door, daemon=True).start()

    def closeEvent(self, event) -> None:
        self._closing = True
        self._stop_publish()
        self._stop_sync()
        self._stop_http()
        event.accept()

    def _chosen_ip(self) -> str:
        selected = str(self.ip_box.currentData() or "")
        return selected or outbound_ip()

    def _publish_toggled(self, checked: bool) -> None:
        if checked:
            self._start_publish()
        else:
            self._stop_publish()

    def _start_publish(self) -> None:
        if self._publisher is not None:
            return
        ip = self._chosen_ip()
        hostname = self.hostname.text().strip() or DEFAULT_HOSTNAME
        try:
            self._publisher = Publisher(ip, hostname, DEFAULT_PORT)
        except Exception as exc:
            self._publisher = None
            self._reject_publish(f"no se pudo publicar: {exc}")
            return
        self.publish_state.setText(f"{hostname}.local.  {ip}:{DEFAULT_PORT}  version=2.1")
        self._append(f"Publicando PassengerCountingService en {ip}:{DEFAULT_PORT}")
        self.hostname.setEnabled(False)
        self.ip_box.setEnabled(False)

    def _stop_publish(self) -> None:
        publisher = self._publisher
        self._publisher = None
        if publisher is not None:
            try:
                publisher.close()
            except Exception as exc:
                self._append(f"error al retirar el anuncio: {exc}")
            else:
                self._append("Anuncio retirado")
        self.publish_state.setText("sin anuncio")
        if not self._closing:
            self.hostname.setEnabled(True)
            self.ip_box.setEnabled(not self.sync_box.isChecked())

    def _reject_publish(self, message: str) -> None:
        self.publish_box.blockSignals(True)
        self.publish_box.setChecked(False)
        self.publish_box.blockSignals(False)
        self.publish_state.setText(message)
        self._append(message)

    def _sync_toggled(self, checked: bool) -> None:
        if checked:
            self._start_sync()
        else:
            self._stop_sync()

    def _start_sync(self) -> None:
        if self._browser is not None:
            return
        self._ticks = 0
        interface = str(self.ip_box.currentData() or "") or None
        try:
            self._browser = TimeBrowser(interface)
        except Exception as exc:
            self._browser = None
            self.sync_box.blockSignals(True)
            self.sync_box.setChecked(False)
            self.sync_box.blockSignals(False)
            self._append(f"mDNS de tiempo no arranca: {exc}")
            return
        where = interface or "todas las interfaces"
        self.sync_state.setText(f"buscando _ibisip_udp en {where}")
        self._append(f"Buscando TimeService en {where}")
        if self._publisher is None:
            self.ip_box.setEnabled(False)

    def _stop_sync(self) -> None:
        browser = self._browser
        self._browser = None
        self._target = None
        if browser is not None:
            try:
                browser.close()
            except Exception as exc:
                self._append(f"error al parar la búsqueda: {exc}")
            else:
                self._append("Búsqueda de tiempo parada")
        self.sync_state.setText("sin búsqueda")
        if not self._closing and self._publisher is None:
            self.ip_box.setEnabled(True)

    def _tick(self) -> None:
        self._show_clock()
        if self._browser is None:
            return
        self._ticks += 1
        if self._target and self._ticks % self._interval == 0:
            self._request_sync()

    def _show_clock(self) -> None:
        moment = datetime.now(timezone.utc) + timedelta(seconds=self._offset)
        mark = "sincronizado" if self._synced else "reloj del PC"
        self.clock.setText(moment.strftime("%H:%M:%S  %d-%m-%Y"))
        self.statusBar().showMessage(mark)

    def _drain(self) -> None:
        browser = self._browser
        if browser is not None:
            while True:
                try:
                    event = browser.events.get_nowait()
                except queue.Empty:
                    break
                self._on_time_event(event)
        while True:
            try:
                result = self._results.get_nowait()
            except queue.Empty:
                break
            self._on_sync_result(result)
        while True:
            try:
                arrival = self._arrivals.get_nowait()
            except queue.Empty:
                break
            if arrival.port == 90 and not arrival.response:
                self._append(arrival.payload.rstrip())
                continue
            text = f"8080 {arrival.ip}:{arrival.port}\n{arrival.payload.rstrip()}"
            if arrival.response:
                text += f"\n--- respuesta ---\n{arrival.response.rstrip()}"
            if arrival.notes:
                text += "\n" + "\n".join(arrival.notes)
            self._append(text)
            if arrival.applied is not None:
                self._show_reply(arrival.applied)

    def _on_time_event(self, event) -> None:
        if "TimeService" not in event.name:
            return
        if event.kind == "removed":
            self._append(f"Dispositivo eliminado: {event.name}")
            return
        self._append(f"Dispositivo encontrado: {event.name}")
        sighting = event.sighting
        if sighting is None:
            self._append("sin datos del servicio")
            return
        self._show_sighting(sighting)
        if not sighting.sntp_host:
            self._append("TimeService sin IPv4 ni sntp-server")
            return
        self._target = (sighting.sntp_host, sighting.sntp_port)
        self._append(f"SNTP {sighting.sntp_host}:{sighting.sntp_port}")
        self._request_sync()

    def _show_sighting(self, sighting: TimeSighting) -> None:
        txt = "  ".join(f"{key}={value}" for key, value in sighting.txt.items())
        host = sighting.sntp_host or "sin destino"
        self.service_label.setText(f"{sighting.name}  {host}:{sighting.sntp_port}  {txt}")
        self.sync_state.setText(f"{host}:{sighting.sntp_port}")

    def _request_sync(self) -> None:
        if self._busy or self._target is None:
            return
        ip, port = self._target
        interval = self._interval
        self._busy = True

        def work() -> None:
            self._results.put(sync_once(ip, port, interval))

        threading.Thread(target=work, daemon=True).start()

    def _on_sync_result(self, result: SyncResult) -> None:
        self._busy = False
        for line in result.lines:
            self._append(line)
        if not result.ok:
            return
        self._interval = result.interval
        self.interval_label.setText(f"{result.interval} s")
        self.human.setText(result.human)
        if result.offset is not None:
            self._offset = result.offset
            self._synced = True
            self._show_clock()
        if result.peer:
            self.sync_state.setText(f"último {result.peer}, cada {result.interval} s")

    def _prepare_door(self) -> None:
        for note in prepare_door():
            self._arrivals.put(Arrival("127.0.0.1", 90, note))

    def _start_http(self) -> None:
        try:
            self._http = PortListener(
                DEFAULT_PORT,
                self._arrivals,
                save_dir=Path.cwd(),
                settings_of=self._reply.get,
                apply_settings=self._reply.set,
            )
        except OSError as exc:
            self._http = None
            self._append(f"no se pudo abrir el puerto {DEFAULT_PORT}: {exc}")

    def _stop_http(self) -> None:
        listener = self._http
        self._http = None
        if listener is not None:
            listener.close()

    def _settings_from_form(self) -> ReplySettings:
        return ReplySettings(
            door_id=self.door_edit.text().strip() or "1",
            object_class=self.class_box.currentText(),
            entered=self.in_spin.value(),
            left=self.out_spin.value(),
            quality=self.quality_box.currentText(),
            open_state=self.open_box.currentText(),
            operation_state=self.operation_box.currentText(),
            accepted=self.accepted_box.isChecked(),
            error_text=self.error_edit.text().strip(),
            use_core=self.core_box.isChecked(),
        )

    def _store_reply(self, *_args) -> None:
        self._reply.set(self._settings_from_form())

    def _show_reply(self, settings: ReplySettings) -> None:
        widgets = (
            self.door_edit,
            self.class_box,
            self.in_spin,
            self.out_spin,
            self.quality_box,
            self.open_box,
            self.operation_box,
            self.accepted_box,
            self.error_edit,
            self.core_box,
        )
        for widget in widgets:
            widget.blockSignals(True)
        self.door_edit.setText(settings.door_id)
        self._select(self.class_box, settings.object_class)
        self.in_spin.setValue(settings.entered)
        self.out_spin.setValue(settings.left)
        self._select(self.quality_box, settings.quality)
        self._select(self.open_box, settings.open_state)
        self._select(self.operation_box, settings.operation_state)
        self.accepted_box.setChecked(settings.accepted)
        self.error_edit.setText(settings.error_text)
        self.error_edit.setEnabled(not settings.accepted)
        self.core_box.setChecked(settings.use_core)
        for widget in widgets:
            widget.blockSignals(False)
        self._reply.set(settings)

    def _select(self, box: QComboBox, text: str) -> None:
        index = box.findText(text)
        if index < 0 and text:
            box.addItem(text)
            index = box.findText(text)
        if index >= 0:
            box.setCurrentIndex(index)

    def _append(self, message: str) -> None:
        self.log.appendPlainText(_stamp(message))


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("APC_simulator")
    window = MainWindow()
    window.show()
    raise SystemExit(app.exec())

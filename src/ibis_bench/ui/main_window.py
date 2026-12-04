"""Ventana del banco. El núcleo no importa Qt: los hilos dejan eventos en colas."""

from __future__ import annotations

import ctypes
import json
import queue
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, replace
from datetime import datetime

from PySide6.QtCore import Qt, QSettings, QThread, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.cis import CIS_PORT, CisData, CisRequest, CisService, CisStop, current_stop
from ibis_bench.client import exchange
from ibis_bench.discovery import Browser, interfaces_with_services
from ibis_bench.gnss import GnssEmitter, GnssFix, GnssSettings, resolve_dialog, with_position
from ibis_bench.sntp import (
    POLL_COPY,
    SntpAnnouncement,
    SntpEvent,
    SntpServer,
    bind_error,
    outbound_ip,
    port_taken,
    start_windows_time,
    stop_windows_time,
    windows_time_running,
)
from ibis_bench.model import (
    DEFAULT_LISTEN_PORT,
    DEFAULT_SCHEMA_DIR,
    DEFAULT_TIMEOUT_S,
    Callback,
    DiscoveryEvent,
    HttpResult,
    ServiceRecord,
    Subscription,
    TranscriptRow,
)
from ibis_bench.mdns import MdnsEvent, MdnsPublisher
from ibis_bench.net import list_interfaces
from ibis_bench.parse import local_name, parse_document
from ibis_bench.subscribe import SubscriptionServer
from ibis_bench.ui.apc_page import ApcPage
from ibis_bench.ui.cis_page import CisPage
from ibis_bench.ui.device_page import DevicePage
from ibis_bench.ui.discovery_page import DiscoveryPage
from ibis_bench.ui.door_page import DoorPage
from ibis_bench.ui.gnss_dialog import GnssDialog
from ibis_bench.ui.sntp_log import SntpLogDialog
from ibis_bench.ui.transcript import TranscriptPanel
from ibis_bench.xmlops import (
    Operation,
    empty_request,
    operations_for,
    prepare_extra,
    prepare_operation,
    request_root,
    subscription_request,
    unsubscribe_name,
)
from ibis_bench.xsdcheck import service_of_root, validate


@dataclass
class Job:
    method: str
    url: str
    body: str
    timeout: float
    service: str = ""
    subscribe_name: str = ""
    reply_path: str = ""
    client_ip: str = ""
    reply_port: int = 0
    kind: str = "call"


class _Worker(QThread):
    def __init__(self, results: queue.Queue) -> None:
        super().__init__()
        self.jobs: queue.Queue = queue.Queue()
        self.results = results

    def run(self) -> None:
        while True:
            job = self.jobs.get()
            if job is None:
                return
            try:
                result = exchange(job.method, job.url, job.body, job.timeout)
            except Exception as exc:
                result = HttpResult(job.method, job.url, None, "", "", str(exc))
            self.results.put((job, result))

    def submit(self, job: Job) -> None:
        self.jobs.put(job)

    def stop(self) -> None:
        self.jobs.put(None)


class SettingsDialog(QDialog):
    def __init__(self, schema_dir: str, port: int, timeout: float, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ajustes")
        self.schema = QLineEdit(schema_dir)
        browse = QPushButton("Examinar")
        browse.clicked.connect(self._browse)
        schema_row = QHBoxLayout()
        schema_row.addWidget(self.schema, 1)
        schema_row.addWidget(browse)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(port)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0.2, 120.0)
        self.timeout.setDecimals(1)
        self.timeout.setSingleStep(0.5)
        self.timeout.setValue(timeout)
        form = QFormLayout(self)
        form.addRow("Carpeta de esquemas", schema_row)
        form.addRow("Puerto del listener", self.port)
        form.addRow("Timeout HTTP (s)", self.timeout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Carpeta de esquemas", self.schema.text())
        if path:
            self.schema.setText(path)

    def values(self) -> tuple[str, int, float]:
        return self.schema.text().strip(), self.port.value(), float(self.timeout.value())


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Banco IBIS-IP")
        self.resize(1200, 800)
        self._settings = QSettings("ibis-bench", "ibis-bench")
        self._schema_dir = str(self._settings.value("schema_dir", DEFAULT_SCHEMA_DIR))
        self._listen_port = _as_int(self._settings.value("listen_port", DEFAULT_LISTEN_PORT), DEFAULT_LISTEN_PORT)
        self._timeout = _as_float(self._settings.value("timeout", DEFAULT_TIMEOUT_S), DEFAULT_TIMEOUT_S)
        self._record: ServiceRecord | None = None
        self._lost = False
        self._closing = False
        self._browser: Browser | None = None
        self._all_interfaces: list[tuple[str, str]] = []
        self._seen: dict[str, set[str]] = {}
        self._preferred_ip = ""
        self._listener: SubscriptionServer | None = None
        self._listener_error = ""
        self._subscriptions: list[Subscription] = []
        self._callbacks: queue.Queue[Callback] = queue.Queue()
        self._results: queue.Queue = queue.Queue()
        self._sntp_events: queue.Queue[SntpEvent] = queue.Queue()
        self._sntp_log: list[SntpEvent] = []
        self._sntp_server: SntpServer | None = None
        self._sntp_mdns: SntpAnnouncement | None = None
        self._sntp_dialog: SntpLogDialog | None = None
        self._stopped_windows_time = False
        self._sntp_bind_error: OSError | None = None
        self._gnss: GnssEmitter | None = None
        self._gnss_settings = _load_gnss(self._settings)
        self._mdns: MdnsPublisher | None = None
        self._mdns_events: queue.Queue[MdnsEvent] = queue.Queue()
        self._cis: CisService | None = None
        self._cis_events: queue.Queue[CisRequest] = queue.Queue()
        self._cis_data = _load_cis(self._settings)
        self._draft = Job("GET", "", "", self._timeout)
        self._op_buttons: list[QPushButton] = []
        self._sub_buttons: list[QPushButton] = []

        self.discovery = DiscoveryPage()
        self.device_page = DevicePage()
        self.apc_page = ApcPage()
        self.door_page = DoorPage()
        self.cis_page = CisPage(self._cis_data, _as_int(self._settings.value("cis_port", CIS_PORT), CIS_PORT))
        self.placeholder = QLabel("Elige un servicio HTTP del árbol.")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.placeholder.setWordWrap(True)
        self.unknown = QLabel("Este anuncio no tiene ficha. Los botones salen del TXT.")
        self.unknown.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.unknown.setWordWrap(True)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.device_page)
        self.stack.addWidget(self.apc_page)
        self.stack.addWidget(self.door_page)
        self.stack.addWidget(self.unknown)
        self.stack.addWidget(self.cis_page)
        self.heading = QLabel("Sin servicio seleccionado")
        self.heading.setWordWrap(True)
        self.settings_button = QPushButton("Ajustes")
        self.settings_button.clicked.connect(self._edit_settings)
        self._actions = QGridLayout()
        center = QWidget()
        center_layout = QVBoxLayout(center)
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        header.addWidget(self.settings_button)
        center_layout.addLayout(header)
        center_layout.addLayout(self._actions)
        center_layout.addWidget(self.stack, 1)

        self.transcript = TranscriptPanel()
        self.transcript.set_validate(_as_bool(self._settings.value("validate", False)))
        self.transcript.send_requested.connect(self._send_editor)
        self.transcript.send_button.setEnabled(False)

        vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.addWidget(center)
        vertical.addWidget(self.transcript)
        vertical.setStretchFactor(0, 2)
        vertical.setStretchFactor(1, 1)
        # El editor de peticiones y su registro solo sirven para hablar con un equipo:
        # en la página del CIS simulado no se usan y se ocultan.
        self.stack.currentChanged.connect(self._page_changed)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        horizontal.addWidget(self.discovery)
        horizontal.addWidget(vertical)
        horizontal.setStretchFactor(0, 0)
        horizontal.setStretchFactor(1, 1)
        self.setCentralWidget(horizontal)

        self._listener_label = QLabel("listener parado")
        self._subs_label = QLabel("suscripciones: 0")
        self._sntp_label = QLabel("TimeService parado")
        self._gnss_label = QLabel("GNSS parado")
        self._cis_label = QLabel("CIS parado")
        self._error_label = QLabel("")
        status = self.statusBar()
        status.addWidget(self._listener_label)
        status.addWidget(self._subs_label)
        status.addWidget(self._sntp_label)
        status.addWidget(self._gnss_label)
        status.addWidget(self._cis_label)
        status.addPermanentWidget(self._error_label, 1)

        self.discovery.start_requested.connect(self._start_browser)
        self.discovery.stop_requested.connect(self._stop_browser)
        self.discovery.interface_changed.connect(self._interface_changed)
        self.discovery.service_selected.connect(self._service_selected)
        self.discovery.sntp_toggled.connect(self._sntp_toggled)
        self.discovery.sntp_log_requested.connect(self._show_sntp_log)
        self.discovery.set_sntp_poll(_as_int(self._settings.value("sntp_poll", POLL_COPY), POLL_COPY))
        self.discovery.sntp_poll_changed.connect(self._sntp_poll_changed)
        self.discovery.gnss_toggled.connect(self._gnss_toggled)
        self.discovery.gnss_settings_requested.connect(self._edit_gnss)
        self._show_gnss_speed()
        self.discovery.gnss_speed_changed.connect(self._gnss_speed_changed)
        self.discovery.cis_requested.connect(self._show_cis_page)
        self.cis_page.active_toggled.connect(self._cis_toggled)
        self.cis_page.data_changed.connect(self._cis_data_changed)
        self.cis_page.accept_toggled.connect(self._cis_accept_toggled)
        self.cis_page.remove_subscriber_requested.connect(self._cis_remove_subscriber)
        self.cis_page.send_now_requested.connect(self._cis_send_now)

        self._worker = _Worker(self._results)
        self._worker.start()
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._drain)
        self._timer.start()

        self._all_interfaces = list_interfaces()
        self._preferred_ip = str(self._settings.value("interface", "") or "")
        announce = _as_bool(self._settings.value("sntp_pending", False))
        self._settings.setValue("sntp_pending", False)
        if announce:
            QTimer.singleShot(0, lambda: self.discovery.sntp_box.setChecked(True))

    def closeEvent(self, event) -> None:
        self._closing = True
        self._save_settings()
        self._unsubscribe_all()
        self._stop_sntp()
        self._stop_gnss()
        self._stop_cis()
        self._release_publisher(force=True)
        self._stop_browser()
        self._stop_listener()
        self._timer.stop()
        self._worker.stop()
        self._worker.wait(8000)
        event.accept()

    def _edit_settings(self) -> None:
        dialog = SettingsDialog(self._schema_dir, self._listen_port, self._timeout, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._schema_dir, self._listen_port, self._timeout = dialog.values()
        self._save_settings()
        self._restart_listener()

    def _interface_changed(self, ip: str) -> None:
        if self._closing:
            return
        self._restart_listener()
        if self.discovery.sntp_box.isChecked():
            self._restart_sntp()
        if self.discovery.gnss_box.isChecked():
            self._restart_gnss()
        if self._cis is not None:
            self._restart_cis()

    def _start_browser(self) -> None:
        self._stop_browser()
        self.discovery.clear()
        self._seen.clear()
        self._refresh_ip_list()
        try:
            self._browser = Browser([ip for _, ip in self._all_interfaces])
        except Exception as exc:
            self._browser = None
            self.discovery.set_running(False)
            self._set_error(f"el interfaz no admite el socket de mDNS: {exc}")
            return
        self.discovery.set_running(True)

    def _refresh_ip_list(self) -> None:
        previous = self.discovery.current_ip()
        prefer = previous or self._preferred_ip
        self.discovery.set_interfaces(
            interfaces_with_services(self._all_interfaces, self._seen),
            prefer,
        )
        current = self.discovery.current_ip()
        if current != previous or (current and self._listener is None):
            self._restart_listener()
        if current != previous and self.discovery.sntp_box.isChecked():
            self._restart_sntp()
        if current != previous and self.discovery.gnss_box.isChecked():
            self._restart_gnss()
        if current != previous and self._cis is not None:
            self._restart_cis()

    def _stop_browser(self) -> None:
        browser = self._browser
        self._browser = None
        self.discovery.set_running(False)
        if browser is None:
            return
        try:
            browser.close()
        except Exception as exc:
            self._set_error(f"mDNS: {exc}")

    def _restart_listener(self) -> None:
        self._stop_listener()
        ip = self.discovery.current_ip()
        if not ip:
            self._listener_error = "sin interfaz"
            self._refresh_status()
            self._apply_button_state()
            return
        try:
            self._listener = SubscriptionServer(ip, self._listen_port, self._callbacks)
        except OSError as exc:
            self._listener = None
            self._listener_error = f"no se pudo abrir el listener: {exc}"
            self._set_error(self._listener_error)
        else:
            self._listener_error = ""
        self._refresh_status()
        self._apply_button_state()

    def _stop_listener(self) -> None:
        listener = self._listener
        self._listener = None
        if listener is None:
            return
        try:
            listener.close()
        except Exception as exc:
            self._listener_error = str(exc)

    def _service_selected(self, record: object) -> None:
        if not isinstance(record, ServiceRecord):
            return
        self._record = record
        self._lost = False
        self._show_record()

    def _show_record(self) -> None:
        record = self._record
        if record is None:
            return
        where = f"{record.ipv4 or 'sin IPv4'}:{record.port}"
        title = record.service or record.device or record.name
        self.heading.setText(f"{title}   {where}")
        self._rebuild_actions()
        if record.service == "DeviceManagementService":
            self.stack.setCurrentWidget(self.device_page)
        elif record.service == "PassengerCountingService":
            self.stack.setCurrentWidget(self.apc_page)
        elif record.service == "DoorStateService":
            self.stack.setCurrentWidget(self.door_page)
        elif record.service is None:
            self.stack.setCurrentWidget(self.unknown)
        else:
            self.stack.setCurrentWidget(self.placeholder)
        self._apply_button_state()
        if not record.http:
            self._set_error("este anuncio no admite envíos HTTP")

    def _rebuild_actions(self) -> None:
        while self._actions.count():
            item = self._actions.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._op_buttons = []
        self._sub_buttons = []
        record = self._record
        if record is None:
            return
        known: set[str] = set()
        row = 0
        for operation in operations_for(record.service):
            known.add(operation.name.lower())
            button = QPushButton(operation.name)
            button.clicked.connect(lambda _checked=False, op=operation: self._prepare(op, "call"))
            self._actions.addWidget(button, row, 0)
            self._op_buttons.append(button)
            if operation.subscribe and operation.reply_path:
                known.add(operation.subscribe.lower())
                known.add(unsubscribe_name(operation.subscribe).lower())
                subscribe = QPushButton("Suscribir")
                cancel = QPushButton("Cancelar")
                subscribe.clicked.connect(lambda _checked=False, op=operation: self._prepare(op, "subscribe"))
                cancel.clicked.connect(lambda _checked=False, op=operation: self._prepare(op, "unsubscribe"))
                self._actions.addWidget(subscribe, row, 1)
                self._actions.addWidget(cancel, row, 2)
                self._sub_buttons.extend((subscribe, cancel))
            row += 1
        for token in record.operations:
            if token.lower() in known:
                continue
            known.add(token.lower())
            button = QPushButton(token)
            button.clicked.connect(lambda _checked=False, name=token: self._prepare_extra(name))
            self._actions.addWidget(button, row, 0)
            self._op_buttons.append(button)
            row += 1

    def _apply_button_state(self) -> None:
        record = self._record
        enabled = bool(record and record.http and record.ipv4 and not self._lost)
        for button in self._op_buttons:
            button.setEnabled(enabled)
        subscribe_ok = enabled and self._listener is not None
        for button in self._sub_buttons:
            button.setEnabled(subscribe_ok)
        self.transcript.send_button.setEnabled(enabled)

    def _prepare(self, operation: Operation, kind: str) -> None:
        record = self._record
        if record is None or self._lost:
            self._set_error("no hay un servicio seleccionado")
            return
        try:
            prepared = prepare_operation(
                record,
                operation,
                kind=kind,
                client_ip=self.discovery.current_ip(),
                reply_port=self._listener.port if self._listener is not None else self._listen_port,
                door_ids=self._door_ids(),
                object_class=self.apc_page.object_class.currentText(),
                in_count=self.apc_page.in_count.value(),
                out_count=self.apc_page.out_count.value(),
                quality=self.apc_page.quality.currentText(),
            )
        except ValueError as exc:
            self._set_error(str(exc))
            return
        post_body = prepared.body
        if prepared.method == "GET" and record.service:
            post_body = empty_request(request_root(record.service, operation.name))
        self.transcript.set_request(prepared.method, prepared.url, prepared.body, post_body)
        self._draft = Job(
            prepared.method,
            prepared.url,
            prepared.body,
            self._timeout,
            service=record.service or "",
            subscribe_name=prepared.subscribe_name,
            reply_path=prepared.reply_path,
            client_ip=self.discovery.current_ip(),
            reply_port=self._listener.port if self._listener is not None else self._listen_port,
            kind=kind,
        )
        self._error_label.clear()

    def _prepare_extra(self, token: str) -> None:
        record = self._record
        if record is None or self._lost:
            self._set_error("no hay un servicio seleccionado")
            return
        try:
            prepared = prepare_extra(record, token)
        except ValueError as exc:
            self._set_error(str(exc))
            return
        self.transcript.set_request(prepared.method, prepared.url, prepared.body, prepared.body)
        self._draft = Job(
            prepared.method,
            prepared.url,
            prepared.body,
            self._timeout,
            service=record.service or "",
            kind="extra",
        )
        self._error_label.clear()

    def _door_ids(self) -> list[str]:
        record = self._record
        if record is not None and record.service == "DoorStateService":
            return self.door_page.door_ids()
        return self.apc_page.door_ids()

    def _send_editor(self, method: str, url: str, body: str) -> None:
        if self._lost or self._record is None or not self._record.http:
            self._set_error("el servicio no admite envíos HTTP")
            return
        if not url:
            self._set_error("falta la URL")
            return
        draft = self._draft
        kind = draft.kind if url == draft.url else "call"
        if kind in {"subscribe", "unsubscribe"} and self._listener is None:
            self._set_error(self._listener_error or "el listener no está en marcha")
            return
        job = Job(
            method,
            url,
            body,
            self._timeout,
            service=draft.service,
            subscribe_name=draft.subscribe_name if url == draft.url else "",
            reply_path=draft.reply_path if url == draft.url else "",
            client_ip=draft.client_ip,
            reply_port=draft.reply_port,
            kind=kind,
        )
        self._append("Envío", url, "", body, "")
        self._worker.submit(job)

    def _drain(self) -> None:
        if self._closing:
            return
        browser = self._browser
        if browser is not None:
            _drain_queue(browser.events, self._on_discovery)
        _drain_queue(self._callbacks, self._on_callback)
        _drain_queue(self._results, self._on_result)
        _drain_queue(self._sntp_events, self._on_sntp)
        _drain_queue(self._cis_events, self.cis_page.append_request)
        _drain_queue(self._mdns_events, self._on_mdns)
        self.cis_page.set_subscribers(self._cis.subscribers() if self._cis is not None else ())
        self._refresh_cis_label()
        self._refresh_gnss_label()

    def _on_discovery(self, event: DiscoveryEvent) -> None:
        if event.kind == "error":
            return
        if event.kind == "removed" or event.record is None:
            found = self._seen.get(event.local_ip)
            if found is not None:
                found.discard(event.name)
            if any(event.name in names for names in self._seen.values()):
                self._refresh_ip_list()
                return
            self.discovery.remove(event.name)
            self._refresh_ip_list()
            if self._record is not None and self._record.name == event.name and not self._lost:
                self._lost = True
                self.heading.setText(self.heading.text() + "  (desaparecido)")
                self._apply_button_state()
                self._set_error("el servicio desapareció del anuncio")
            return
        self._seen.setdefault(event.local_ip, set()).add(event.name)
        self.discovery.upsert(event.record)
        self._refresh_ip_list()
        if self._record is not None and self._record.name == event.record.name and not self._lost:
            previous = self._record.operations
            self._record = event.record
            if event.record.operations != previous:
                self._rebuild_actions()
                self._apply_button_state()

    def _on_callback(self, callback: Callback) -> None:
        parsed = parse_document(callback.body)
        service = self._callback_service(callback, parsed)
        notice = self._xsd_notice(callback.body, service)
        self._append("Callback", callback.path, "", callback.body, notice)
        self._apply_if_current(parsed, service)

    def _on_result(self, item: tuple[Job, HttpResult]) -> None:
        job, result = item
        status = "" if result.status is None else str(result.status)
        notice = self._xsd_notice(result.body, job.service)
        if result.error:
            notice = f"{result.error} {notice}".strip()
            self._set_error(result.error)
        self._append("Respuesta", result.url, status, result.body, notice)
        parsed = parse_document(result.body) if result.body else parse_document("")
        if result.body:
            self._apply_if_current(parsed, job.service)
        self._track_subscription(job, result, parsed)

    def _track_subscription(self, job: Job, result: HttpResult, parsed) -> None:
        if job.kind == "subscribe" and parsed.subscribe_active is True and job.reply_path:
            fresh = Subscription(
                job.service,
                job.subscribe_name,
                job.url,
                job.client_ip,
                job.reply_port,
                job.reply_path,
            )
            key = (fresh.client_ip, fresh.reply_port, fresh.reply_path)
            self._subscriptions = [
                sub for sub in self._subscriptions if (sub.client_ip, sub.reply_port, sub.reply_path) != key
            ]
            self._subscriptions.append(fresh)
        elif job.kind == "unsubscribe" and result.status is not None and not parsed.operation_error:
            key = (job.client_ip, job.reply_port, job.reply_path)
            self._subscriptions = [
                sub for sub in self._subscriptions if (sub.client_ip, sub.reply_port, sub.reply_path) != key
            ]
        self._refresh_status()

    def _callback_service(self, callback: Callback, parsed) -> str:
        root = _root_local(callback.body)
        guessed = service_of_root(root) if root else None
        if guessed:
            return guessed
        for sub in self._subscriptions:
            if callback.path.rstrip("/") == sub.reply_path.rstrip("/"):
                return sub.service
        if parsed.counts or parsed.counting_states:
            return "PassengerCountingService"
        if parsed.door_states:
            return "DoorStateService"
        if parsed.has_device:
            return "DeviceManagementService"
        return ""

    def _apply_if_current(self, parsed, service: str) -> None:
        record = self._record
        if record is None or self._lost:
            return
        if service and record.service and service != record.service:
            return
        target = service or record.service or ""
        if target == "DeviceManagementService":
            self.device_page.apply(parsed)
        elif target == "PassengerCountingService":
            self.apc_page.apply(parsed)
            if any(row.open_state or row.operation_state for row in parsed.counts):
                self.door_page.apply(parsed)
        elif target == "DoorStateService":
            self.door_page.apply(parsed)
        elif parsed.has_device:
            self.device_page.apply(parsed)
        elif parsed.counts or parsed.counting_states:
            self.apc_page.apply(parsed)
        elif parsed.door_states:
            self.door_page.apply(parsed)

    def _xsd_notice(self, body: str, service: str) -> str:
        if not self.transcript.validate_enabled() or not body.lstrip().startswith("<"):
            return ""
        if not service:
            root = _root_local(body)
            service = service_of_root(root) or ""
        if not service:
            self._set_error("sin esquema para este servicio")
            return ""
        ok, message = validate(self._schema_dir, service, body)
        if ok is None:
            self._set_error(message)
            return ""
        if ok is False:
            return message
        return ""

    def _append(self, direction: str, url: str, status: str, body: str, notice: str) -> None:
        self.transcript.append(
            TranscriptRow(
                when=datetime.now().strftime("%H:%M:%S"),
                direction=direction,
                url=url,
                status=status,
                body=body,
                notice=notice,
            )
        )

    def _unsubscribe_all(self) -> None:
        pending = list(self._subscriptions)
        self._subscriptions.clear()
        for sub in pending:
            try:
                name = unsubscribe_name(sub.subscribe_name)
            except ValueError:
                continue
            url = _swap_operation(sub.url, sub.subscribe_name, name)
            body = subscription_request(
                request_root(sub.service, name),
                sub.client_ip,
                sub.reply_port,
                sub.reply_path,
            )
            try:
                exchange("POST", url, body, self._timeout)
            except Exception:
                continue

    def _sntp_ip(self) -> str:
        chosen = self.discovery.current_ip()
        if chosen:
            return chosen
        for _name, ip in self._all_interfaces:
            if not ip.startswith("169.254."):
                return ip
        return outbound_ip()

    def _sntp_toggled(self, checked: bool) -> None:
        if self._closing:
            return
        if checked:
            self._start_sntp()
        else:
            self._stop_sntp()

    def _restart_sntp(self) -> None:
        self._stop_sntp()
        self._start_sntp()

    def _start_sntp(self) -> None:
        if self._sntp_server is not None:
            return
        ip = self._sntp_ip()
        if not self._open_sntp(ip) and self._sntp_bind_error is not None:
            if not (port_taken(self._sntp_bind_error) and windows_time_running()):
                self._reject_sntp(bind_error(self._sntp_bind_error))
                return
            if not stop_windows_time():
                if self._relaunch_for_sntp():
                    self.close()
                    return
                self._reject_sntp("El servicio Horario de Windows ocupa el puerto UDP 123")
                return
            self._stopped_windows_time = True
            if not self._open_sntp_until_free(ip):
                self._restore_windows_time()
                message = bind_error(self._sntp_bind_error) if self._sntp_bind_error else "no se pudo abrir el puerto UDP 123"
                self._reject_sntp(message)
                return
        if self._sntp_server is None:
            self._reject_sntp("no se pudo abrir el puerto UDP 123")
            return
        try:
            self._sntp_mdns = SntpAnnouncement(ip, self._publisher(ip))
        except Exception as exc:
            self._stop_sntp()
            self._reject_sntp(f"SNTP: {exc}")
            return
        self._sntp_label.setText(f"TimeService {ip}:123")
        if self._stopped_windows_time:
            self._set_error("Horario de Windows detenido para liberar el puerto 123")
        else:
            self._error_label.clear()

    def _sntp_poll_changed(self, poll: int) -> None:
        if self._sntp_server is not None:
            self._sntp_server.poll = poll
        self._save_settings()

    def _open_sntp(self, ip: str) -> bool:
        try:
            self._sntp_server = SntpServer(ip, self._sntp_events, poll=self.discovery.current_sntp_poll())
        except OSError as exc:
            self._sntp_server = None
            self._sntp_bind_error = exc
            return False
        self._sntp_bind_error = None
        return True

    def _open_sntp_until_free(self, ip: str) -> bool:
        deadline = time.monotonic() + 6
        while True:
            if self._open_sntp(ip):
                return True
            if time.monotonic() >= deadline:
                return False
            QApplication.processEvents()
            time.sleep(0.25)

    def _relaunch_for_sntp(self) -> bool:
        answer = QMessageBox.question(
            self,
            "Anunciar TimeService",
            "El servicio Horario de Windows ocupa el puerto UDP 123.\n"
            "Para anunciar SNTP hay que detenerlo, y eso pide permisos de administrador.\n\n"
            "¿Reiniciar el banco como administrador?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._settings.setValue("sntp_pending", True)
        self._settings.sync()
        result = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            subprocess.list2cmdline(sys.argv),
            None,
            1,
        )
        if int(result) > 32:
            return True
        self._settings.setValue("sntp_pending", False)
        self._set_error("no se concedieron permisos de administrador")
        return False

    def _restore_windows_time(self) -> None:
        if not self._stopped_windows_time:
            return
        start_windows_time()
        self._stopped_windows_time = False

    def _stop_sntp(self) -> None:
        announcement = self._sntp_mdns
        server = self._sntp_server
        self._sntp_mdns = None
        self._sntp_server = None
        if announcement is not None:
            try:
                announcement.close()
            except Exception as exc:
                self._set_error(f"SNTP: {exc}")
        if server is not None:
            server.close()
        self._restore_windows_time()
        self._release_publisher()
        if hasattr(self, "_sntp_label"):
            self._sntp_label.setText("TimeService parado")

    def _publisher(self, ip: str) -> MdnsPublisher:
        """Un único Zeroconf por IP para TimeService y CIS, que se vigila y se rehace solo."""
        publisher = self._mdns
        if publisher is not None and publisher.ip != ip:
            self._release_publisher(force=True)
            publisher = None
        if publisher is None:
            publisher = MdnsPublisher(ip, self._mdns_events)
            self._mdns = publisher
        return publisher

    def _release_publisher(self, force: bool = False) -> None:
        publisher = getattr(self, "_mdns", None)
        if publisher is None or (publisher.services() and not force):
            return
        self._mdns = None
        try:
            publisher.close()
        except Exception as exc:
            self._set_error(f"mDNS: {exc}")

    def _on_mdns(self, event: MdnsEvent) -> None:
        when = datetime.fromtimestamp(event.when).strftime("%H:%M:%S")
        self._set_error(f"{when} {event.text}")
        self._append("mDNS", event.ip, "", event.text, "")

    def _reject_sntp(self, message: str) -> None:
        self.discovery.sntp_box.blockSignals(True)
        self.discovery.sntp_box.setChecked(False)
        self.discovery.sntp_box.blockSignals(False)
        self._set_error(message)

    def _show_sntp_log(self) -> None:
        if self._sntp_dialog is None:
            self._sntp_dialog = SntpLogDialog(self)
        self._sntp_dialog.set_events(self._sntp_log)
        self._sntp_dialog.show()
        self._sntp_dialog.raise_()
        self._sntp_dialog.activateWindow()

    def _on_sntp(self, event: SntpEvent) -> None:
        self._sntp_log.append(event)
        if len(self._sntp_log) > 2000:
            del self._sntp_log[:-2000]
        if self._sntp_dialog is not None and self._sntp_dialog.isVisible():
            self._sntp_dialog.append(event)

    def _gnss_toggled(self, checked: bool) -> None:
        if self._closing:
            return
        if checked:
            self._start_gnss()
        else:
            self._stop_gnss()

    def _edit_gnss(self) -> None:
        # Con la emisión en marcha, el diálogo enseña la posición actual, no la de partida.
        current = self._gnss_settings
        if self._gnss is not None:
            current = with_position(current, self._gnss.position())
        dialog = GnssDialog(current, self)
        shown = dialog.values()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        live = self._gnss.position() if self._gnss is not None else None
        chosen, restart = resolve_dialog(shown, dialog.values(), live)
        if self._gnss is not None and restart:
            self._stop_gnss()
        self._gnss_settings = chosen
        self._save_settings()
        self._show_gnss_speed()
        if self.discovery.gnss_box.isChecked() and (restart or self._gnss is None):
            self._start_gnss()

    def _show_gnss_speed(self) -> None:
        box = self.discovery.gnss_speed
        box.blockSignals(True)
        box.setValue(round(self._gnss_settings.fix.speed_kmh))
        box.blockSignals(False)

    def _gnss_speed_changed(self, speed: int) -> None:
        settings = self._gnss_settings
        self._gnss_settings = replace(settings, fix=replace(settings.fix, speed_kmh=float(speed)))
        self._save_settings()
        if self._gnss is not None:
            self._gnss.set_speed(float(speed))
            self._refresh_gnss_label()

    def _restart_gnss(self) -> None:
        self._stop_gnss()
        self._start_gnss()

    def _start_gnss(self) -> None:
        if self._gnss is not None:
            return
        ip = self._sntp_ip()
        try:
            self._gnss = GnssEmitter(ip, self._gnss_settings)
        except OSError as exc:
            self._gnss = None
            self.discovery.gnss_box.blockSignals(True)
            self.discovery.gnss_box.setChecked(False)
            self.discovery.gnss_box.blockSignals(False)
            self._set_error(f"GNSS: no se pudo emitir por {ip}: {exc}")
            return
        self._refresh_gnss_label()

    def _stop_gnss(self) -> None:
        emitter = self._gnss
        self._gnss = None
        if emitter is not None:
            emitter.close()
            # La siguiente emisión, y el diálogo, siguen desde la última posición emitida.
            self._gnss_settings = with_position(self._gnss_settings, emitter.position())
            self._save_settings()
        if hasattr(self, "_gnss_label"):
            self._gnss_label.setText("GNSS parado")

    def _refresh_gnss_label(self) -> None:
        emitter = self._gnss
        if emitter is None:
            return
        fix, sent, error = emitter.status()
        settings = emitter.settings
        ns = "N" if fix.latitude >= 0 else "S"
        ew = "E" if fix.longitude >= 0 else "W"
        text = (
            f"GNSS {emitter.interface_ip} → {settings.group}:{settings.port}  "
            f"{abs(fix.latitude):.5f} {ns} {abs(fix.longitude):.5f} {ew}  "
            f"{fix.speed_kmh:g} km/h  #{sent}"
        )
        if error:
            text += f"  error: {error}"
        self._gnss_label.setText(text)

    def _page_changed(self, _index: int) -> None:
        self.transcript.setVisible(self.stack.currentWidget() is not self.cis_page)

    def _show_cis_page(self) -> None:
        self.discovery.tree.clearSelection()
        self._record = None
        self._rebuild_actions()
        self._apply_button_state()
        self.heading.setText("CustomerInformationService simulado (VDV 301-2-3)")
        self.stack.setCurrentWidget(self.cis_page)

    def _cis_toggled(self, checked: bool) -> None:
        if self._closing:
            return
        if checked:
            self._start_cis()
        else:
            self._stop_cis()

    def _restart_cis(self) -> None:
        self._stop_cis()
        self._start_cis()

    def _start_cis(self) -> None:
        if self._cis is not None:
            return
        ip = self._sntp_ip()
        port = self.cis_page.port.value()
        service = CisService(
            ip, port, self._cis_data, self._cis_events, self.cis_page.accept_box.isChecked(), self._publisher(ip)
        )
        try:
            service.start()
        except Exception as exc:
            self._release_publisher()
            self.cis_page.set_active(False)
            self.cis_page.set_state(f"CIS parado: no se pudo abrir {ip}:{port}: {exc}")
            self._set_error(f"CIS: no se pudo abrir {ip}:{port}: {exc}")
            return
        self._cis = service
        self.cis_page.set_active(True)
        self._settings.setValue("cis_port", port)
        url = f"http://{ip}:{port}/CustomerInformationService/GetAllData"
        self.cis_page.set_state(f"Anunciado CustomerInformationService._ibisip_http._tcp en {ip}:{port}   {url}")
        self._refresh_cis_label()

    def _stop_cis(self) -> None:
        service = self._cis
        self._cis = None
        if service is not None:
            try:
                service.close()
            except Exception as exc:
                self._set_error(f"CIS: {exc}")
        self._release_publisher()
        if hasattr(self, "cis_page"):
            self.cis_page.set_active(False)
            self.cis_page.set_state("CIS parado")
        if hasattr(self, "_cis_label"):
            self._cis_label.setText("CIS parado")

    def _cis_data_changed(self, data: object) -> None:
        if not isinstance(data, CisData):
            return
        self._cis_data = data
        self._save_settings()
        if self._cis is not None:
            self._cis.set_data(data)
        self._refresh_cis_label()

    def _refresh_cis_label(self) -> None:
        service = self._cis
        if service is None:
            return
        stop = current_stop(self._cis_data)
        where = f"{self._cis_data.current_index} {stop.ref}" if stop else "sin parada"
        text = f"CIS {service.ip}:{service.port}  parada {where}  suscriptores {len(service.subscribers())}"
        if self._cis_label.text() != text:
            self._cis_label.setText(text)

    def _cis_accept_toggled(self, accept: bool) -> None:
        if self._cis is not None:
            self._cis.set_accept_subscriptions(accept)

    def _cis_remove_subscriber(self, key: object) -> None:
        if self._cis is not None and isinstance(key, tuple):
            self._cis.remove(key)

    def _cis_send_now(self, key: object) -> None:
        if self._cis is None:
            self._set_error("CIS parado: no hay a quién enviar")
            return
        self._cis.notify(key if isinstance(key, tuple) else None)

    def _refresh_status(self) -> None:
        if self._listener is None:
            self._listener_label.setText(self._listener_error or "listener parado")
        else:
            self._listener_label.setText(f"{self.discovery.current_ip()}:{self._listener.port}")
        self._subs_label.setText(f"suscripciones: {len(self._subscriptions)}")

    def _set_error(self, message: str) -> None:
        self._error_label.setText(message)

    def _save_settings(self) -> None:
        self._settings.setValue("interface", self.discovery.current_ip())
        self._settings.setValue("schema_dir", self._schema_dir)
        self._settings.setValue("listen_port", self._listen_port)
        self._settings.setValue("timeout", self._timeout)
        self._settings.setValue("validate", self.transcript.validate_enabled())
        self._settings.setValue("sntp_poll", self.discovery.current_sntp_poll())
        gnss = self._gnss_settings
        self._settings.setValue("gnss_lat", gnss.fix.latitude)
        self._settings.setValue("gnss_lon", gnss.fix.longitude)
        self._settings.setValue("gnss_speed", gnss.fix.speed_kmh)
        self._settings.setValue("gnss_heading", gnss.fix.heading_deg)
        self._settings.setValue("gnss_satellites", gnss.fix.satellites)
        self._settings.setValue("gnss_interval", gnss.interval_s)
        self._settings.setValue("gnss_group", gnss.group)
        self._settings.setValue("gnss_port", gnss.port)
        self._settings.setValue("cis_data", json.dumps(asdict(self._cis_data), ensure_ascii=False))
        self._settings.setValue("cis_port", self.cis_page.port.value())


def _drain_queue(events: queue.Queue, handler, limit: int = 40) -> None:
    for _ in range(limit):
        try:
            item = events.get_nowait()
        except queue.Empty:
            return
        handler(item)


def _root_local(xml: str) -> str:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    return local_name(root.tag)


def _swap_operation(url: str, subscribe_name: str, unsubscribe: str) -> str:
    suffix = "/" + subscribe_name
    if url.endswith(suffix):
        return url[: -len(subscribe_name)] + unsubscribe
    return url.replace(subscribe_name, unsubscribe, 1)


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _load_gnss(settings: QSettings) -> GnssSettings:
    default = GnssSettings()
    fix = GnssFix(
        latitude=_as_float(settings.value("gnss_lat", default.fix.latitude), default.fix.latitude),
        longitude=_as_float(settings.value("gnss_lon", default.fix.longitude), default.fix.longitude),
        speed_kmh=_as_float(settings.value("gnss_speed", default.fix.speed_kmh), default.fix.speed_kmh),
        heading_deg=_as_float(settings.value("gnss_heading", default.fix.heading_deg), default.fix.heading_deg),
        satellites=_as_int(settings.value("gnss_satellites", default.fix.satellites), default.fix.satellites),
    )
    return GnssSettings(
        fix=fix,
        interval_s=_as_float(settings.value("gnss_interval", default.interval_s), default.interval_s),
        group=str(settings.value("gnss_group", default.group) or default.group),
        port=_as_int(settings.value("gnss_port", default.port), default.port),
    )


def _load_cis(settings: QSettings) -> CisData:
    raw = settings.value("cis_data", "")
    if not raw:
        return CisData()
    try:
        values = json.loads(str(raw))
        stops = tuple(
            CisStop(
                str(s["ref"]),
                str(s["name"]),
                int(s["minutes"]),
                str(s.get("alt_name", "")),
                str(s.get("platform", "")),
                str(s.get("fare_zone", "")),
                int(s.get("distance_m", 0) or 0),
                str(s.get("connection", "")),
            )
            for s in values.pop("stops", [])
        )
        known = set(CisData.__dataclass_fields__)
        data = CisData(**{key: value for key, value in values.items() if key in known})
        return replace(data, stops=stops or data.stops)
    except (ValueError, TypeError, KeyError):
        return CisData()


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "yes"}


def main() -> None:
    app = QApplication(sys.argv)
    app.setOrganizationName("ibis-bench")
    app.setApplicationName("ibis-bench")
    window = MainWindow()
    window.show()
    raise SystemExit(app.exec())

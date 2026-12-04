"""Página del CustomerInformationService simulado."""

from __future__ import annotations

import re
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.cis import (
    CIS_PORT,
    DOOR_STATES,
    EXIT_SIDES,
    NAPLES_LINE_1,
    PT_SUBMODES,
    ROUTE_DEVIATIONS,
    TRIP_STATES,
    VEHICLE_MODES,
    CisData,
    CisRequest,
    CisStop,
    CisSubscriber,
    current_stop,
)

REQUEST_LIMIT = 500
STOP_COLUMNS = [
    "StopRef",
    "Nombre",
    "Minutos",
    "Nombre alternativo",
    "Andén",
    "Zona (FareZone)",
    "Distancia al siguiente (m)",
    "Transbordo (línea destino)",
]
_CURRENT = QBrush(QColor(255, 236, 160))


def token(text: str, fallback: str) -> str:
    """Las referencias de IBIS-IP son NMTOKEN: sin espacios."""
    cleaned = re.sub(r"\s+", "_", text.strip())
    return cleaned or fallback


class CisPage(QWidget):
    active_toggled = Signal(bool)
    data_changed = Signal(object)
    accept_toggled = Signal(bool)
    remove_subscriber_requested = Signal(object)
    send_now_requested = Signal(object)

    def __init__(self, data: CisData, port: int = CIS_PORT) -> None:
        super().__init__()
        self._loading = False
        self._requests = 0

        self.active_box = QCheckBox("Anunciar y servir CustomerInformationService")
        self.active_box.toggled.connect(self.active_toggled.emit)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(port)
        self.state = QLabel("CIS parado")
        self.state.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.active_box, 1)
        top.addWidget(QLabel("Puerto HTTP"))
        top.addWidget(self.port)

        self.vehicle = QLineEdit()
        self.trip = QLineEdit()
        self.trip_start = QLineEdit()
        self.trip_start.setInputMask("99:99")
        self.line_ref = QLineEdit()
        self.line_name = QLineEdit()
        self.line_number = QSpinBox()
        self.line_number.setRange(0, 99999)
        self.destination_ref = QLineEdit()
        self.destination_name = QLineEdit()
        self.language = QLineEdit()
        self.route_deviation = QComboBox()
        self.route_deviation.addItems(ROUTE_DEVIATIONS)
        self.door_state = QComboBox()
        self.door_state.addItems(DOOR_STATES)
        self.exit_side = QComboBox()
        self.exit_side.addItems(EXIT_SIDES)
        self.vehicle_mode = QComboBox()
        self.vehicle_mode.addItems(VEHICLE_MODES)
        self.stop_requested = QCheckBox("Parada solicitada")

        trip_box = QGroupBox("Vehículo, viaje y línea")
        trip_form = QFormLayout(trip_box)
        trip_form.addRow("Vehículo (VehicleRef)", self.vehicle)
        trip_form.addRow("Viaje (TripRef)", self.trip)
        trip_form.addRow("Salida (HH:MM)", self.trip_start)
        trip_form.addRow("Línea (LineRef)", self.line_ref)
        trip_form.addRow("Nombre de línea", self.line_name)
        trip_form.addRow("Número de línea", self.line_number)
        trip_form.addRow("Destino (DestinationRef)", self.destination_ref)
        trip_form.addRow("Nombre del destino", self.destination_name)
        trip_form.addRow("Idioma", self.language)

        state_box = QGroupBox("Estado del vehículo")
        state_form = QFormLayout(state_box)
        state_form.addRow("RouteDeviation", self.route_deviation)
        state_form.addRow("DoorState", self.door_state)
        state_form.addRow("ExitSide", self.exit_side)
        state_form.addRow("VehicleMode", self.vehicle_mode)
        state_form.addRow(self.stop_requested)

        # Campos opcionales de VDV 301-2-3 (tabla 3) y de IBIS-IP common V2.2.
        self.optional_box = QCheckBox("Enviar campos opcionales estándar")
        self.optional_box.setToolTip("Desmarcada, AllData lleva solo los campos de siempre")
        self.trip_state = QComboBox()
        self.trip_state.addItems(TRIP_STATES)
        self.pt_main_mode = QComboBox()
        self.pt_main_mode.addItems(list(PT_SUBMODES))
        self.pt_submode = QComboBox()
        self.pt_main_mode.currentTextChanged.connect(self._fill_submodes)
        self.in_panic = QCheckBox("Pánico (InPanic)")
        self.speaker_active = QCheckBox("Megafonía activa (SpeakerActive)")
        self.stop_information_active = QCheckBox("Información al viajero activa (StopInformationActive)")
        self.timetable_delay = QSpinBox()
        self.timetable_delay.setRange(-3600, 3600)
        self.timetable_delay.setSuffix(" s")
        self.timetable_delay.setToolTip("Negativo = adelanto")
        self.additional_text = QLineEdit()
        self.additional_text.setToolTip("AdditionalTextMessage, AdditionalAnnouncement y AdditionalInformation")
        self.global_text = QLineEdit()
        self.global_text.setToolTip("Destino del GlobalDisplayContent; vacío, no se envía")
        self.next_trip = QCheckBox("Enviar viaje siguiente (vuelta, 2.º TripInformation)")
        optional_box = QGroupBox("Campos opcionales (VDV 301-2-3)")
        optional_form = QFormLayout(optional_box)
        optional_form.addRow(self.optional_box)
        optional_form.addRow("TripState", self.trip_state)
        optional_form.addRow("MyOwnVehicleMode", self.pt_main_mode)
        optional_form.addRow("Submodo", self.pt_submode)
        optional_form.addRow("Retraso (TimetableDelay)", self.timetable_delay)
        optional_form.addRow("Texto adicional", self.additional_text)
        optional_form.addRow("Contenido global", self.global_text)
        optional_form.addRow(self.in_panic)
        optional_form.addRow(self.speaker_active)
        optional_form.addRow(self.stop_information_active)
        optional_form.addRow(self.next_trip)
        self._optional_widgets = (
            self.trip_state, self.pt_main_mode, self.pt_submode, self.timetable_delay, self.additional_text,
            self.global_text, self.in_panic, self.speaker_active, self.stop_information_active, self.next_trip,
        )
        self.optional_box.toggled.connect(self._enable_optional)

        self.stops = QTableWidget(0, len(STOP_COLUMNS))
        self.stops.setHorizontalHeaderLabels(STOP_COLUMNS)
        self.stops.horizontalHeader().setStretchLastSection(True)
        self.stops.setColumnWidth(0, 90)
        self.stops.setColumnWidth(1, 170)
        self.stops.setColumnWidth(2, 70)
        self.stops.setColumnWidth(3, 130)
        self.stops.setColumnWidth(4, 60)
        self.stops.setColumnWidth(5, 70)
        self.stops.setColumnWidth(6, 90)
        self.stops.itemChanged.connect(self._stops_edited)
        self.previous_button = QPushButton("◀ Parada anterior")
        self.next_button = QPushButton("Parada siguiente ▶")
        self.current_button = QPushButton("Fijar seleccionada")
        self.add_button = QPushButton("Añadir parada")
        self.remove_button = QPushButton("Quitar parada")
        self.reset_button = QPushButton("Nápoles Linea 1")
        self.previous_button.clicked.connect(lambda: self._move(-1))
        self.next_button.clicked.connect(lambda: self._move(1))
        self.current_button.clicked.connect(self._set_selected_current)
        self.add_button.clicked.connect(self._add_stop)
        self.remove_button.clicked.connect(self._remove_stop)
        self.reset_button.clicked.connect(self._reset_stops)
        self.current_label = QLabel()
        stop_buttons = QGridLayout()
        stop_buttons.addWidget(self.previous_button, 0, 0)
        stop_buttons.addWidget(self.next_button, 0, 1)
        stop_buttons.addWidget(self.current_button, 0, 2)
        stop_buttons.addWidget(self.add_button, 1, 0)
        stop_buttons.addWidget(self.remove_button, 1, 1)
        stop_buttons.addWidget(self.reset_button, 1, 2)
        stops_box = QGroupBox("Paradas (StopSequence)")
        stops_layout = QVBoxLayout(stops_box)
        stops_layout.addWidget(self.current_label)
        stops_layout.addLayout(stop_buttons)
        stops_layout.addWidget(self.stops, 1)

        self.requests = QTableWidget(0, 7)
        self.requests.setHorizontalHeaderLabels(
            ["Hora", "Cliente / destino", "Método", "Ruta", "Estado", "Parada servida", "Detalle"]
        )
        self.requests.horizontalHeader().setStretchLastSection(True)
        self.requests.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.requests.setColumnWidth(1, 150)
        self.requests.setColumnWidth(3, 300)
        self.requests_label = QLabel("Registros: 0")
        clear = QPushButton("Vaciar")
        clear.clicked.connect(self._clear_requests)
        requests_box = QGroupBox("Peticiones recibidas y notificaciones enviadas")
        requests_layout = QVBoxLayout(requests_box)
        requests_head = QHBoxLayout()
        requests_head.addWidget(self.requests_label, 1)
        requests_head.addWidget(clear)
        requests_layout.addLayout(requests_head)
        requests_layout.addWidget(self.requests, 1)

        self.accept_box = QCheckBox("Aceptar suscripciones")
        self.accept_box.setChecked(True)
        self.accept_box.setToolTip("Desmarcada, SubscribeAllData responde Active=false")
        self.accept_box.toggled.connect(self.accept_toggled.emit)
        self.subscribers = QTableWidget(0, 7)
        self.subscribers.setHorizontalHeaderLabels(
            ["IP", "Puerto", "Ruta", "Desde", "Última notificación", "Resultado", "Fallos"]
        )
        self.subscribers.horizontalHeader().setStretchLastSection(True)
        self.subscribers.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.subscribers.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.subscribers.setColumnWidth(2, 260)
        self.remove_subscriber_button = QPushButton("Quitar suscriptor")
        self.send_now_button = QPushButton("Enviar ahora")
        self.send_now_button.setToolTip("Al suscriptor seleccionado, o a todos si no hay ninguno seleccionado")
        self.remove_subscriber_button.clicked.connect(self._remove_subscriber)
        self.send_now_button.clicked.connect(self._send_now)
        subscribers_box = QGroupBox("Suscriptores activos (SubscribeAllData)")
        subscribers_layout = QVBoxLayout(subscribers_box)
        subscribers_head = QHBoxLayout()
        subscribers_head.addWidget(self.accept_box, 1)
        subscribers_head.addWidget(self.send_now_button)
        subscribers_head.addWidget(self.remove_subscriber_button)
        subscribers_layout.addLayout(subscribers_head)
        subscribers_layout.addWidget(self.subscribers, 1)
        self._subscriber_rows: tuple[CisSubscriber, ...] = ()

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(trip_box)
        left_layout.addWidget(state_box)
        left_layout.addWidget(optional_box)
        left_layout.addStretch(1)
        # Con los campos opcionales la columna es más alta que muchas pantallas: se desplaza.
        left_scroll = QScrollArea()
        left_scroll.setWidget(left)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(left.sizeHint().width() + left_scroll.verticalScrollBar().sizeHint().width())
        top_split = QSplitter(Qt.Orientation.Horizontal)
        top_split.addWidget(left_scroll)
        top_split.addWidget(stops_box)
        top_split.setStretchFactor(1, 1)
        bottom_split = QSplitter(Qt.Orientation.Horizontal)
        bottom_split.addWidget(subscribers_box)
        bottom_split.addWidget(requests_box)
        bottom_split.setStretchFactor(1, 1)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top_split)
        split.addWidget(bottom_split)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.state)
        layout.addWidget(split, 1)

        self.set_data(data)
        for edit in (
            self.vehicle,
            self.trip,
            self.trip_start,
            self.line_ref,
            self.line_name,
            self.destination_ref,
            self.destination_name,
            self.language,
            self.additional_text,
            self.global_text,
        ):
            edit.editingFinished.connect(self._emit)
        self.line_number.valueChanged.connect(self._emit)
        self.timetable_delay.valueChanged.connect(self._emit)
        for combo in (self.route_deviation, self.door_state, self.exit_side, self.vehicle_mode, self.trip_state,
                      self.pt_main_mode, self.pt_submode):
            combo.currentIndexChanged.connect(self._emit)
        for box in (self.stop_requested, self.optional_box, self.in_panic, self.speaker_active,
                    self.stop_information_active, self.next_trip):
            box.toggled.connect(self._emit)

    def set_data(self, data: CisData) -> None:
        self._loading = True
        self.vehicle.setText(data.vehicle_ref)
        self.trip.setText(data.trip_ref)
        self.trip_start.setText(data.trip_start)
        self.line_ref.setText(data.line_ref)
        self.line_name.setText(data.line_name)
        self.line_number.setValue(data.line_number)
        self.destination_ref.setText(data.destination_ref)
        self.destination_name.setText(data.destination_name)
        self.language.setText(data.language)
        _choose(self.route_deviation, data.route_deviation)
        _choose(self.door_state, data.door_state)
        _choose(self.exit_side, data.exit_side)
        _choose(self.vehicle_mode, data.vehicle_mode)
        self.stop_requested.setChecked(data.stop_requested)
        self.optional_box.setChecked(data.optional_fields)
        _choose(self.trip_state, data.trip_state)
        _choose(self.pt_main_mode, data.pt_main_mode)
        self._fill_submodes(self.pt_main_mode.currentText())
        _choose(self.pt_submode, data.pt_submode)
        self.in_panic.setChecked(data.in_panic)
        self.speaker_active.setChecked(data.speaker_active)
        self.stop_information_active.setChecked(data.stop_information_active)
        self.timetable_delay.setValue(data.timetable_delay)
        self.additional_text.setText(data.additional_text)
        self.global_text.setText(data.global_text)
        self.next_trip.setChecked(data.next_trip)
        self._enable_optional(data.optional_fields)
        self.stops.setRowCount(0)
        for stop in data.stops:
            self._append_stop(stop)
        self._current = max(1, min(data.current_index, max(1, len(data.stops))))
        self._loading = False
        self._show_current()

    def values(self) -> CisData:
        default = CisData()
        stops = self._read_stops()
        current = max(1, min(self._current, max(1, len(stops))))
        return CisData(
            vehicle_ref=token(self.vehicle.text(), default.vehicle_ref),
            trip_ref=token(self.trip.text(), default.trip_ref),
            line_ref=token(self.line_ref.text(), default.line_ref),
            line_name=self.line_name.text().strip() or default.line_name,
            line_number=self.line_number.value(),
            destination_ref=token(self.destination_ref.text(), default.destination_ref),
            destination_name=self.destination_name.text().strip() or default.destination_name,
            language=token(self.language.text(), default.language),
            trip_start=self.trip_start.text() if _valid_time(self.trip_start.text()) else default.trip_start,
            stops=stops,
            current_index=current,
            route_deviation=self.route_deviation.currentText(),
            door_state=self.door_state.currentText(),
            stop_requested=self.stop_requested.isChecked(),
            exit_side=self.exit_side.currentText(),
            vehicle_mode=self.vehicle_mode.currentText(),
            optional_fields=self.optional_box.isChecked(),
            trip_state=self.trip_state.currentText(),
            pt_main_mode=self.pt_main_mode.currentText(),
            pt_submode=self.pt_submode.currentText(),
            in_panic=self.in_panic.isChecked(),
            speaker_active=self.speaker_active.isChecked(),
            stop_information_active=self.stop_information_active.isChecked(),
            timetable_delay=self.timetable_delay.value(),
            additional_text=self.additional_text.text().strip(),
            global_text=self.global_text.text().strip(),
            next_trip=self.next_trip.isChecked(),
        )

    def set_state(self, text: str) -> None:
        self.state.setText(text)

    def set_active(self, active: bool) -> None:
        self.active_box.blockSignals(True)
        self.active_box.setChecked(active)
        self.active_box.blockSignals(False)
        self.port.setEnabled(not active)

    def append_request(self, request: CisRequest) -> None:
        self._requests += 1
        while self.requests.rowCount() >= REQUEST_LIMIT:
            self.requests.removeRow(0)
        row = self.requests.rowCount()
        self.requests.insertRow(row)
        when = datetime.fromtimestamp(request.when).strftime("%H:%M:%S")
        sends_data = request.method == "Notificación" or request.path.split("?", 1)[0].rstrip("/").endswith("/GetAllData")
        served = f"{request.current_index} {request.stop_ref}".strip() if sends_data else ""
        values = [
            when,
            f"{request.client_ip}:{request.client_port}",
            request.method,
            request.path,
            str(request.status) if request.status else "sin respuesta",
            served,
            request.detail,
        ]
        for column, value in enumerate(values):
            self.requests.setItem(row, column, QTableWidgetItem(value))
        self.requests.scrollToBottom()
        self.requests_label.setText(
            f"Registros: {self._requests}   último {when} {request.method} {request.client_ip}"
        )

    def set_subscribers(self, subscribers: tuple[CisSubscriber, ...]) -> None:
        if subscribers == self._subscriber_rows:
            return
        selected = self._selected_subscriber()
        self._subscriber_rows = subscribers
        self.subscribers.setRowCount(0)
        for subscriber in subscribers:
            row = self.subscribers.rowCount()
            self.subscribers.insertRow(row)
            last = datetime.fromtimestamp(subscriber.last_when).strftime("%H:%M:%S") if subscriber.last_when else ""
            values = [
                subscriber.ip,
                str(subscriber.port),
                subscriber.path,
                datetime.fromtimestamp(subscriber.since).strftime("%H:%M:%S"),
                last,
                subscriber.last_result,
                str(subscriber.failures),
            ]
            for column, value in enumerate(values):
                self.subscribers.setItem(row, column, QTableWidgetItem(value))
            if subscriber.key == selected:
                self.subscribers.selectRow(row)

    def set_accept(self, accept: bool) -> None:
        self.accept_box.blockSignals(True)
        self.accept_box.setChecked(accept)
        self.accept_box.blockSignals(False)

    def _selected_subscriber(self) -> tuple[str, int, str] | None:
        row = self.subscribers.currentRow()
        if not self.subscribers.selectionModel().hasSelection() or not 0 <= row < len(self._subscriber_rows):
            return None
        return self._subscriber_rows[row].key

    def _remove_subscriber(self) -> None:
        key = self._selected_subscriber()
        if key is not None:
            self.remove_subscriber_requested.emit(key)

    def _send_now(self) -> None:
        self.send_now_requested.emit(self._selected_subscriber())

    def _clear_requests(self) -> None:
        self._requests = 0
        self.requests.setRowCount(0)
        self.requests_label.setText("Registros: 0")

    def _append_stop(self, stop: CisStop) -> None:
        row = self.stops.rowCount()
        self.stops.insertRow(row)
        values = (stop.ref, stop.name, str(stop.minutes), stop.alt_name, stop.platform, stop.fare_zone,
                  str(stop.distance_m) if stop.distance_m else "", stop.connection)
        for column, value in enumerate(values):
            self.stops.setItem(row, column, QTableWidgetItem(value))

    def _read_stops(self) -> tuple[CisStop, ...]:
        stops: list[CisStop] = []
        for row in range(self.stops.rowCount()):
            ref = _cell(self.stops, row, 0)
            name = _cell(self.stops, row, 1)
            minutes = _number(_cell(self.stops, row, 2))
            if not ref and not name:
                continue
            fare_zone = _cell(self.stops, row, 5)
            stops.append(
                CisStop(
                    token(ref, f"STOP{row + 1}"),
                    name or ref,
                    max(0, minutes),
                    alt_name=_cell(self.stops, row, 3),
                    platform=_cell(self.stops, row, 4),
                    fare_zone=token(fare_zone, "") if fare_zone else "",
                    distance_m=max(0, _number(_cell(self.stops, row, 6))),
                    connection=_cell(self.stops, row, 7),
                )
            )
        return tuple(stops)

    def _stops_edited(self, _item: QTableWidgetItem) -> None:
        if self._loading:
            return
        self._show_current()
        self._emit()

    def _add_stop(self) -> None:
        count = self.stops.rowCount()
        last = self._read_stops()[-1].minutes if count else -2
        self._loading = True
        self._append_stop(CisStop(f"STOP{count + 1}", f"Parada {count + 1}", last + 2))
        self._loading = False
        self._show_current()
        self._emit()

    def _remove_stop(self) -> None:
        rows = sorted({index.row() for index in self.stops.selectedIndexes()}, reverse=True)
        if not rows and self.stops.rowCount():
            rows = [self.stops.rowCount() - 1]
        self._loading = True
        for row in rows:
            self.stops.removeRow(row)
        self._loading = False
        self._current = max(1, min(self._current, max(1, self.stops.rowCount())))
        self._show_current()
        self._emit()

    def _reset_stops(self) -> None:
        self._loading = True
        self.stops.setRowCount(0)
        for stop in NAPLES_LINE_1:
            self._append_stop(stop)
        self._loading = False
        self._current = 1
        self._show_current()
        self._emit()

    def _move(self, step: int) -> None:
        count = len(self._read_stops())
        if not count:
            return
        self._current = max(1, min(self._current + step, count))
        self._show_current()
        self._emit()

    def _set_selected_current(self) -> None:
        row = self.stops.currentRow()
        if row < 0:
            return
        self._current = row + 1
        self._show_current()
        self._emit()

    def _show_current(self) -> None:
        data = self.values()
        stop = current_stop(data)
        total = len(data.stops)
        if stop is None:
            self.current_label.setText("Parada actual: sin paradas")
        else:
            self.current_label.setText(
                f"Parada actual (CurrentStopIndex): {data.current_index} de {total}   {stop.name}   ({stop.ref})"
            )
        self.previous_button.setEnabled(data.current_index > 1)
        self.next_button.setEnabled(data.current_index < total)
        self._loading, loading = True, self._loading
        for row in range(self.stops.rowCount()):
            brush = _CURRENT if row + 1 == data.current_index else QBrush()
            for column in range(self.stops.columnCount()):
                item = self.stops.item(row, column)
                if item is not None:
                    item.setBackground(brush)
        self._loading = loading

    def _emit(self, *_args) -> None:
        if self._loading:
            return
        self.data_changed.emit(self.values())

    def _fill_submodes(self, main: str) -> None:
        loading, self._loading = self._loading, True
        current = self.pt_submode.currentText()
        self.pt_submode.clear()
        self.pt_submode.addItems(list(PT_SUBMODES.get(main, ())))
        _choose(self.pt_submode, current)
        self._loading = loading

    def _enable_optional(self, enabled: bool) -> None:
        for widget in self._optional_widgets:
            widget.setEnabled(enabled)


def _number(text: str) -> int:
    try:
        return int(text or 0)
    except ValueError:
        return 0


def _cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    return item.text().strip() if item is not None else ""


def _choose(combo: QComboBox, value: str) -> None:
    index = combo.findText(value)
    combo.setCurrentIndex(index if index >= 0 else 0)


def _valid_time(text: str) -> bool:
    try:
        hours, minutes = (int(part) for part in text.split(":", 1))
    except ValueError:
        return False
    return 0 <= hours < 24 and 0 <= minutes < 60

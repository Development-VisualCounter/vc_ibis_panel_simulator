from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ibis_bench.discovery import detail_rows
from ibis_bench.model import SERVICE_TYPES, ServiceRecord
from ibis_bench.sntp import POLL_COPY, POLL_VALUES, poll_text


class DiscoveryPage(QWidget):
    start_requested = Signal()
    stop_requested = Signal()
    interface_changed = Signal(str)
    service_selected = Signal(object)
    sntp_toggled = Signal(bool)
    sntp_log_requested = Signal()
    sntp_poll_changed = Signal(int)
    gnss_toggled = Signal(bool)
    gnss_settings_requested = Signal()
    gnss_speed_changed = Signal(int)
    cis_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._records: dict[str, ServiceRecord] = {}
        self._items: dict[str, QTreeWidgetItem] = {}
        self._groups: dict[str, QTreeWidgetItem] = {}

        self.interfaces = QComboBox()
        self.interfaces.currentIndexChanged.connect(self._interface_changed)
        self.start_button = QPushButton("Buscar")
        self.stop_button = QPushButton("Parar")
        self.start_button.clicked.connect(self.start_requested.emit)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        self.sntp_box = QCheckBox("Anunciar TimeService")
        self.sntp_box.toggled.connect(self.sntp_toggled.emit)
        self.sntp_log_button = QPushButton("Solicitudes SNTP")
        self.sntp_log_button.clicked.connect(self.sntp_log_requested.emit)
        self.sntp_poll = QComboBox()
        self.sntp_poll.addItem("Copiar el del equipo (norma)", POLL_COPY)
        for poll in POLL_VALUES:
            self.sntp_poll.addItem(poll_text(poll), poll)
        self.sntp_poll.setToolTip(
            "POLL que el banco pone en sus respuestas de hora: cada cuánto debe pedirla el equipo.\n"
            "El equipo lo recibe la próxima vez que pida la hora."
        )
        self.sntp_poll.currentIndexChanged.connect(
            lambda: self.sntp_poll_changed.emit(self.current_sntp_poll())
        )
        self.gnss_box = QCheckBox("Emitir GNSS")
        self.gnss_box.toggled.connect(self.gnss_toggled.emit)
        self.gnss_button = QPushButton("Posición GNSS")
        self.gnss_button.clicked.connect(self.gnss_settings_requested.emit)
        self.gnss_speed = QSpinBox()
        self.gnss_speed.setRange(0, 300)
        self.gnss_speed.valueChanged.connect(self.gnss_speed_changed.emit)
        self.cis_button = QPushButton("CIS simulado (CustomerInformationService)")
        self.cis_button.clicked.connect(self.cis_requested.emit)
        self.state = QLabel("Pulsa Buscar. La lista de IP solo enseña interfaces con servicios IBIS.")
        self.state.setWordWrap(True)
        types = QLabel("Tipos: " + ", ".join(SERVICE_TYPES))
        types.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Servicio", "Valor"])
        self.tree.setColumnWidth(0, 320)
        self.tree.itemSelectionChanged.connect(self._selected)
        self.tree.itemClicked.connect(self._clicked)

        buttons = QHBoxLayout()
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.stop_button)
        sntp_row = QHBoxLayout()
        sntp_row.addWidget(self.sntp_box, 1)
        sntp_row.addWidget(self.sntp_log_button)
        poll_row = QHBoxLayout()
        poll_row.addWidget(QLabel("POLL de la hora"))
        poll_row.addWidget(self.sntp_poll, 1)
        gnss_row = QHBoxLayout()
        gnss_row.addWidget(self.gnss_box, 1)
        gnss_row.addWidget(self.gnss_button)
        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Velocidad GNSS (km/h)"), 1)
        speed_row.addWidget(self.gnss_speed)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("IP con servicios IBIS"))
        layout.addWidget(self.interfaces)
        layout.addLayout(buttons)
        layout.addLayout(sntp_row)
        layout.addLayout(poll_row)
        layout.addLayout(gnss_row)
        layout.addLayout(speed_row)
        layout.addWidget(self.cis_button)
        layout.addWidget(self.state)
        layout.addWidget(types)
        layout.addWidget(self.tree, 1)

    def set_interfaces(self, pairs: list[tuple[str, str]], prefer: str = "") -> None:
        current = prefer or self.current_ip()
        self.interfaces.blockSignals(True)
        self.interfaces.clear()
        for name, ip in pairs:
            self.interfaces.addItem(f"{name}  {ip}", ip)
        if current:
            index = self.interfaces.findData(current)
            if index >= 0:
                self.interfaces.setCurrentIndex(index)
        self.interfaces.blockSignals(False)

    def select_ip(self, ip: str) -> None:
        index = self.interfaces.findData(ip)
        if index >= 0:
            self.interfaces.setCurrentIndex(index)

    def current_ip(self) -> str:
        return str(self.interfaces.currentData() or "")

    def current_sntp_poll(self) -> int:
        return int(self.sntp_poll.currentData())

    def set_sntp_poll(self, poll: int) -> None:
        self.sntp_poll.setCurrentIndex(max(0, self.sntp_poll.findData(poll)))

    def set_running(self, running: bool) -> None:
        if running:
            self.state.setText("Buscando servicios IBIS-IP.")
        else:
            self.state.setText("Búsqueda parada.")

    def upsert(self, record: ServiceRecord) -> None:
        self._records[record.name] = record
        group_key = record.ipv4 or "sin IPv4"
        parent = self._groups.get(group_key)
        if parent is None:
            parent = QTreeWidgetItem([group_key])
            parent.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(parent)
            self._groups[group_key] = parent
        item = self._items.get(record.name)
        expanded = False
        if item is None:
            item = QTreeWidgetItem()
            parent.addChild(item)
            self._items[record.name] = item
        else:
            expanded = item.isExpanded()
            if item.parent() is not parent:
                item.parent().removeChild(item)
                parent.addChild(item)
        instance = record.name.split("._", 1)[0]
        version = record.txt.get("version", "")
        port = f":{record.port}" if record.port else "sin puerto"
        if version:
            port = f"{port}   v{version}"
        item.setText(0, instance)
        item.setText(1, port)
        item.setData(0, Qt.ItemDataRole.UserRole, record.name)
        item.setToolTip(0, record.name)
        self._fill_details(item, record)
        item.setExpanded(expanded)
        self.tree.expandItem(parent)

    def _fill_details(self, item: QTreeWidgetItem, record: ServiceRecord) -> None:
        item.takeChildren()
        for label, value in detail_rows(record):
            child = QTreeWidgetItem([label, value])
            child.setToolTip(1, value)
            item.addChild(child)

    def clear(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self.tree.blockSignals(False)
        self._records.clear()
        self._items.clear()
        self._groups.clear()

    def remove(self, name: str) -> None:
        self._records.pop(name, None)
        item = self._items.pop(name, None)
        if item is None or item.parent() is None:
            return
        parent = item.parent()
        parent.removeChild(item)
        if parent.childCount() == 0:
            key = parent.text(0)
            index = self.tree.indexOfTopLevelItem(parent)
            self.tree.takeTopLevelItem(index)
            self._groups.pop(key, None)

    def selected(self) -> ServiceRecord | None:
        items = self.tree.selectedItems()
        if not items:
            return None
        return self._record_of(items[0])

    def _record_of(self, item: QTreeWidgetItem | None) -> ServiceRecord | None:
        while item is not None:
            name = item.data(0, Qt.ItemDataRole.UserRole)
            if name:
                return self._records.get(str(name))
            item = item.parent()
        return None

    def _interface_changed(self) -> None:
        ip = self.current_ip()
        if ip:
            self.interface_changed.emit(ip)

    def _clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole):
            item.setExpanded(True)

    def _selected(self) -> None:
        items = self.tree.selectedItems()
        if not items:
            self.service_selected.emit(None)
            return
        record = self._record_of(items[0])
        self.service_selected.emit(record)

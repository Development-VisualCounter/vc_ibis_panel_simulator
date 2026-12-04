"""Registros que comparten el protocolo y la ventana."""

from __future__ import annotations

from dataclasses import dataclass, field


KNOWN_SERVICES = (
    "DeviceManagementService",
    "PassengerCountingService",
    "DoorStateService",
)

HTTP_SERVICE_TYPE = "_ibisip_http._tcp.local."
SERVICE_TYPES = (
    HTTP_SERVICE_TYPE,
    "_ibisip_http._udp.local.",
    "_ibisip_udp._udp.local.",
)

DEFAULT_SCHEMA_DIR = r"C:\Users\David\Documents\itxpt-vdv\VDV301-VDV-301-2.3"
DEFAULT_LISTEN_PORT = 8765
DEFAULT_TIMEOUT_S = 5.0
TRANSCRIPT_LIMIT = 2000


@dataclass
class ServiceRecord:
    name: str
    type_: str
    service: str | None
    device: str
    ipv4: str | None
    port: int
    txt: dict[str, str]
    http: bool
    addresses: tuple[str, ...] = ()

    @property
    def path(self) -> str:
        return self.txt.get("path", "")

    @property
    def operations(self) -> list[str]:
        raw = self.txt.get("operations", "")
        return [part for part in raw.split(";") if part]


@dataclass
class DiscoveryEvent:
    kind: str
    name: str
    type_: str
    record: ServiceRecord | None = None
    local_ip: str = ""


@dataclass
class HttpResult:
    method: str
    url: str
    status: int | None
    body: str
    content_type: str
    error: str = ""


@dataclass
class Callback:
    path: str
    body: str
    content_type: str


@dataclass
class CountRow:
    door_id: str
    object_class: str
    in_count: str
    out_count: str
    quality: str
    open_state: str
    operation_state: str
    timestamp: str
    in_error: str = ""
    out_error: str = ""


@dataclass
class CountingStateRow:
    door_id: str
    state: str
    timestamp: str


@dataclass
class DoorStateRow:
    door_id: str
    open_state: str
    operation_state: str
    timestamp: str


@dataclass
class ErrorMessage:
    message_id: str
    timestamp: str
    message_type: str
    text: str


@dataclass
class ServiceStatus:
    name: str
    version: str
    autostart: str
    state: str


@dataclass
class DataVersion:
    data_type: str
    version_ref: str


@dataclass
class Parsed:
    parse_error: str = ""
    operation_error: str = ""
    data_accepted: bool | None = None
    error_information: str = ""
    subscribe_active: bool | None = None
    device_name: str = ""
    manufacturer: str = ""
    serial_number: str = ""
    device_class: str = ""
    web_interface: str = ""
    device_state: str = ""
    versions: list[DataVersion] = field(default_factory=list)
    errors: list[ErrorMessage] = field(default_factory=list)
    services: list[ServiceStatus] = field(default_factory=list)
    counts: list[CountRow] = field(default_factory=list)
    counting_states: list[CountingStateRow] = field(default_factory=list)
    door_states: list[DoorStateRow] = field(default_factory=list)

    @property
    def has_device(self) -> bool:
        return bool(
            self.device_name
            or self.manufacturer
            or self.serial_number
            or self.device_class
            or self.web_interface
            or self.device_state
            or self.versions
            or self.errors
            or self.services
        )


@dataclass(frozen=True)
class Subscription:
    service: str
    subscribe_name: str
    url: str
    client_ip: str
    reply_port: int
    reply_path: str


@dataclass
class TranscriptRow:
    when: str
    direction: str
    url: str
    status: str
    body: str
    notice: str = ""

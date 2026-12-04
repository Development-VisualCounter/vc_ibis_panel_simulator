"""CustomerInformationService simulado (VDV 301-2-3): AllData, HTTP, suscripción y anuncio mDNS.

Los hilos HTTP y de notificación no tocan Qt: leen los datos bajo un candado y
dejan cada petición o notificación en una cola.
"""

from __future__ import annotations

import queue
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from zeroconf import ServiceInfo

from ibis_bench.mdns import MdnsPublisher

CIS_TYPE = "_ibisip_http._tcp.local."
CIS_SERVICE = "CustomerInformationService"
CIS_NAME = f"{CIS_SERVICE}.{CIS_TYPE}"
CIS_PORT = 8090
CIS_VERSION = "2.2"

NOTIFY_TIMEOUT_S = 5.0
NOTIFY_DELAY_S = 0.5
MAX_FAILURES = 3

ROUTE_DEVIATIONS = ("onroute", "offroute", "unknown")
DOOR_STATES = ("AllDoorsClosed", "DoorsOpen", "SingleDoorOpen", "SingleDoorClosed")
EXIT_SIDES = ("right", "left", "both", "unknown")
VEHICLE_MODES = ("metro", "underground", "tram", "bus", "rail", "coach", "ferry", "air")
# TripStateEnumeration (IBIS-IP Enumerations V2.2).
TRIP_STATES = ("OnTrip", "EmptyRun", "OffTrip", "TripBreak", "OffDuty", "unknown")
# NetexMode: PtMainMode (PtSubModesEnumeration) y su submodo. El elemento del submodo se llama
# igual que el valor de PtMainMode (MetroSubmode, BusSubmode…). Valores de IBIS-IP Enumerations V2.2.
PT_SUBMODES: dict[str, tuple[str, ...]] = {
    "MetroSubmode": ("metro", "tube", "urbanRailway", "unknown", "undefined"),
    "RailSubmode": (
        "local", "highSpeedRail", "suburbanRailway", "regionalRail", "interregionalRail", "longDistance",
        "international", "sleeperRailService", "nightRail", "carTransportRailService", "touristRailway",
        "airportLinkRail", "railShuttle", "replacementRailService", "specialTrain", "crossCountryRail",
        "rackAndPinionRailway", "unknown",
    ),
    "TramSubmode": ("cityTram", "localTram", "regionalTram", "sightseeingTram", "shuttleTram", "trainTram",
                    "unknown", "undefined"),
    "BusSubmode": (
        "localBus", "regionalBus", "expressBus", "nightBus", "postBus", "specialNeedsBus", "mobilityBus",
        "mobilityBusForRegisteredDisabled", "sightseeingBus", "shuttleBus", "highFrequencyBus",
        "dedicatedLaneBus", "schoolBus", "schoolAndPublicServiceBus", "railReplacementBus",
        "demandAndResponseBus", "airportLinkBus", "unknown", "undefined",
    ),
    "CoachSubmode": (
        "internationalCoach", "nationalCoach", "shuttleCoach", "regionalCoach", "specialCoach", "schoolCoach",
        "sightseeingCoach", "touristCoach", "commuterCoach", "unknown", "undefined",
    ),
    "FunicularSubmode": ("funicular", "streetCableCar", "allFunicularServices", "undefinedFunicular", "unknown"),
    "TelecabinSubmode": ("telecabin", "cableCar", "lift", "chairLift", "dragLift", "telecabinLink", "unknown",
                         "undefined"),
    "WaterSubmode": (
        "internationalCarFerry", "nationalCarFerry", "regionalCarFerry", "localCarFerry",
        "internationalPassengerFerry", "nationalPassengerFerry", "regionalPassengerFerry",
        "localPassengerFerry", "postBoat", "trainFerry", "roadFerryLink", "airportBoatLink",
        "highSpeedVehicleService", "highSpeedPassengerService", "sightseeingService", "schoolBoat",
        "cableFerry", "riverBus", "scheduledFerry", "shuttleFerryService", "unknown", "undefined",
    ),
    "AirSubmode": (
        "internationalFlight", "domesticFlight", "intercontinentalFlight", "domesticScheduledFlight",
        "shuttleFlight", "intercontinentalCharterFlight", "internationalCharterFlight", "roundTripCharterFlight",
        "sightseeingFlight", "helicopterService", "domesticCharterFlight", "SchengenAreaFlight", "airshipService",
        "shortHaulInternationalFlight", "canalBarge", "unknown", "undefined",
    ),
    "unknown": (),
    "undefined": (),
}
TURNAROUND_MINUTES = 5
CONNECTION_WAIT_MINUTES = 3


@dataclass(frozen=True)
class CisStop:
    ref: str
    name: str
    minutes: int
    # Campos opcionales de StopInformationStructure (IBIS-IP common V2.2). Vacíos o 0: no se envían.
    alt_name: str = ""
    platform: str = ""
    fare_zone: str = ""
    distance_m: int = 0
    connection: str = ""  # "Línea Destino", p. ej. "L2 Pozzuoli": un Connection de transbordo


def _naples(*stops: tuple) -> tuple[CisStop, ...]:
    built = []
    for index, (ref, name, minutes, alt, connection) in enumerate(stops):
        following = stops[index + 1][2] if index + 1 < len(stops) else minutes
        built.append(CisStop(ref, name, minutes, alt, "1", "NA1", (following - minutes) * 700, connection))
    return tuple(built)


# Metropolitana di Napoli, Linea 1, de Piscinola Scampia a Garibaldi. Andén, zona, distancias y
# transbordos son datos de ejemplo para rellenar los campos opcionales; se editan en la tabla.
NAPLES_LINE_1 = _naples(
    ("L1-PSC", "Piscinola Scampia", 0, "Piscinola", ""),
    ("L1-CHI", "Chiaiano", 2, "", ""),
    ("L1-FRU", "Frullone", 4, "", ""),
    ("L1-CAM", "Colli Aminei", 7, "", ""),
    ("L1-POL", "Policlinico", 9, "", ""),
    ("L1-RAL", "Rione Alto", 11, "", ""),
    ("L1-MDZ", "Montedonzelli", 13, "", ""),
    ("L1-MDO", "Medaglie d'Oro", 15, "", ""),
    ("L1-VAN", "Vanvitelli", 17, "", ""),
    ("L1-QGI", "Quattro Giornate", 19, "", ""),
    ("L1-SRO", "Salvator Rosa", 21, "", ""),
    ("L1-MAT", "Materdei", 23, "", ""),
    ("L1-MUS", "Museo", 25, "Museo Nazionale", "L2 Pozzuoli"),
    ("L1-DAN", "Dante", 27, "", ""),
    ("L1-TOL", "Toledo", 29, "", ""),
    ("L1-MUN", "Municipio", 31, "", "L6 Mergellina"),
    ("L1-UNI", "Università", 33, "", ""),
    ("L1-DUO", "Duomo", 35, "", ""),
    ("L1-GAR", "Garibaldi", 37, "Napoli Centrale", "L2 Pozzuoli"),
)


@dataclass(frozen=True)
class CisData:
    vehicle_ref: str = "MN1-101"
    trip_ref: str = "L1-0815"
    line_ref: str = "L1"
    line_name: str = "Linea 1"
    line_number: int = 1
    destination_ref: str = "L1-GAR"
    destination_name: str = "Garibaldi"
    language: str = "it"
    trip_start: str = "08:15"
    stops: tuple[CisStop, ...] = NAPLES_LINE_1
    current_index: int = 1
    route_deviation: str = "onroute"
    door_state: str = "AllDoorsClosed"
    stop_requested: bool = False
    exit_side: str = "right"
    vehicle_mode: str = "metro"
    # Campos opcionales de VDV 301-2-3 (tabla 3) y de IBIS-IP common V2.2.
    # Con optional_fields=False el AllData lleva solo lo de antes.
    optional_fields: bool = True
    trip_state: str = "OnTrip"
    pt_main_mode: str = "MetroSubmode"
    pt_submode: str = "metro"
    in_panic: bool = False
    speaker_active: bool = False
    stop_information_active: bool = True
    timetable_delay: int = 0  # segundos; negativo = adelanto
    additional_text: str = "Benvenuti a bordo"
    global_text: str = "Fuori servizio"
    next_trip: bool = True


@dataclass(frozen=True)
class CisRequest:
    """Una línea de la tabla de peticiones: entrante (GET/POST) o notificación saliente."""

    when: float
    client_ip: str
    client_port: int
    method: str
    path: str
    status: int
    current_index: int = 0
    stop_ref: str = ""
    detail: str = ""


@dataclass(frozen=True)
class CisSubscriber:
    ip: str
    port: int
    path: str
    since: float
    last_when: float = 0.0
    last_result: str = ""
    failures: int = 0

    @property
    def key(self) -> tuple[str, int, str]:
        return (self.ip, self.port, self.path)

    @property
    def url(self) -> str:
        return f"http://{self.ip}:{self.port}{self.path}"


def _value(parent: ET.Element, tag: str, value: object) -> ET.Element:
    element = ET.SubElement(parent, tag)
    ET.SubElement(element, "Value").text = str(value)
    return element


def _text(parent: ET.Element, tag: str, text: str, language: str) -> ET.Element:
    element = ET.SubElement(parent, tag)
    ET.SubElement(element, "Value").text = text
    ET.SubElement(element, "Language").text = language
    return element


def _plain(parent: ET.Element, tag: str, text: str) -> ET.Element:
    element = ET.SubElement(parent, tag)
    element.text = text
    return element


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _document(root: ET.Element) -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="utf-8")


def trip_start_at(data: CisData, now: datetime) -> datetime:
    try:
        hours, minutes = (int(part) for part in data.trip_start.split(":", 1))
        return now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    except ValueError:
        return now.replace(second=0, microsecond=0)


def current_stop(data: CisData) -> CisStop | None:
    if 1 <= data.current_index <= len(data.stops):
        return data.stops[data.current_index - 1]
    return None


def build_all_data(data: CisData, now: datetime | None = None) -> bytes:
    """GetAllDataResponse > AllData con los campos, el orden y las cardinalidades de VDV 301-2-3
    (tabla 3) y las estructuras de IBIS-IP common V2.2. Los opcionales van si optional_fields."""
    now = (now or datetime.now()).astimezone()
    start = trip_start_at(data, now)
    extra = data.optional_fields
    root = ET.Element(f"{CIS_SERVICE}.GetAllDataResponse")
    all_data = ET.SubElement(root, "AllData")
    _value(all_data, "TimeStamp", _iso(now))
    _value(all_data, "VehicleRef", data.vehicle_ref)
    _value(all_data, "DefaultLanguage", data.language)
    if extra and data.global_text:
        _display_content(
            all_data, "GlobalDisplayContent", data, data.line_ref, data.line_name, data.line_number,
            token_of(data.global_text), data.global_text, (), extra,
        )
    _trip(all_data, data, data.stops, data.trip_ref, data.destination_ref, data.destination_name, start,
          data.current_index, "Forward", extra)
    if extra and data.next_trip and len(data.stops) >= 2:
        # Viaje siguiente: la vuelta, que sale TURNAROUND_MINUTES después de llegar al final.
        total = data.stops[-1].minutes
        back = tuple(
            replace(stop, minutes=total - stop.minutes,
                    distance_m=data.stops[index - 1].distance_m if index > 0 else 0)
            for index, stop in reversed(list(enumerate(data.stops)))
        )
        first = data.stops[0]
        _trip(all_data, data, back, f"{data.trip_ref}-R", first.ref, first.name,
              start + timedelta(minutes=total + TURNAROUND_MINUTES), None, "Backward", extra)
    _value(all_data, "CurrentStopIndex", data.current_index)
    _plain(all_data, "RouteDeviation", data.route_deviation)
    _plain(all_data, "DoorState", data.door_state)
    if extra:
        _value(all_data, "InPanic", _bool(data.in_panic))
    _value(all_data, "VehicleStopRequested", _bool(data.stop_requested))
    _plain(all_data, "ExitSide", data.exit_side)
    _value(all_data, "MovingDirectionForward", "true")
    _plain(all_data, "VehicleMode", data.vehicle_mode)
    if extra:
        _netex_mode(all_data, "MyOwnVehicleMode", data.pt_main_mode, data.pt_submode)
        _value(all_data, "SpeakerActive", _bool(data.speaker_active))
        _value(all_data, "StopInformationActive", _bool(data.stop_information_active))
        _plain(all_data, "TripState", data.trip_state)
    return _document(root)


def token_of(text: str) -> str:
    """NMTOKEN a partir de un texto: sin espacios."""
    return "_".join(text.split()) or "X"


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _short(text: str) -> str:
    return text.split()[0] if text.split() else text


def _netex_mode(parent: ET.Element, tag: str, main: str, sub: str) -> None:
    mode = ET.SubElement(parent, tag)
    _plain(mode, "PtMainMode", main)
    if sub and sub in PT_SUBMODES.get(main, ()):
        _plain(mode, main, sub)


def _trip(parent, data, stops, trip_ref, destination_ref, destination_name, start, current, direction, extra):
    """TripInformationStructure: TripRef, StopSequence, LocationState?, TimetableDelay?,
    AdditionalTextMessage?, AdditionalAnnouncement*, RouteDirection?"""
    trip = ET.SubElement(parent, "TripInformation")
    _value(trip, "TripRef", trip_ref)
    sequence = ET.SubElement(trip, "StopSequence")
    last = len(stops)
    at_stop = data.door_state != "AllDoorsClosed"
    delay = timedelta(seconds=data.timetable_delay)
    for index, stop in enumerate(stops, start=1):
        point = ET.SubElement(sequence, "StopPoint")
        _value(point, "StopIndex", index)
        _value(point, "StopRef", stop.ref)
        _text(point, "StopName", stop.name, data.language)
        if extra and stop.alt_name:
            _text(point, "StopAlternativeName", stop.alt_name, data.language)
        if extra and stop.platform:
            _value(point, "Platform", stop.platform)
        vias = tuple(s for s in stops[index:last - 1])[:2]
        _display_content(point, "DisplayContent", data, data.line_ref, data.line_name, data.line_number,
                         destination_ref, destination_name, vias, extra)
        if extra:
            announcement = ET.SubElement(point, "StopAnnouncement")
            _value(announcement, "AnnouncementRef", f"ANN-{stop.ref}")
            _text(announcement, "AnnouncementText", stop.name, data.language)
            _text(announcement, "AnnouncementTTSText", stop.name, data.language)
        scheduled = start + timedelta(minutes=stop.minutes)
        if index > 1:
            _value(point, "ArrivalScheduled", _iso(scheduled))
        if index < last:
            _value(point, "DepartureScheduled", _iso(scheduled + timedelta(seconds=30)))
        if extra and current is not None and index > 1 and (index < current or (index == current and at_stop)):
            _value(point, "RecordedArrivalTime", _iso(scheduled + delay))
        if extra and stop.distance_m > 0 and index < last:
            _value(point, "DistanceToNextStop", stop.distance_m)
        if extra and stop.connection:
            _connection(point, data, stop, scheduled + delay)
        if extra and stop.fare_zone:
            _value(point, "FareZone", stop.fare_zone)
    if current is not None:
        _plain(trip, "LocationState", "AtStop" if at_stop else "BetweenStop")
    if extra:
        _value(trip, "TimetableDelay", data.timetable_delay)
        if data.additional_text:
            _text(trip, "AdditionalTextMessage", data.additional_text, data.language)
            extra_announcement = ET.SubElement(trip, "AdditionalAnnouncement")
            _value(extra_announcement, "AnnouncementRef", "ANN-INFO")
            _text(extra_announcement, "AnnouncementText", data.additional_text, data.language)
            _text(extra_announcement, "AnnouncementTTSText", data.additional_text, data.language)
            # Elección (una de ImmediateInformation, PeriodicalInformation o SpecificPoint): cada 5 minutos.
            _value(extra_announcement, "PeriodicalInformation", "PT5M")
    _plain(trip, "RouteDirection", direction)


def _display_content(parent, tag, data, line_ref, line_name, line_number, destination_ref, destination_name,
                     vias, extra) -> None:
    """DisplayContentStructure: DisplayContentRef?, LineInformation, Destination, ViaPoint*,
    AdditionalInformation*"""
    content = ET.SubElement(parent, tag)
    if extra:
        _value(content, "DisplayContentRef", f"{line_ref}-{destination_ref}")
    line = ET.SubElement(content, "LineInformation")
    _value(line, "LineRef", line_ref)
    _text(line, "LineName", line_name, data.language)
    if extra:
        _text(line, "LineShortName", line_ref, data.language)
    if line_number is not None:
        _value(line, "LineNumber", line_number)
        if extra:
            _value(line, "LineCode", line_number)
    destination = ET.SubElement(content, "Destination")
    _value(destination, "DestinationRef", destination_ref)
    _text(destination, "DestinationName", destination_name, data.language)
    if extra:
        _text(destination, "DestinationShortName", _short(destination_name), data.language)
        for priority, via in enumerate(vias, start=1):
            point = ET.SubElement(content, "ViaPoint")
            _value(point, "ViaPointRef", via.ref)
            _value(point, "PlaceRef", via.ref)
            _text(point, "PlaceName", via.name, data.language)
            _text(point, "PlaceShortName", _short(via.alt_name or via.name), data.language)
            _value(point, "ViaPointDisplayPriority", priority)
        if data.additional_text and tag != "GlobalDisplayContent":
            _text(content, "AdditionalInformation", data.additional_text, data.language)


def _connection(point: ET.Element, data: CisData, stop: CisStop, arrival: datetime) -> None:
    """ConnectionStructure: StopRef, ConnectionRef, ConnectionType, DisplayContent?, Platform?,
    ConnectionState?, TransportMode?, ConnectionMode?, ExpectedDepartureTime?, ScheduledDepartureTime?"""
    line, _, destination = stop.connection.strip().partition(" ")
    destination = destination.strip() or line
    connection = ET.SubElement(point, "Connection")
    _value(connection, "StopRef", stop.ref)
    _value(connection, "ConnectionRef", token_of(f"{stop.ref}-{line}"))
    _plain(connection, "ConnectionType", "Interchange")
    _display_content(connection, "DisplayContent", data, token_of(line), line, None, token_of(destination),
                     destination, (), False)
    _plain(connection, "ConnectionState", "ConnectionOK")
    transport = ET.SubElement(connection, "TransportMode")
    _value(transport, "VehicleTypeRef", data.vehicle_mode)
    _text(transport, "Name", line, data.language)
    _netex_mode(connection, "ConnectionMode", data.pt_main_mode, data.pt_submode)
    scheduled = arrival.replace(second=0) + timedelta(minutes=CONNECTION_WAIT_MINUTES)
    _value(connection, "ExpectedDepartureTime", _iso(scheduled + timedelta(seconds=data.timetable_delay)))
    _value(connection, "ScheduledDepartureTime", _iso(scheduled))


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _field(root: ET.Element, name: str) -> str:
    for element in root.iter():
        if _local(element.tag) == name:
            for child in element:
                if _local(child.tag) == "Value":
                    return (child.text or "").strip()
            return (element.text or "").strip()
    return ""


def parse_subscription(body: bytes) -> tuple[str, int, str] | None:
    """Client-IP-Address, ReplyPort y ReplyPath, o None si falta alguno o no vale."""
    try:
        root = ET.fromstring(body)
        ip = _field(root, "Client-IP-Address")
        port = int(_field(root, "ReplyPort"))
        path = _field(root, "ReplyPath")
        socket.inet_aton(ip)
    except (ET.ParseError, ValueError, OSError):
        return None
    if ip.count(".") != 3 or not 0 < port < 65536 or not path:
        return None
    if not path.startswith("/"):
        path = "/" + path
    return ip, port, path


def subscription_response(operation: str, active: bool) -> bytes:
    root = ET.Element(f"{CIS_SERVICE}.{operation}Response")
    _value(root, "Active", "true" if active else "false")
    return _document(root)


def post_notification(url: str, body: bytes, timeout: float = NOTIFY_TIMEOUT_S) -> tuple[int, str]:
    """POST del AllData al suscriptor. Devuelve (estado HTTP, error); estado 0 si no hubo respuesta."""
    request = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": "text/xml; charset=utf-8"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            return int(response.status), ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return 0, str(getattr(exc, "reason", exc))


def service_info(ip: str, port: int = CIS_PORT) -> ServiceInfo:
    return ServiceInfo(
        CIS_TYPE,
        CIS_NAME,
        port=port,
        weight=0,
        priority=0,
        properties={"ver": CIS_VERSION},
        server=ip + ".",
        addresses=[socket.inet_aton(ip)],
    )


class CisServer:
    """HTTP en ip:puerto.

    - GetAllData por GET y por POST.
    - SubscribeAllData y UnsubscribeAllData por POST.
    - Notifica el AllData a cada suscriptor al suscribirse y cada vez que cambian los datos.
    - El resto es 404.
    """

    def __init__(
        self,
        host: str,
        port: int,
        data: CisData,
        events: queue.Queue[CisRequest],
        accept_subscriptions: bool = True,
        sender=post_notification,
        notify_delay: float = NOTIFY_DELAY_S,
    ):
        self.host = host
        self.events = events
        self._lock = threading.Lock()
        self._data = data
        self._accept = accept_subscriptions
        self._subscribers: dict[tuple[str, int, str], CisSubscriber] = {}
        self._sender = sender
        self._notify_delay = notify_delay
        self._jobs: queue.Queue = queue.Queue()
        self._notifier = threading.Thread(target=self._notify_loop, daemon=True)
        self._notifier.start()
        try:
            self.httpd = ThreadingHTTPServer((host, port), self._handler())
        except OSError:
            self._jobs.put(None)
            raise
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    def set_data(self, data: CisData) -> None:
        with self._lock:
            changed = data != self._data
            self._data = data
        if changed:
            self.notify()

    def data(self) -> CisData:
        with self._lock:
            return self._data

    def set_accept_subscriptions(self, accept: bool) -> None:
        with self._lock:
            self._accept = accept

    def subscribers(self) -> tuple[CisSubscriber, ...]:
        with self._lock:
            return tuple(self._subscribers.values())

    def remove(self, key: tuple[str, int, str]) -> bool:
        with self._lock:
            return self._subscribers.pop(key, None) is not None

    def notify(self, key: tuple[str, int, str] | None = None, delay: float = 0.0) -> None:
        """Encola una notificación a un suscriptor, o a todos con key=None."""
        self._jobs.put((time.monotonic() + delay, key))

    def close(self) -> None:
        self._jobs.put(None)
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        # Un envío en curso puede tardar hasta NOTIFY_TIMEOUT_S; el hilo es daemon y no se espera tanto.
        self._notifier.join(timeout=1)

    def _subscribe(self, body: bytes) -> tuple[bool, str]:
        target = parse_subscription(body)
        if target is None:
            return False, "petición no válida"
        with self._lock:
            if not self._accept:
                return False, "suscripciones desactivadas"
            renewed = target in self._subscribers
            if not renewed:
                self._subscribers[target] = CisSubscriber(*target, since=time.time())
        # También al renovar: quien se vuelve a suscribir con la misma dirección puede
        # haberse reiniciado y no tener datos (el .55 reinicia y repite IP, puerto y ruta).
        self.notify(target, self._notify_delay)
        if renewed:
            return True, "ya suscrito, renovado; se envían los datos actuales"
        return True, "suscriptor nuevo"

    def _unsubscribe(self, body: bytes) -> tuple[bool, str]:
        target = parse_subscription(body)
        if target is None:
            return False, "petición no válida"
        if self.remove(target):
            return True, "baja"
        return False, "no estaba suscrito"

    def _notify_loop(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            due, key = job
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            with self._lock:
                if key is None:
                    targets = list(self._subscribers.values())
                else:
                    found = self._subscribers.get(key)
                    targets = [found] if found is not None else []
                data = self._data
            for subscriber in targets:
                self._send(subscriber, data)

    def _send(self, subscriber: CisSubscriber, data: CisData) -> None:
        status, error = self._sender(subscriber.url, build_all_data(data))
        ok = 200 <= status < 300
        result = str(status) if ok else (error or f"HTTP {status}")
        removed = False
        with self._lock:
            current = self._subscribers.get(subscriber.key)
            if current is not None:
                failures = 0 if ok else current.failures + 1
                if failures >= MAX_FAILURES:
                    del self._subscribers[subscriber.key]
                    removed = True
                else:
                    self._subscribers[subscriber.key] = replace(
                        current, last_when=time.time(), last_result=result, failures=failures
                    )
        stop = current_stop(data)
        detail = "" if ok else f"fallo: {result}"
        if removed:
            detail += f"; quitado tras {MAX_FAILURES} fallos seguidos"
        self.events.put(
            CisRequest(
                time.time(),
                subscriber.ip,
                subscriber.port,
                "Notificación",
                subscriber.path,
                status,
                data.current_index,
                stop.ref if stop else "",
                detail,
            )
        )

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._answer(b"")

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                self._answer(self.rfile.read(length) if length else b"")

            def _answer(self, request_body: bytes) -> None:
                path = self.path.split("?", 1)[0].rstrip("/")
                detail = ""
                # Una sola copia: el registro anota la parada que se sirvió, aunque cambie a la vez.
                data = server.data()
                if path == f"/{CIS_SERVICE}/GetAllData":
                    body, status = build_all_data(data), 200
                elif self.command == "POST" and path == f"/{CIS_SERVICE}/SubscribeAllData":
                    active, reason = server._subscribe(request_body)
                    body, status = subscription_response("SubscribeAllData", active), 200
                    detail = f"Active={'true' if active else 'false'}: {reason}"
                elif self.command == "POST" and path == f"/{CIS_SERVICE}/UnsubscribeAllData":
                    active, reason = server._unsubscribe(request_body)
                    body, status = subscription_response("UnsubscribeAllData", active), 200
                    detail = f"Active={'true' if active else 'false'}: {reason}"
                else:
                    body, status = b"", 404
                self.send_response(status)
                if body:
                    self.send_header("Content-Type", "text/xml; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)
                stop = current_stop(data)
                server.events.put(
                    CisRequest(
                        time.time(),
                        self.client_address[0],
                        int(self.client_address[1]),
                        self.command,
                        self.path,
                        status,
                        data.current_index,
                        stop.ref if stop else "",
                        detail,
                    )
                )

            def log_message(self, fmt: str, *args) -> None:
                return

        return Handler


class CisAnnouncement:
    """Anuncio del CIS en el publicador mDNS compartido (o en uno propio si no se da)."""

    def __init__(self, ip: str, port: int, publisher: MdnsPublisher | None = None):
        self._own = publisher is None
        self._publisher = publisher or MdnsPublisher(ip)
        self._info = service_info(ip, port)
        try:
            self._publisher.register(self._info)
        except Exception:
            if self._own:
                self._publisher.close()
            raise

    def close(self) -> None:
        try:
            self._publisher.unregister(self._info)
        finally:
            if self._own:
                self._publisher.close()


@dataclass
class CisService:
    """Servidor y anuncio juntos, para arrancar y parar de una vez."""

    ip: str
    port: int
    data: CisData
    events: queue.Queue[CisRequest]
    accept_subscriptions: bool = True
    publisher: MdnsPublisher | None = None
    server: CisServer | None = field(default=None, init=False)
    announcement: CisAnnouncement | None = field(default=None, init=False)

    def start(self) -> None:
        self.server = CisServer(self.ip, self.port, self.data, self.events, self.accept_subscriptions)
        try:
            self.announcement = CisAnnouncement(self.ip, self.server.port, self.publisher)
        except Exception:
            self.server.close()
            self.server = None
            raise

    def set_data(self, data: CisData) -> None:
        self.data = data
        if self.server is not None:
            self.server.set_data(data)

    def set_accept_subscriptions(self, accept: bool) -> None:
        self.accept_subscriptions = accept
        if self.server is not None:
            self.server.set_accept_subscriptions(accept)

    def subscribers(self) -> tuple[CisSubscriber, ...]:
        return self.server.subscribers() if self.server is not None else ()

    def remove(self, key: tuple[str, int, str]) -> bool:
        return self.server.remove(key) if self.server is not None else False

    def notify(self, key: tuple[str, int, str] | None = None) -> None:
        if self.server is not None:
            self.server.notify(key)

    def close(self) -> None:
        announcement, server = self.announcement, self.server
        self.announcement = self.server = None
        try:
            if announcement is not None:
                announcement.close()
        finally:
            if server is not None:
                server.close()

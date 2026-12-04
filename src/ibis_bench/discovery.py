"""Descubrimiento DNS-SD. El hilo de zeroconf solo llena una cola."""

from __future__ import annotations

import queue

from zeroconf import ServiceBrowser, ServiceListener, Zeroconf

from ibis_bench.model import SERVICE_TYPES, DiscoveryEvent, ServiceRecord


def choose_ipv4(addresses: list[str]) -> str | None:
    v4 = [addr for addr in addresses if addr and ":" not in addr]
    usable = [addr for addr in v4 if not addr.startswith("169.254.")]
    if usable:
        return usable[0]
    return v4[0] if v4 else None


def parse_instance(name: str) -> tuple[str | None, str]:
    instance = name.split("._", 1)[0]
    for service in sorted(
        ("DeviceManagementService", "PassengerCountingService", "DoorStateService"),
        key=len,
        reverse=True,
    ):
        if instance == service:
            return service, ""
        prefix = service + "_"
        if instance.startswith(prefix):
            return service, instance[len(prefix) :]
    return None, instance


def txt_dict(properties: dict | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in (properties or {}).items():
        if isinstance(key, bytes):
            key = key.decode("utf-8", "replace")
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        elif value is None:
            value = ""
        out[str(key)] = str(value)
    return out


def addresses_of(info) -> list[str]:
    if hasattr(info, "parsed_addresses"):
        return [str(addr) for addr in info.parsed_addresses()]
    found: list[str] = []
    for raw in getattr(info, "addresses", None) or []:
        if isinstance(raw, str):
            found.append(raw)
        elif isinstance(raw, (bytes, bytearray)) and len(raw) == 4:
            found.append(".".join(str(part) for part in raw))
    single = getattr(info, "address", None)
    if not found and isinstance(single, (bytes, bytearray)) and len(single) == 4:
        found.append(".".join(str(part) for part in single))
    return found


def ipv4_addresses(addresses: list[str]) -> tuple[str, ...]:
    return tuple(addr for addr in addresses if addr and ":" not in addr)


def interfaces_with_services(
    interfaces: list[tuple[str, str]],
    seen: dict[str, set[str]],
) -> list[tuple[str, str]]:
    active = {ip for ip, names in seen.items() if ip and names}
    listed = [(name, ip) for name, ip in interfaces if ip in active]
    known = {ip for _, ip in listed}
    for ip in active:
        if ip not in known:
            listed.append((ip, ip))
    return listed


def detail_rows(record: ServiceRecord) -> list[tuple[str, str]]:
    rows = [("Servicio", record.type_), ("Nombre", record.name)]
    addresses = record.addresses or ((record.ipv4,) if record.ipv4 else ())
    if addresses:
        rows.extend(("Dirección IP", addr) for addr in addresses)
    else:
        rows.append(("Dirección IP", "sin IPv4"))
    rows.append(("Puerto", str(record.port) if record.port else "sin puerto"))
    if record.txt:
        rows.extend(record.txt.items())
    else:
        rows.append(("Datos TXT", ""))
    return rows


def service_record(type_: str, name: str, info) -> ServiceRecord:
    service, device = parse_instance(name)
    if info is None:
        return ServiceRecord(name, type_, service, device, None, 0, {}, False)
    addresses = ipv4_addresses(addresses_of(info))
    ipv4 = choose_ipv4(list(addresses))
    http = "_ibisip_http._tcp" in type_ and ipv4 is not None
    return ServiceRecord(
        name=name,
        type_=type_,
        service=service,
        device=device,
        ipv4=ipv4,
        port=int(getattr(info, "port", 0) or 0),
        txt=txt_dict(getattr(info, "properties", None)),
        http=http,
        addresses=addresses,
    )


class _Listener(ServiceListener):
    def __init__(self, owner: "Browser", local_ip: str):
        self.owner = owner
        self.local_ip = local_ip

    def add_service(self, zeroconf, type_: str, name: str) -> None:
        info = zeroconf.get_service_info(type_, name, timeout=3000)
        record = service_record(type_, name, info)
        self.owner.events.put(DiscoveryEvent("added", name, type_, record, self.local_ip))

    def remove_service(self, zeroconf, type_: str, name: str) -> None:
        self.owner.events.put(DiscoveryEvent("removed", name, type_, None, self.local_ip))

    def update_service(self, zeroconf, type_: str, name: str) -> None:
        self.add_service(zeroconf, type_, name)


class Browser:
    """Una búsqueda por interfaz, para saber en cuál apareció cada servicio."""

    def __init__(self, interfaces: list[str] | None = None):
        self.events: queue.Queue[DiscoveryEvent] = queue.Queue()
        self._opened: list[tuple[Zeroconf, list[ServiceBrowser]]] = []
        targets = [ip for ip in (interfaces or []) if ip]
        if not targets:
            targets = [""]
        failures: list[str] = []
        for ip in targets:
            try:
                zeroconf = Zeroconf(interfaces=[ip]) if ip else Zeroconf()
            except Exception as exc:
                failures.append(str(exc))
                continue
            listener = _Listener(self, ip)
            browsers = [ServiceBrowser(zeroconf, service, listener) for service in SERVICE_TYPES]
            self._opened.append((zeroconf, browsers))
        if not self._opened:
            raise OSError(failures[-1] if failures else "sin interfaces")

    def close(self) -> None:
        for zeroconf, browsers in self._opened:
            for browser in browsers:
                browser.cancel()
            zeroconf.close()
        self._opened.clear()

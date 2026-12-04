"""Descubrimiento del TimeService y sincronización SNTP de ibis_sntp_discover_sync_v2.py."""

from __future__ import annotations

import queue
import socket
import struct
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from zeroconf import ServiceBrowser, ServiceListener, Zeroconf

from ibis_bench.discovery import addresses_of, choose_ipv4, txt_dict

TIME_SERVICE_TYPE = "_ibisip_udp._udp.local."
# VDV 301-2-10 (TimeService V1.0) names the TXT key "sntp-server"; "sntp-host" is kept for older announcers.
SNTP_ADDRESS_KEYS = ("sntp-server", "sntp-host")
NTP_DELTA = 2_208_988_800
POLL_INTERVALS = {4: 16, 6: 64, 10: 1024, 12: 4096, 14: 16384}


@dataclass
class TimeSighting:
    name: str
    type_: str
    ip: str
    port: int
    txt: dict[str, str]
    sntp_host: str
    sntp_port: int


@dataclass
class SntpReply:
    poll: int
    polling_interval: int
    receive_ntp: int
    human: str
    peer_ip: str
    peer_port: int


@dataclass
class SyncResult:
    ok: bool
    lines: list[str]
    human: str = ""
    interval: int = 1024
    offset: float | None = None
    peer: str = ""


@dataclass
class TimeEvent:
    kind: str
    name: str
    sighting: TimeSighting | None = None


def ntp_to_human(ntp_timestamp: int) -> str:
    ntp_seconds = ntp_timestamp >> 32
    unix_timestamp = ntp_seconds - NTP_DELTA
    moment = datetime.fromtimestamp(unix_timestamp, timezone.utc)
    return moment.strftime("%H%M%S%d%m%Y")


def create_sntp_packet(when: float | None = None) -> bytes:
    transmit = int((time.time() if when is None else when) + NTP_DELTA)
    return struct.pack(
        "!B B b b 3I 4Q",
        (0 << 6) | (4 << 3) | 3,
        0,
        4,
        -20,
        0,
        0,
        0,
        0,
        0,
        0,
        transmit,
    )


def polling_from_poll(poll: int, current: int = 1024) -> int:
    return POLL_INTERVALS.get(poll, current)


def parse_sntp_response(data: bytes, peer: tuple[str, int], current_interval: int = 1024) -> SntpReply:
    unpacked = struct.unpack("!B B b b I I 4s Q Q Q Q", data[:48])
    poll = unpacked[2]
    receive = unpacked[9]
    return SntpReply(
        poll=poll,
        polling_interval=polling_from_poll(poll, current_interval),
        receive_ntp=receive,
        human=ntp_to_human(receive),
        peer_ip=peer[0],
        peer_port=int(peer[1]),
    )


def sntp_target(ip: str, port: int, txt: dict[str, str]) -> tuple[str, int]:
    host = next((txt[key].strip() for key in SNTP_ADDRESS_KEYS if (txt.get(key) or "").strip()), "")
    return (host or ip), (port or 123)


def sync_once(ip: str, port: int, interval: int) -> SyncResult:
    packet = create_sntp_packet()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    try:
        sock.sendto(packet, (ip, port))
        data, address = sock.recvfrom(128)
    except socket.timeout:
        return SyncResult(False, [f"Error: tiempo de espera agotado para {ip}:{port}"])
    except OSError as exc:
        return SyncResult(False, [f"Error SNTP {ip}:{port}: {exc}"])
    finally:
        sock.close()
    if len(data) < 48:
        return SyncResult(False, [f"Respuesta corta desde {address[0]}:{address[1]} ({len(data)} bytes)"])
    try:
        reply = parse_sntp_response(data, (address[0], address[1]), interval)
    except (struct.error, ValueError, OSError) as exc:
        return SyncResult(False, [f"Error al desempaquetar la respuesta de {address[0]}: {exc}"])
    human = reply.human
    lines = [
        f"Respuesta recibida desde: {reply.peer_ip}:{reply.peer_port}",
        f"NTP recibido: {human}",
    ]
    offset = (reply.receive_ntp >> 32) - NTP_DELTA - time.time()
    return SyncResult(True, lines, human, reply.polling_interval, offset, f"{reply.peer_ip}:{reply.peer_port}")


def sighting_from(type_: str, name: str, info) -> TimeSighting | None:
    if info is None:
        return None
    txt = txt_dict(getattr(info, "properties", None))
    ip = choose_ipv4(list(addresses_of(info))) or ""
    port = int(getattr(info, "port", 0) or 0)
    host, sntp_port = sntp_target(ip, port, txt)
    return TimeSighting(name, type_, ip, port, txt, host, sntp_port)


class _Listener(ServiceListener):
    def __init__(self, owner: "TimeBrowser"):
        self.owner = owner

    def add_service(self, zeroconf, type_: str, name: str) -> None:
        info = zeroconf.get_service_info(type_, name, timeout=3000)
        self.owner.events.put(TimeEvent("added", name, sighting_from(type_, name, info)))

    def remove_service(self, zeroconf, type_: str, name: str) -> None:
        self.owner.events.put(TimeEvent("removed", name))

    def update_service(self, zeroconf, type_: str, name: str) -> None:
        self.add_service(zeroconf, type_, name)


class TimeBrowser:
    def __init__(self, interface: str | None = None):
        self.events: queue.Queue[TimeEvent] = queue.Queue()
        self._zc = Zeroconf(interfaces=[interface]) if interface else Zeroconf()
        listener = _Listener(self)
        self._browser = ServiceBrowser(self._zc, TIME_SERVICE_TYPE, listener)

    def close(self) -> None:
        self._browser.cancel()
        self._zc.close()

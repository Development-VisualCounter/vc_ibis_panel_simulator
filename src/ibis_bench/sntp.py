"""Anuncio mDNS TimeService._ibisip_udp y servidor SNTP en UDP/123."""

from __future__ import annotations

import queue
import socket
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from zeroconf import ServiceInfo

from ibis_bench.mdns import MdnsPublisher

SNTP_TYPE = "_ibisip_udp._udp.local."
SNTP_NAME = "TimeService._ibisip_udp._udp.local."
SNTP_PORT = 123
NTP_DELTA = 2_208_988_800
# Campo Poll de SNTP: exponente de 2, de 4 (16 s) a 17 (unas 36 h). Un servidor normal copia el de la petición
# (RFC 4330); POLL_COPY lo deja así, y cualquier otro valor es el que el banco pone por su cuenta.
POLL_COPY = 0
POLL_VALUES = range(4, 18)


@dataclass(frozen=True)
class SntpEvent:
    direction: str
    ip: str
    port: int
    local_ip: str
    packet: bytes
    when: float


def outbound_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def service_info(ip: str) -> ServiceInfo:
    return ServiceInfo(
        SNTP_TYPE,
        SNTP_NAME,
        port=SNTP_PORT,
        weight=0,
        priority=0,
        properties={"ver": "2.1", "sntp-server": ip, "timezone": "UTC+1"},
        server=ip + ".",
        addresses=[socket.inet_aton(ip)],
    )


def ntp_timestamp(when: float) -> bytes:
    seconds = int(when) + NTP_DELTA
    fraction = int((when - int(when)) * 2**32) & 0xFFFFFFFF
    return struct.pack("!II", seconds & 0xFFFFFFFF, fraction)


def format_ntp(raw: bytes) -> str:
    if len(raw) != 8:
        return raw.hex()
    seconds, fraction = struct.unpack("!II", raw)
    if seconds < NTP_DELTA:
        return raw.hex()
    unix = seconds - NTP_DELTA + fraction / 2**32
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M:%S")


def poll_text(poll: int) -> str:
    """'10 → 1024 s (17 min)'; fuera del rango de la norma, solo el número."""
    if poll not in POLL_VALUES:
        return str(poll)
    seconds = 2**poll
    if seconds < 120:
        return f"{poll} → {seconds} s"
    if seconds < 7200:
        return f"{poll} → {seconds} s ({seconds / 60:.0f} min)"
    return f"{poll} → {seconds} s ({seconds / 3600:.0f} h)"


def describe(packet: bytes) -> str:
    if len(packet) < 48:
        return f"paquete de {len(packet)} bytes"
    version = (packet[0] >> 3) & 0x07
    mode = packet[0] & 0x07
    mode_name = {3: "cliente", 4: "servidor"}.get(mode, str(mode))
    return f"VN{version} {mode_name} estrato {packet[1]} tx {format_ntp(packet[40:48])} POLL {poll_text(packet[2])}"


def build_response(request: bytes, received: float, transmit: float, poll: int = POLL_COPY) -> bytes:
    version = (request[0] >> 3) & 0x07
    if version not in (3, 4):
        version = 4
    packet = bytearray(48)
    packet[0] = (version << 3) | 4
    packet[1] = 1
    packet[2] = poll if poll in POLL_VALUES else request[2]
    packet[3] = (-20) & 0xFF
    packet[12:16] = b"LOCL"
    packet[16:24] = ntp_timestamp(transmit)
    packet[24:32] = request[40:48]
    packet[32:40] = ntp_timestamp(received)
    packet[40:48] = ntp_timestamp(transmit)
    return bytes(packet)


class SntpServer:
    def __init__(
        self, host: str, events: queue.Queue[SntpEvent], port: int = SNTP_PORT, poll: int = POLL_COPY
    ):
        self.host = host
        # Se puede cambiar con el servidor en marcha: vale desde la siguiente respuesta.
        self.poll = poll
        self.events = events
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.settimeout(0.5)
        try:
            self._sock.bind((host, port))
        except OSError:
            self._sock.close()
            raise
        self.port = int(self._sock.getsockname()[1])
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break
            received = time.time()
            ip, remote_port = addr[0], int(addr[1])
            self.events.put(SntpEvent("Solicitud", ip, remote_port, self.host, data, received))
            if len(data) < 48:
                continue
            transmit = time.time()
            response = build_response(data, received, transmit, self.poll)
            try:
                self._sock.sendto(response, addr)
            except OSError:
                break
            self.events.put(SntpEvent("Respuesta", ip, remote_port, self.host, response, transmit))


class SntpAnnouncement:
    """Anuncio de TimeService en el publicador mDNS compartido (o en uno propio si no se da)."""

    def __init__(self, ip: str, publisher: MdnsPublisher | None = None):
        self._own = publisher is None
        self._publisher = publisher or MdnsPublisher(ip)
        self._info = service_info(ip)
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


def windows_time_state(output: str) -> int | None:
    for line in output.splitlines():
        head, separator, tail = line.partition(":")
        if not separator or head.strip().upper() not in {"STATE", "ESTADO"}:
            continue
        token = tail.strip().split(" ", 1)[0]
        if token.isdigit():
            return int(token)
    return None


def _windows_time_query() -> str:
    completed = subprocess.run(["sc.exe", "query", "w32time"], capture_output=True)
    return (completed.stdout or b"").decode("oem", errors="replace")


def windows_time_running() -> bool:
    # 2 inicio, 3 parada, 4 en ejecución. En esos estados el puerto 123 sigue ocupado.
    return windows_time_state(_windows_time_query()) in {2, 3, 4}


def stop_windows_time() -> bool:
    completed = subprocess.run(["sc.exe", "stop", "w32time"], capture_output=True)
    return completed.returncode == 0


def start_windows_time() -> None:
    subprocess.run(["sc.exe", "start", "w32time"], capture_output=True)


def port_taken(exc: OSError) -> bool:
    winerror = getattr(exc, "winerror", None)
    return winerror in {10013, 10048} or exc.errno in {13, 48, 98, 10013, 10048}


def bind_error(exc: OSError) -> str:
    winerror = getattr(exc, "winerror", None)
    if winerror == 10048 or exc.errno in {48, 98, 10048}:
        return "el puerto UDP 123 ya está en uso"
    if winerror == 10013 or exc.errno in {13, 10013}:
        return "el puerto UDP 123 no se puede abrir con estos permisos"
    return str(exc)

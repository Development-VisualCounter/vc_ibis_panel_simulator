"""Emisor GNSSLocationService.Data por UDP multicast. El hilo no toca Qt."""

from __future__ import annotations

import math
import socket
import struct
import threading
from dataclasses import dataclass, replace

GNSS_GROUP = "224.85.85.85"
GNSS_PORT = 6004
METERS_PER_DEGREE = 111_320.0


@dataclass(frozen=True)
class GnssFix:
    latitude: float = 52.37670
    longitude: float = 9.74100
    speed_kmh: float = 0.0
    heading_deg: float = 90.0
    satellites: int = 7


@dataclass(frozen=True)
class GnssSettings:
    fix: GnssFix = GnssFix()
    interval_s: float = 1.0
    group: str = GNSS_GROUP
    port: int = GNSS_PORT


def with_position(settings: GnssSettings, fix: GnssFix) -> GnssSettings:
    """Los ajustes con la latitud y longitud de `fix`; el resto no cambia."""
    return replace(settings, fix=replace(settings.fix, latitude=fix.latitude, longitude=fix.longitude))


def resolve_dialog(
    shown: GnssSettings, chosen: GnssSettings, live: GnssFix | None
) -> tuple[GnssSettings, bool]:
    """Ajustes que quedan tras aceptar el diálogo y si hay que reiniciar la emisión.

    `shown` es lo que enseñaba el diálogo al abrirse (ya redondeado a sus decimales),
    `chosen` lo que tiene al aceptar y `live` la posición del emisor en ese momento
    (None si no emite). Si no se tocaron latitud ni longitud, el vehículo sigue desde
    su posición exacta, sin el redondeo del diálogo ni lo que avanzó con él abierto.
    Si no se tocó nada, no hace falta reiniciar.
    """
    position_untouched = (chosen.fix.latitude, chosen.fix.longitude) == (shown.fix.latitude, shown.fix.longitude)
    if live is not None and position_untouched:
        chosen = with_position(chosen, live)
    restart = not (live is not None and chosen == with_position(shown, live))
    return chosen, restart


def _value(tag: str, text: object) -> str:
    return f"<{tag}><Value>{text}</Value></{tag}>"


def _coordinate(tag: str, degrees: float, positive: str, negative: str) -> str:
    direction = positive if degrees >= 0 else negative
    return f"<{tag}>{_value('Degree', f'{abs(degrees):.5f}')}{_value('Direction', direction)}</{tag}>"


def build_message(fix: GnssFix) -> bytes:
    return (
        "<GNSSLocationService.Data>"
        f"{_coordinate('latitude', fix.latitude, 'N', 'S')}"
        f"{_coordinate('longitude', fix.longitude, 'E', 'W')}"
        f"{_value('NumberOfSatellites', fix.satellites)}"
        "<SignalQuality>GPS</SignalQuality>"
        f"{_value('SpeedOverGround', f'{fix.speed_kmh:g}')}"
        "<GNSSType>GPS</GNSSType>"
        "<GNSSCoordinateSystem>WGS84</GNSSCoordinateSystem>"
        "</GNSSLocationService.Data>"
    ).encode("utf-8")


def advance(fix: GnssFix, seconds: float) -> GnssFix:
    if fix.speed_kmh <= 0:
        return fix
    meters = fix.speed_kmh / 3.6 * seconds
    heading = math.radians(fix.heading_deg)
    latitude = fix.latitude + meters * math.cos(heading) / METERS_PER_DEGREE
    longitude = fix.longitude + meters * math.sin(heading) / (
        METERS_PER_DEGREE * math.cos(math.radians(latitude))
    )
    return replace(fix, latitude=latitude, longitude=longitude)


class GnssEmitter:
    def __init__(self, interface_ip: str, settings: GnssSettings):
        self.interface_ip = interface_ip
        self.settings = settings
        self._fix = settings.fix
        self._sent = 0
        self._error = ""
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            self._sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 1))
            self._sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            self._sock.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(interface_ip)
            )
        except OSError:
            self._sock.close()
            raise
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_speed(self, speed_kmh: float) -> None:
        with self._lock:
            self._fix = replace(self._fix, speed_kmh=speed_kmh)

    def position(self) -> GnssFix:
        """Posición actual: la del último envío más lo que haya avanzado desde entonces."""
        with self._lock:
            return self._fix

    def status(self) -> tuple[GnssFix, int, str]:
        with self._lock:
            return self._fix, self._sent, self._error

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._sock.close()

    def _run(self) -> None:
        target = (self.settings.group, self.settings.port)
        interval = max(self.settings.interval_s, 0.1)
        while not self._stop.is_set():
            with self._lock:
                fix = self._fix
            try:
                self._sock.sendto(build_message(fix), target)
            except OSError as exc:
                with self._lock:
                    self._error = str(exc)
            else:
                with self._lock:
                    self._sent += 1
                    self._error = ""
            if self._stop.wait(interval):
                return
            with self._lock:
                self._fix = advance(self._fix, interval)

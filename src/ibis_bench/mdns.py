"""Publicador mDNS del banco: un solo Zeroconf por IP para todos los servicios que anuncia.

Por qué existe: los sockets mDNS se crean con la pertenencia al grupo 224.0.0.251 en
la interfaz elegida. Si la interfaz se cae y vuelve (el .55 se reinicia por un cable
directo, o el PC entra en espera), Windows deja esos sockets sin recibir las consultas.
El anuncio inicial ya había salido, pero el banco deja de contestar a las consultas
posteriores y un equipo que arranca después no encuentra nada.

El publicador se comprueba a sí mismo: cada `check_interval` segundos envía por esa
interfaz una consulta mDNS de respuesta unicast para uno de sus servicios. Si no se
contesta a sí mismo dos veces seguidas, crea un Zeroconf nuevo, vuelve a registrar y
anunciar los servicios y cierra el anterior sin enviar bajas.
"""

from __future__ import annotations

import queue
import socket
import threading
import time
from dataclasses import dataclass

from zeroconf import DNSIncoming, DNSOutgoing, DNSQuestion, IPVersion, ServiceInfo, Zeroconf, const

MDNS_GROUP = "224.0.0.251"
MDNS_PORT = 5353
CHECK_INTERVAL_S = 5.0
CHECK_TIMEOUT_S = 1.5
FAILURES_BEFORE_REBUILD = 2


@dataclass(frozen=True)
class MdnsEvent:
    when: float
    ip: str
    text: str


def self_query(ip: str, name: str, timeout: float = CHECK_TIMEOUT_S) -> bool:
    """Pregunta el SRV de `name` por la interfaz `ip` y espera la respuesta unicast."""
    question = DNSQuestion(name, const._TYPE_SRV, const._CLASS_IN)
    question.unicast = True
    out = DNSOutgoing(const._FLAGS_QR_QUERY)
    out.add_question(question)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((ip, 0))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sock.settimeout(0.2)
        for packet in out.packets():
            sock.sendto(packet, (MDNS_GROUP, MDNS_PORT))
        wanted = name.lower()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, _addr = sock.recvfrom(9000)
            except socket.timeout:
                continue
            try:
                answer = DNSIncoming(data)
            except Exception:
                continue
            if not answer.is_query() and any(record.name.lower() == wanted for record in answer.answers()):
                return True
        return False
    except OSError:
        return False
    finally:
        sock.close()


class MdnsPublisher:
    def __init__(
        self,
        ip: str,
        events: queue.Queue[MdnsEvent] | None = None,
        check_interval: float = CHECK_INTERVAL_S,
        checker=self_query,
    ):
        self.ip = ip
        self.events = events
        self.rebuilds = 0
        self._checker = checker
        self._check_interval = check_interval
        self._lock = threading.RLock()
        self._infos: dict[str, ServiceInfo] = {}
        self._zc = self._new_zeroconf()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def _new_zeroconf(self) -> Zeroconf:
        return Zeroconf(interfaces=[self.ip], ip_version=IPVersion.V4Only)

    @property
    def zeroconf(self) -> Zeroconf:
        return self._zc

    def services(self) -> list[ServiceInfo]:
        with self._lock:
            return list(self._infos.values())

    def register(self, info: ServiceInfo) -> None:
        with self._lock:
            # Los tipos IBIS-IP llevan '_' (_ibisip_http, _ibisip_udp). El registro estricto lo rechaza.
            self._zc.register_service(info, strict=False)
            self._infos[info.name] = info

    def unregister(self, info: ServiceInfo) -> None:
        with self._lock:
            if self._infos.pop(info.name, None) is None:
                return
            self._zc.unregister_service(info)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=self._check_interval + CHECK_TIMEOUT_S + 1)
        with self._lock:
            self._infos.clear()
            # close() envía las bajas de lo que quede registrado.
            self._zc.close()

    def check(self) -> bool | None:
        """True si el publicador contesta a una consulta propia; None si no hay nada que comprobar."""
        services = self.services()
        if not services:
            return None
        return self._checker(self.ip, services[0].name)

    def rebuild(self, reason: str) -> None:
        with self._lock:
            infos = list(self._infos.values())
            old = self._zc
            # Primero el Zeroconf nuevo: si la interfaz aún no ha vuelto falla aquí,
            # el viejo queda intacto y se reintenta en la siguiente comprobación.
            fresh = self._new_zeroconf()
            # Quitar del registro viejo sin enviar bajas: el equipo no debe ver Removed.
            done = threading.Event()

            def _forget() -> None:
                old.registry.async_remove(infos)
                done.set()

            if infos:
                old.loop.call_soon_threadsafe(_forget)
                done.wait(2)
            try:
                old.close()
            except Exception:
                pass
            self._zc = fresh
            for info in infos:
                self._zc.register_service(info, strict=False)
            self.rebuilds += 1
        self._emit(f"mDNS reconstruido en {self.ip} ({reason}); servicios anunciados de nuevo: "
                   + ", ".join(info.name for info in infos))

    def _watch(self) -> None:
        failures = 0
        while not self._stop.wait(self._check_interval):
            try:
                ok = self.check()
            except Exception:
                ok = False
            if ok is None or ok:
                failures = 0
                continue
            failures += 1
            if failures < FAILURES_BEFORE_REBUILD:
                continue
            failures = 0
            try:
                self.rebuild(f"no contesta a consultas mDNS {FAILURES_BEFORE_REBUILD} veces seguidas")
            except Exception as exc:
                self._emit(f"mDNS: no se pudo reconstruir en {self.ip}: {exc}")

    def _emit(self, text: str) -> None:
        if self.events is not None:
            self.events.put(MdnsEvent(time.time(), self.ip, text))

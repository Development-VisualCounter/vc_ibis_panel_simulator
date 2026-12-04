"""El publicador mDNS contesta a consultas posteriores al registro y se rehace si deja de hacerlo.

Necesitan una interfaz IPv4 real (no 127.0.0.1 ni 169.254.x.x); si no la hay, se saltan.
"""

import socket
import threading
import time

import pytest
from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, Zeroconf

from ibis_bench.mdns import MdnsPublisher
from ibis_bench.net import list_interfaces

TYPE = "_ibisip_udp._udp.local."


def _lan_ip() -> str | None:
    for _name, ip in list_interfaces():
        if ip and not ip.startswith(("127.", "169.254.")):
            return ip
    return None


IP = _lan_ip()
pytestmark = pytest.mark.skipif(IP is None, reason="sin interfaz IPv4 de red")


def _info(tag: str) -> ServiceInfo:
    name = f"BancoTest{tag}{int(time.time() * 1000) % 100000}.{TYPE}"
    return ServiceInfo(
        TYPE, name, port=9, properties={"ver": "test"}, server="bancotest.local.", addresses=[socket.inet_aton(IP)]
    )


class Watcher:
    def __init__(self):
        self.added = set()
        self.removed = set()
        self.changed = threading.Event()

    def add_service(self, zc, type_, name):
        self.added.add(name)
        self.changed.set()

    def update_service(self, zc, type_, name):
        pass

    def remove_service(self, zc, type_, name):
        self.removed.add(name)
        self.changed.set()


def _late_browser_finds(name: str, seconds: float = 6.0) -> bool:
    """Un browser nuevo, sin caché, que empieza a buscar después del registro."""
    zc = Zeroconf(interfaces=[IP], ip_version=IPVersion.V4Only)
    watcher = Watcher()
    try:
        ServiceBrowser(zc, TYPE, watcher)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and name not in watcher.added:
            time.sleep(0.1)
        return name in watcher.added
    finally:
        zc.close()


def _drop_membership(publisher: MdnsPublisher) -> None:
    """Lo que le pasa al socket cuando la interfaz se cae y vuelve: deja de estar en el grupo."""
    listen = publisher.zeroconf.engine._listen_transport.sock
    listen.setsockopt(
        socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP, socket.inet_aton("224.0.0.251") + socket.inet_aton(IP)
    )


def test_a_browser_that_starts_after_registration_finds_the_service():
    publisher = MdnsPublisher(IP, check_interval=3600)
    info = _info("Late")
    try:
        publisher.register(info)
        time.sleep(3)  # pasan los anuncios iniciales
        assert publisher.check() is True
        assert _late_browser_finds(info.name)
    finally:
        publisher.close()


def test_losing_the_multicast_membership_is_detected_and_repaired():
    publisher = MdnsPublisher(IP, check_interval=3600)
    info = _info("Lost")
    try:
        publisher.register(info)
        _drop_membership(publisher)
        assert publisher.check() is False
        assert not _late_browser_finds(info.name, seconds=3)
        publisher.rebuild("prueba")
        assert publisher.rebuilds == 1
        assert publisher.check() is True
        assert _late_browser_finds(info.name)
    finally:
        publisher.close()


def test_the_watch_thread_rebuilds_on_its_own():
    publisher = MdnsPublisher(IP, check_interval=0.3)
    info = _info("Watch")
    try:
        publisher.register(info)
        _drop_membership(publisher)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and publisher.rebuilds == 0:
            time.sleep(0.1)
        assert publisher.rebuilds >= 1
        assert _late_browser_finds(info.name)
    finally:
        publisher.close()


def test_rebuild_sends_no_goodbye_but_unregister_does():
    zc = Zeroconf(interfaces=[IP], ip_version=IPVersion.V4Only)
    watcher = Watcher()
    ServiceBrowser(zc, TYPE, watcher)
    publisher = MdnsPublisher(IP, check_interval=3600)
    info = _info("Bye")
    try:
        publisher.register(info)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and info.name not in watcher.added:
            time.sleep(0.1)
        assert info.name in watcher.added
        publisher.rebuild("prueba")
        time.sleep(1.5)
        assert info.name not in watcher.removed, "la reconstrucción no debe dar de baja el servicio"
        publisher.unregister(info)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and info.name not in watcher.removed:
            time.sleep(0.1)
        assert info.name in watcher.removed
    finally:
        publisher.close()
        zc.close()

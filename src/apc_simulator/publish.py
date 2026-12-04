"""Anuncio mDNS de ibis_apc_publish.py."""

from __future__ import annotations

import socket

from zeroconf import ServiceInfo, Zeroconf

SERVICE_TYPE = "_ibisip_http._tcp.local."
DEFAULT_HOSTNAME = "APC-1"
DEFAULT_PORT = 8080


def outbound_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def apc_service_info(ip: str, hostname: str = DEFAULT_HOSTNAME, port: int = DEFAULT_PORT) -> ServiceInfo:
    return ServiceInfo(
        SERVICE_TYPE,
        "PassengerCountingService." + SERVICE_TYPE,
        port=port,
        weight=0,
        priority=0,
        properties={"version": "2.1"},
        server=f"{hostname}.local.",
        addresses=[socket.inet_aton(ip)],
    )


class Publisher:
    def __init__(self, ip: str, hostname: str = DEFAULT_HOSTNAME, port: int = DEFAULT_PORT):
        self.ip = ip
        self.hostname = hostname
        self.port = port
        self._zc = Zeroconf(interfaces=[ip])
        self.info = apc_service_info(ip, hostname, port)
        try:
            # _ibisip_http lleva '_'. En modo estricto zeroconf solo admite
            # letras, dígitos y guiones, y el anuncio no sale.
            self._zc.register_service(self.info, strict=False)
        except Exception:
            self._zc.close()
            raise

    def close(self) -> None:
        try:
            self._zc.unregister_service(self.info)
        finally:
            self._zc.close()

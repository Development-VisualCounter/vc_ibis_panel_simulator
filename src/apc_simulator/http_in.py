"""Recibe lo que llega por TCP al puerto del anuncio y lo deja en una cola."""

from __future__ import annotations

import queue
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from apc_simulator.door_http import ReplySettings, http_bytes, serve


@dataclass(frozen=True)
class Arrival:
    ip: str
    port: int
    payload: str
    response: str = ""
    notes: tuple[str, ...] = ()
    applied: ReplySettings | None = None


def content_length(head: bytes) -> int:
    for line in head.split(b"\r\n"):
        name, separator, value = line.partition(b":")
        if separator and name.lower().strip() == b"content-length":
            try:
                return max(0, int(value.strip()))
            except ValueError:
                return 0
    return 0


def read_request(conn: socket.socket, limit: int = 65536) -> bytes:
    conn.settimeout(2)
    data = b""
    while b"\r\n\r\n" not in data and len(data) < limit:
        chunk = conn.recv(4096)
        if not chunk:
            return data
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    needed = content_length(head)
    while len(body) < needed and len(head) + 4 + len(body) < limit:
        chunk = conn.recv(4096)
        if not chunk:
            break
        body += chunk
    return head + (b"\r\n\r\n" + body if body or b"\r\n\r\n" in data else b"")


class PortListener:
    def __init__(
        self,
        port: int,
        events: queue.Queue[Arrival],
        host: str = "0.0.0.0",
        save_dir: Path | None = None,
        settings_of: Callable[[], ReplySettings] | None = None,
        apply_settings: Callable[[ReplySettings], None] | None = None,
    ):
        self.port = port
        self.events = events
        self.save_dir = save_dir
        self.settings_of = settings_of or ReplySettings
        self.apply_settings = apply_settings
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.settimeout(0.5)
        try:
            self._sock.bind((host, port))
            self._sock.listen(8)
        except OSError:
            self._sock.close()
            raise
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
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn, addr), daemon=True).start()

    def _handle(self, conn: socket.socket, addr: tuple) -> None:
        try:
            payload = read_request(conn)
            served = serve(payload, save_dir=self.save_dir, settings=self.settings_of())
            if served.applied is not None and self.apply_settings is not None:
                self.apply_settings(served.applied)
            conn.sendall(http_bytes(served))
            self.events.put(
                Arrival(
                    addr[0],
                    int(addr[1]),
                    payload.decode("utf-8", "replace"),
                    served.body,
                    served.notes,
                    served.applied,
                )
            )
        except OSError:
            return
        finally:
            conn.close()

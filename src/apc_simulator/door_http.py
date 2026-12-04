"""Respuestas HTTP de ibis_apc_server_v3.8.py."""

from __future__ import annotations

import html
import socket
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from pathlib import Path

CORE_HOST = "127.0.0.1"
CORE_PORT = 90


@dataclass(frozen=True)
class ReplySettings:
    door_id: str = "1"
    object_class: str = "Adult"
    entered: int = 0
    left: int = 0
    quality: str = "Regular"
    open_state: str = "SingleDoorOpen"
    operation_state: str = "Normal"
    accepted: bool = True
    error_text: str = ""
    use_core: bool = False


@dataclass(frozen=True)
class Served:
    status: int
    body: str
    notes: tuple[str, ...] = ()
    applied: ReplySettings | None = None


class ReplyHolder:
    def __init__(self, value: ReplySettings | None = None) -> None:
        self._lock = threading.Lock()
        self._value = value or ReplySettings()

    def get(self) -> ReplySettings:
        with self._lock:
            return self._value

    def set(self, value: ReplySettings) -> None:
        with self._lock:
            self._value = value


def core_command(command: str, host: str = CORE_HOST, port: int = CORE_PORT, timeout: float = 2.0) -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        sock.sendall(command.encode("ascii") + b"\n\x00")
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            if len(data) >= 2 and data[-2:] == b"\n\x00":
                break
        return data.decode("latin-1")
    finally:
        sock.close()


def _stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+02:00", time.localtime())


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _value_text(element: ET.Element) -> str:
    for child in element:
        if _local(child.tag) == "Value":
            return (child.text or "").strip()
    return (element.text or "").strip()


def request_fields(payload: bytes) -> dict[str, str]:
    parts = payload.split(b"\r\n\r\n", 1)
    if len(parts) < 2 or not parts[1].strip():
        return {}
    try:
        root = ET.fromstring(parts[1])
    except ET.ParseError:
        return {}
    found: dict[str, str] = {}
    for node in root.iter():
        name = _local(node.tag)
        if name == "DoorID" and "door_id" not in found:
            found["door_id"] = _value_text(node)
        elif name == "ObjectClass" and "object_class" not in found:
            found["object_class"] = _value_text(node)
        elif name == "In" and "entered" not in found:
            found["entered"] = _value_text(node)
        elif name == "Out" and "left" not in found:
            found["left"] = _value_text(node)
        elif name == "CountQuality" and "quality" not in found:
            found["quality"] = _value_text(node)
    return found


def _apply_fields(settings: ReplySettings, fields: dict[str, str]) -> ReplySettings:
    entered = settings.entered
    left = settings.left
    if fields.get("entered", "").lstrip("-").isdigit():
        entered = int(fields["entered"])
    if fields.get("left", "").lstrip("-").isdigit():
        left = int(fields["left"])
    return replace(
        settings,
        door_id=fields.get("door_id") or settings.door_id,
        object_class=fields.get("object_class") or settings.object_class,
        entered=entered,
        left=left,
        quality=fields.get("quality", settings.quality),
    )


def _accepted(root: str, settings: ReplySettings) -> str:
    value = "true" if settings.accepted else "false"
    error = ""
    if not settings.accepted and settings.error_text:
        error = f"""
    <ErrorInformation>
      <Value>{html.escape(settings.error_text)}</Value>
    </ErrorInformation>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<{root}
  xmlns="http://www.w3.org/2001/XMLSchema"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <DataAcceptedResponseData>
    <TimeStamp>
      <Value>{_stamp()}</Value>
    </TimeStamp>
    <DataAccepted>
      <Value>{value}</Value>
    </DataAccepted>{error}
  </DataAcceptedResponseData>
</{root}>"""


def _counting(root: str, wrapper: str, settings: ReplySettings, door_id: str) -> str:
    quality = ""
    if settings.quality:
        quality = f"""
        <CountQuality>{html.escape(settings.quality)}</CountQuality>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<{root}
  xmlns="http://www.w3.org/2001/XMLSchema"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <{wrapper}>
    <TimeStamp>
      <Value>{_stamp()}</Value>
    </TimeStamp>
    <CountingData>
      <DoorID>
        <Value>{html.escape(door_id)}</Value>
      </DoorID>
      <Count>
        <ObjectClass>{html.escape(settings.object_class)}</ObjectClass>
        <In>
          <Value>{settings.entered}</Value>
        </In>
        <Out>
          <Value>{settings.left}</Value>
        </Out>{quality}
      </Count>
      <State>
        <OpenState>
          <Value>{html.escape(settings.open_state)}</Value>
        </OpenState>
        <OperationState>
          <Value>{html.escape(settings.operation_state)}</Value>
        </OperationState>
      </State>
    </CountingData>
  </{wrapper}>
</{root}>"""


def get_all_data(settings: ReplySettings | None = None) -> str:
    current = settings or ReplySettings()
    return _counting(
        "PassengerCountingService.GetAllDataResponse",
        "AllData",
        current,
        current.door_id or "1",
    )


def retrieve_door_data(settings: ReplySettings, door_id: str) -> str:
    return _counting(
        "PassengerCountingService.RetrieveSpecificDoorDataResponse",
        "SpecificDoorData",
        settings,
        door_id or "1",
    )


def door_counts(raw: str) -> tuple[int, int]:
    field = raw[5:-2]
    if field == "EFFFF" or len(field) < 52:
        return 0, 0
    global_in = int(field[0:10])
    global_out = int(field[10:20])
    kid_in = int(field[24:28])
    kid_out = int(field[48:52])
    return global_in - kid_in, global_out - kid_out


def _core_note(command: str, core) -> str:
    try:
        reply = core(command)
    except OSError as exc:
        return f"{command}: núcleo no disponible: {exc}"
    return f"{command} -> {reply[:-2]}"


def prepare_door(core=core_command) -> list[str]:
    try:
        version = core("get command=00001V0000")
    except OSError as exc:
        return [f"núcleo no disponible: {exc}"]
    notes = [version[:-2]]
    try:
        mode = core("get command=00011READ_DRMODE0000")[:-2]
    except OSError as exc:
        notes.append(f"no se pudo leer el modo de puerta: {exc}")
        return notes
    notes.append(f"DRMODE: {mode}")
    if mode == "00004Auto0000":
        notes.append(_core_note("get command=00012DRMODEManual0000", core))
        notes.append("Cambiamos a manual")
    else:
        notes.append("En modo manual...")
    return notes


def serve(
    request: bytes,
    core=core_command,
    save_dir: Path | None = None,
    settings: ReplySettings | None = None,
) -> Served:
    current = settings or ReplySettings()
    line = request.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    fields = request_fields(request)
    if line.startswith("GET /PassengerCountingService/GetAllData"):
        return Served(200, get_all_data(current), ("Solicitan status",))
    if line.startswith("POST /PassengerCountingService/StartCounting"):
        notes = (
            "Empezamos a contar, reset contadores",
            _core_note("get command=00001C0000", core),
            _core_note("get command=00001I0000", core),
        )
        return Served(200, _accepted("PassengerCountingService.StartCountingResponse", current), notes)
    if line.startswith("POST /PassengerCountingService/StopCounting"):
        notes = (
            "Paramos de contar",
            _core_note("get command=00001E0000", core),
        )
        return Served(200, _accepted("PassengerCountingService.StopCountingResponse", current), notes)
    if line.startswith("POST /PassengerCountingService/SetCounterData"):
        applied = _apply_fields(current, fields) if current.accepted and fields else None
        note = "Contadores actualizados desde la petición" if applied else "Borramos contadores"
        return Served(
            200,
            _accepted("PassengerCountingService.SetCounterDataResponse", current),
            (note,),
            applied,
        )
    if line.startswith("POST /PassengerCountingService/RetrieveSpecificDoorData"):
        door_id = fields.get("door_id") or current.door_id or "1"
        used = current
        notes = [f"Solicitan conteo de la puerta {door_id}"]
        if current.use_core:
            try:
                raw = core("get command=00002JN0000")
                entered, left = door_counts(raw)
                used = replace(current, entered=entered, left=left)
                notes.append(f"Conteo={raw[5:-2]}")
            except OSError as exc:
                notes.append(f"núcleo no disponible: {exc}")
        body = retrieve_door_data(used, door_id)
        if save_dir is not None:
            save_dir.mkdir(parents=True, exist_ok=True)
            name = "PassengerCountingService_" + time.strftime("%Y-%m-%d_%H-%M-%S") + ".txt"
            path = save_dir / name
            path.write_text(body, encoding="utf-8")
            notes.append(f"Archivo guardado: {path}")
        return Served(200, body, tuple(notes))
    return Served(404, "", (f"Petición no válida: {line}",))


def http_bytes(served: Served) -> bytes:
    if served.status == 404:
        return b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n"
    body = served.body.encode("utf-8")
    head = (
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: text/xml\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    )
    return head.encode("ascii") + body

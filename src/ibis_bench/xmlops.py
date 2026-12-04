"""Construcción del XML de petición y de la URL por defecto."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from ibis_bench.model import ServiceRecord


@dataclass(frozen=True)
class Operation:
    service: str
    name: str
    method: str = "POST"
    subscribe: str | None = None
    reply_path: str | None = None
    body: str = "empty"


def _op(
    service: str,
    name: str,
    *,
    method: str = "POST",
    subscribe: str | None = None,
    reply_path: str | None = None,
    body: str = "empty",
) -> Operation:
    return Operation(service, name, method, subscribe, reply_path, body)


OPERATIONS: tuple[Operation, ...] = (
    _op(
        "DeviceManagementService",
        "GetDeviceInformation",
        subscribe="SubscribeDeviceInformation",
        reply_path="/DeviceManagementService/DeviceInformation",
    ),
    _op("DeviceManagementService", "GetDeviceConfiguration"),
    _op(
        "DeviceManagementService",
        "GetDeviceStatus",
        subscribe="SubscribeDeviceStatus",
        reply_path="/DeviceManagementService/DeviceStatus",
    ),
    _op(
        "DeviceManagementService",
        "GetDeviceErrorMessages",
        subscribe="SubscribeDeviceErrorMessages",
        reply_path="/DeviceManagementService/DeviceErrorMessages",
    ),
    _op(
        "DeviceManagementService",
        "GetServiceInformation",
        subscribe="SubscribeServiceInformation",
        reply_path="/DeviceManagementService/ServiceInformation",
    ),
    _op(
        "DeviceManagementService",
        "GetServiceStatus",
        subscribe="SubscribeServiceStatus",
        reply_path="/DeviceManagementService/ServiceStatus",
    ),
    _op(
        "PassengerCountingService",
        "GetAllData",
        method="GET",
        subscribe="SubscribeAllData",
        reply_path="/PassengerCountingService/AllData",
    ),
    _op("PassengerCountingService", "RetrieveSpecificDoorData", body="door"),
    _op(
        "PassengerCountingService",
        "GetCountingState",
        subscribe="SubscribeCountingState",
        reply_path="/PassengerCountingService/CountingState",
    ),
    _op("PassengerCountingService", "StartCounting", body="doors"),
    _op("PassengerCountingService", "StopCounting", body="doors"),
    _op("PassengerCountingService", "SetCounterData", body="counter"),
    _op(
        "DoorStateService",
        "GetDoorOpenStates",
        subscribe="SubscribeDoorOpenStates",
        reply_path="/DoorStateService/DoorOpenStates",
    ),
    _op(
        "DoorStateService",
        "GetDoorOperationStates",
        subscribe="SubscribeDoorOperationStates",
        reply_path="/DoorStateService/DoorOperationStates",
    ),
    _op("DoorStateService", "RetrieveSpecificDoorOpenState", body="door"),
    _op("DoorStateService", "RetrieveSpecificDoorOperationState", body="door"),
)


def operations_for(service: str | None) -> tuple[Operation, ...]:
    return tuple(op for op in OPERATIONS if op.service == service)


def unsubscribe_name(subscribe: str) -> str:
    prefix = "Subscribe"
    if not subscribe.startswith(prefix):
        raise ValueError(subscribe)
    return "Unsubscribe" + subscribe[len(prefix) :]


def to_xml(element: ET.Element) -> str:
    body = ET.tostring(element, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body


def _ibis(parent: ET.Element, tag: str, value: str) -> ET.Element:
    node = ET.SubElement(parent, tag)
    ET.SubElement(node, "Value").text = value
    return node


def empty_request(root_name: str) -> str:
    return to_xml(ET.Element(root_name))


def subscription_request(root_name: str, client_ip: str, reply_port: int, reply_path: str) -> str:
    root = ET.Element(root_name)
    _ibis(root, "Client-IP-Address", client_ip)
    _ibis(root, "ReplyPort", str(reply_port))
    _ibis(root, "ReplyPath", reply_path)
    return to_xml(root)


def door_request(root_name: str, door_id: str) -> str:
    root = ET.Element(root_name)
    _ibis(root, "DoorID", door_id)
    return to_xml(root)


def doors_request(root_name: str, door_ids: list[str]) -> str:
    root = ET.Element(root_name)
    door_list = ET.SubElement(root, "DoorIdList")
    for door_id in door_ids:
        _ibis(door_list, "DoorID", door_id)
    return to_xml(root)


def set_counter_request(
    door_id: str,
    object_class: str,
    in_count: int,
    out_count: int,
    quality: str = "",
) -> str:
    root = ET.Element("PassengerCountingService.SetCounterDataRequest")
    door_set = ET.SubElement(root, "DoorSetList")
    _ibis(door_set, "DoorID", door_id)
    count = ET.SubElement(door_set, "CountSet")
    ET.SubElement(count, "ObjectClass").text = object_class
    _ibis(count, "In", str(in_count))
    _ibis(count, "Out", str(out_count))
    if quality:
        ET.SubElement(count, "CountQuality").text = quality
    return to_xml(root)


def build_url(ipv4: str, port: int, service_name: str, operation: str, txt_path: str = "") -> str:
    operation = operation.strip("/")
    path = txt_path.strip("/")
    if path:
        return f"http://{ipv4}:{port}/{path}/{operation}"
    return f"http://{ipv4}:{port}/{service_name}/{operation}"


def request_root(service: str, operation: str) -> str:
    return f"{service}.{operation}Request"


@dataclass(frozen=True)
class Prepared:
    method: str
    url: str
    body: str
    subscribe_name: str = ""
    reply_path: str = ""


def prepare_operation(
    record: ServiceRecord,
    operation: Operation,
    *,
    kind: str,
    client_ip: str,
    reply_port: int,
    door_ids: list[str],
    object_class: str = "Adult",
    in_count: int = 0,
    out_count: int = 0,
    quality: str = "",
) -> Prepared:
    if record.service is None or record.ipv4 is None:
        raise ValueError("el servicio no admite HTTP")
    op_name = operation.name
    if kind == "subscribe":
        if not operation.subscribe or not operation.reply_path:
            raise ValueError("esta operación no se suscribe")
        op_name = operation.subscribe
    elif kind == "unsubscribe":
        if not operation.subscribe or not operation.reply_path:
            raise ValueError("esta operación no se suscribe")
        op_name = unsubscribe_name(operation.subscribe)
    url = build_url(record.ipv4, record.port, record.service, op_name, record.path)
    if kind == "call" and operation.method == "GET":
        return Prepared("GET", url, "")
    if kind in ("subscribe", "unsubscribe"):
        body = subscription_request(
            request_root(record.service, op_name),
            client_ip,
            reply_port,
            operation.reply_path or "",
        )
        return Prepared(
            "POST",
            url,
            body,
            subscribe_name=operation.subscribe or "",
            reply_path=operation.reply_path or "",
        )
    root = request_root(record.service, operation.name)
    if operation.body in {"door", "counter", "doors"} and not door_ids:
        raise ValueError("indica al menos un DoorID")
    if operation.body == "door":
        body = door_request(root, door_ids[0])
    elif operation.body == "doors":
        body = doors_request(root, door_ids)
    elif operation.body == "counter":
        body = set_counter_request(door_ids[0], object_class, in_count, out_count, quality)
    else:
        body = empty_request(root)
    return Prepared(operation.method, url, body)


def prepare_extra(record: ServiceRecord, token: str) -> Prepared:
    if record.ipv4 is None:
        raise ValueError("el servicio no tiene IPv4")
    service = record.service or "Service"
    url = build_url(record.ipv4, record.port, service, token, record.path)
    root = f"{service}.{token}Request" if record.service else f"{token}Request"
    return Prepared("POST", url, empty_request(root))

"""Lectura de respuestas IBIS-IP por nombre local, con o sin xmlns."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ibis_bench.model import (
    CountRow,
    CountingStateRow,
    DataVersion,
    DoorStateRow,
    ErrorMessage,
    Parsed,
    ServiceStatus,
)


def local_name(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if local_name(child.tag) == name]


def _walk(element: ET.Element, name: str) -> list[ET.Element]:
    found: list[ET.Element] = []
    if local_name(element.tag) == name:
        found.append(element)
    for child in element:
        found.extend(_walk(child, name))
    return found


def _value(element: ET.Element | None) -> tuple[str, str]:
    if element is None:
        return "", ""
    value = ""
    error = ""
    values = _children(element, "Value")
    if values:
        value = (values[0].text or "").strip()
    elif element.text and element.text.strip():
        value = element.text.strip()
    errors = _children(element, "ErrorCode")
    if errors:
        error = _value(errors[0])[0] or (errors[0].text or "").strip()
    return value, error


def _field(parent: ET.Element, name: str) -> tuple[str, str]:
    nodes = _children(parent, name)
    if not nodes:
        return "", ""
    return _value(nodes[0])


def _bool(text: str) -> bool:
    return text.strip().lower() in {"true", "1"}


def _timestamp_of(parent: ET.Element) -> str:
    return _field(parent, "TimeStamp")[0]


def parse_document(xml: str) -> Parsed:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        return Parsed(parse_error=str(exc))
    parsed = Parsed()
    errors = _walk(root, "OperationErrorMessage")
    if errors:
        parsed.operation_error = _value(errors[0])[0]
    accepted = _walk(root, "DataAccepted")
    if accepted:
        parsed.data_accepted = _bool(_value(accepted[0])[0])
    info = _walk(root, "ErrorInformation")
    if info:
        parsed.error_information = _value(info[0])[0]
    active = _walk(root, "Active")
    if active and not parsed.operation_error:
        parsed.subscribe_active = _bool(_value(active[0])[0])
    _device(root, parsed)
    _counts(root, parsed)
    _counting_states(root, parsed)
    _doors(root, parsed)
    return parsed


def _device(root: ET.Element, parsed: Parsed) -> None:
    info = _walk(root, "DeviceInformation")
    if info:
        node = info[0]
        parsed.device_name = _field(node, "DeviceName")[0]
        parsed.manufacturer = _field(node, "Manufacturer")[0]
        parsed.serial_number = _field(node, "SerialNumber")[0]
        parsed.device_class = _field(node, "DeviceClass")[0]
        parsed.web_interface = _field(node, "WebInterfaceAddress")[0]
    for version in _walk(root, "DataVersion"):
        parsed.versions.append(
            DataVersion(_field(version, "DataType")[0], _field(version, "VersionRef")[0])
        )
    states = _walk(root, "DeviceState")
    if states:
        parsed.device_state = _value(states[0])[0]
    for message in _walk(root, "ErrorMessage"):
        if not _children(message, "MessageText") and not _children(message, "Message-ID"):
            continue
        parsed.errors.append(
            ErrorMessage(
                _field(message, "Message-ID")[0],
                _field(message, "TimeStamp")[0],
                _field(message, "MessageType")[0],
                _field(message, "MessageText")[0],
            )
        )
    for node in root.iter():
        if not _children(node, "ServiceName"):
            continue
        parent = _parent(root, node)
        state = ""
        autostart = ""
        if parent is not None:
            state = _field(parent, "ServiceState")[0]
            autostart = _field(parent, "Autostart")[0]
            if not autostart or not state:
                holder = _parent(root, parent)
                if holder is not None:
                    autostart = autostart or _field(holder, "Autostart")[0]
                    state = state or _field(holder, "ServiceState")[0]
        parsed.services.append(
            ServiceStatus(
                _field(node, "ServiceName")[0],
                _field(node, "IBIS-IP-Version")[0],
                autostart,
                state,
            )
        )


def _parent(root: ET.Element, target: ET.Element) -> ET.Element | None:
    for parent in root.iter():
        for child in parent:
            if child is target:
                return parent
    return None


def _counts(root: ET.Element, parsed: Parsed) -> None:
    for node in _walk(root, "CountingData"):
        door_id = _field(node, "DoorID")[0]
        open_state = ""
        operation_state = ""
        states = _children(node, "State")
        if states:
            open_state = _field(states[0], "OpenState")[0]
            operation_state = _field(states[0], "OperationState")[0]
        timestamp = ""
        parent = _parent(root, node)
        if parent is not None:
            timestamp = _timestamp_of(parent)
        counts = _children(node, "Count") or [node]
        for count in counts:
            if local_name(count.tag) != "Count":
                continue
            in_count, in_error = _field(count, "In")
            out_count, out_error = _field(count, "Out")
            parsed.counts.append(
                CountRow(
                    door_id=door_id,
                    object_class=_field(count, "ObjectClass")[0],
                    in_count=in_count,
                    out_count=out_count,
                    quality=_field(count, "CountQuality")[0],
                    open_state=open_state,
                    operation_state=operation_state,
                    timestamp=timestamp,
                    in_error=in_error,
                    out_error=out_error,
                )
            )


def _counting_states(root: ET.Element, parsed: Parsed) -> None:
    for node in _walk(root, "CountingStates"):
        if not _children(node, "DoorID"):
            continue
        parent = _parent(root, node)
        timestamp = _timestamp_of(parent) if parent is not None else ""
        parsed.counting_states.append(
            CountingStateRow(
                door_id=_field(node, "DoorID")[0],
                state=_field(node, "CountingState")[0],
                timestamp=timestamp,
            )
        )


def _doors(root: ET.Element, parsed: Parsed) -> None:
    seen: set[int] = set()
    for name in ("DoorOpenStates", "DoorOperationStates"):
        for node in _walk(root, name):
            if not _children(node, "DoorID") or id(node) in seen:
                continue
            seen.add(id(node))
            parsed.door_states.append(
                DoorStateRow(
                    door_id=_field(node, "DoorID")[0],
                    open_state=_field(node, "OpenState")[0],
                    operation_state=_field(node, "OperationState")[0],
                    timestamp=_timestamp_of(node),
                )
            )
    for name in ("SpecificDoorOpenState", "SpecificDoorOperationState"):
        for node in _walk(root, name):
            if id(node) in seen:
                continue
            seen.add(id(node))
            parsed.door_states.append(
                DoorStateRow(
                    door_id=_field(node, "DoorID")[0],
                    open_state=_field(node, "OpenState")[0],
                    operation_state=_field(node, "OperationState")[0],
                    timestamp=_timestamp_of(node),
                )
            )

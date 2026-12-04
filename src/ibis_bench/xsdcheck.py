"""Validación opcional contra los XSD locales. Un fallo no descarta la respuesta."""

from __future__ import annotations

from pathlib import Path

from lxml import etree

SCHEMAS = {
    "PassengerCountingService": "IBIS-IP_PassengerCountingService_V2.1.xsd",
    "DoorStateService": "IBIS-IP_DoorStateService_V2.1.xsd",
    "DeviceManagementService": "IBIS-IP_DeviceManagementService_V2.2.xsd",
}


def service_of_root(root_tag: str) -> str | None:
    local = root_tag.split("}", 1)[1] if root_tag.startswith("{") else root_tag
    for service in SCHEMAS:
        if local.startswith(service + "."):
            return service
    return None


def validate(schema_dir: str | Path, service: str, xml: str) -> tuple[bool | None, str]:
    filename = SCHEMAS.get(service)
    if filename is None:
        return None, "sin esquema para este servicio"
    path = Path(schema_dir) / filename
    if not path.is_file():
        return None, f"no está el esquema {path}"
    try:
        schema = etree.XMLSchema(etree.parse(str(path)))
        document = etree.fromstring(xml.encode("utf-8"))
    except etree.XMLSchemaParseError as exc:
        return None, f"el esquema no carga: {exc}"
    except etree.XMLSyntaxError as exc:
        return False, str(exc)
    if schema.validate(document):
        return True, ""
    return False, str(schema.error_log).strip()

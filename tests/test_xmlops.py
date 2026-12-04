import xml.etree.ElementTree as ET

from ibis_bench.model import ServiceRecord
from ibis_bench.xmlops import (
    build_url,
    empty_request,
    operations_for,
    prepare_extra,
    prepare_operation,
    set_counter_request,
    subscription_request,
)


def _record(**overrides) -> ServiceRecord:
    data = dict(
        name="PassengerCountingService._ibisip_http._tcp.local.",
        type_="_ibisip_http._tcp.local.",
        service="PassengerCountingService",
        device="",
        ipv4="192.168.16.33",
        port=8080,
        txt={"version": "2.1"},
        http=True,
    )
    data.update(overrides)
    return ServiceRecord(**data)


def _op(name: str):
    return next(op for op in operations_for("PassengerCountingService") if op.name == name)


def test_get_all_data_matches_the_test_server_when_txt_has_no_path():
    prepared = prepare_operation(
        _record(),
        _op("GetAllData"),
        kind="call",
        client_ip="192.168.16.20",
        reply_port=8765,
        door_ids=[],
    )
    assert prepared.method == "GET"
    assert prepared.url == "http://192.168.16.33:8080/PassengerCountingService/GetAllData"
    assert prepared.body == ""


def test_path_from_txt_replaces_the_service_name():
    record = _record(txt={"path": "/apc/"})
    assert build_url(record.ipv4, record.port, record.service, "GetAllData", record.path) == (
        "http://192.168.16.33:8080/apc/GetAllData"
    )


def test_empty_request_has_no_namespace():
    xml = empty_request("DeviceManagementService.GetDeviceInformationRequest")
    root = ET.fromstring(xml)
    assert root.tag == "DeviceManagementService.GetDeviceInformationRequest"
    assert root.attrib == {}
    assert list(root) == []


def test_subscription_wraps_the_three_fields_in_value():
    xml = subscription_request(
        "PassengerCountingService.SubscribeAllDataRequest",
        "192.168.0.20",
        8765,
        "/PassengerCountingService/AllData",
    )
    root = ET.fromstring(xml)
    assert root.tag == "PassengerCountingService.SubscribeAllDataRequest"
    assert [child.tag for child in root] == ["Client-IP-Address", "ReplyPort", "ReplyPath"]
    assert root.find("Client-IP-Address/Value").text == "192.168.0.20"
    assert root.find("ReplyPort/Value").text == "8765"
    assert root.find("ReplyPath/Value").text == "/PassengerCountingService/AllData"


def test_start_and_stop_list_every_door():
    for name in ("StartCounting", "StopCounting"):
        xml = prepare_operation(
            _record(),
            _op(name),
            kind="call",
            client_ip="192.168.0.20",
            reply_port=8765,
            door_ids=["1", "2"],
        ).body
        root = ET.fromstring(xml)
        assert root.tag == f"PassengerCountingService.{name}Request"
        assert [node.find("Value").text for node in root.find("DoorIdList")] == ["1", "2"]


def test_set_counter_omits_quality_until_it_is_set():
    plain = ET.fromstring(set_counter_request("1", "Adult", 3, 4))
    count = plain.find("DoorSetList/CountSet")
    assert count.find("ObjectClass").text == "Adult"
    assert count.find("In/Value").text == "3"
    assert count.find("Out/Value").text == "4"
    assert count.find("CountQuality") is None
    with_quality = ET.fromstring(set_counter_request("1", "Child", 1, 0, "Regular"))
    assert with_quality.find("DoorSetList/CountSet/CountQuality").text == "Regular"


def test_txt_operation_uses_the_token_unchanged():
    record = _record(txt={"path": "apc", "operations": "passengerdoorcount"})
    prepared = prepare_extra(record, "passengerdoorcount")
    assert prepared.method == "POST"
    assert prepared.url == "http://192.168.16.33:8080/apc/passengerdoorcount"
    assert ET.fromstring(prepared.body).tag == "PassengerCountingService.passengerdoorcountRequest"

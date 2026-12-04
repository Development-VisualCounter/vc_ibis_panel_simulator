import os
import queue
import shutil
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from zeroconf import BadTypeInNameException
from zeroconf._utils.name import service_type_name

from ibis_bench import cis
from ibis_bench.cis import (
    CIS_NAME,
    CIS_TYPE,
    NAPLES_LINE_1,
    CisAnnouncement,
    CisData,
    CisServer,
    build_all_data,
    service_info,
)

NOW = datetime(2026, 12, 9, 8, 20, 0).astimezone()


# Copia en Python 3 de lo que hace CisConsumerTask.parse con Utils.ibisXml
# (vc_transit_ibis_interface/Protocol/consume/taskCis.py).
def _local(tag):
    return tag.split("}")[-1]


def _find(element, name):
    if element is None:
        return None
    for child in element.iter():
        if _local(child.tag) == name:
            return child
    return None


def _scalar(element, name):
    node = _find(element, name)
    if node is None:
        return None
    value = _find(node, "Value")
    return value.text if value is not None else node.text


def task_cis_parse(data: bytes) -> dict:
    root = ET.fromstring(data)
    all_data = _find(root, "AllData")
    if all_data is None:
        return {}
    current = _scalar(all_data, "CurrentStopIndex")
    stop = {}
    for point in [c for c in all_data.iter() if _local(c.tag) == "StopPoint"]:
        if _scalar(point, "StopIndex") == current:
            destination = _find(point, "Destination")
            stop = {
                "stop_ref": _scalar(point, "StopRef"),
                "destination": _scalar(destination, "DestinationName") if destination is not None else None,
            }
            break
    trip = _find(all_data, "TripInformation")
    return {
        "vehicle_id": _scalar(all_data, "VehicleRef"),
        "service_journey_id": _scalar(trip, "TripRef"),
        "stop_ref": stop.get("stop_ref"),
        "destination": stop.get("destination"),
    }


def test_task_cis_reads_vehicle_trip_stop_and_destination():
    data = replace(CisData(), current_index=3)
    parsed = task_cis_parse(build_all_data(data, NOW))
    assert parsed == {
        "vehicle_id": "MN1-101",
        "service_journey_id": "L1-0815",
        "stop_ref": "L1-FRU",
        "destination": "Garibaldi",
    }


def test_moving_the_current_stop_changes_what_the_device_reads():
    first = task_cis_parse(build_all_data(replace(CisData(), current_index=1), NOW))
    last = task_cis_parse(build_all_data(replace(CisData(), current_index=len(NAPLES_LINE_1)), NOW))
    assert first["stop_ref"] == "L1-PSC"
    assert last["stop_ref"] == "L1-GAR"


def test_all_data_follows_the_vdv_order_and_carries_value_children():
    root = ET.fromstring(build_all_data(replace(CisData(), optional_fields=False), NOW))
    assert root.tag == "CustomerInformationService.GetAllDataResponse"
    all_data = root.find("AllData")
    assert [child.tag for child in all_data] == [
        "TimeStamp",
        "VehicleRef",
        "DefaultLanguage",
        "TripInformation",
        "CurrentStopIndex",
        "RouteDeviation",
        "DoorState",
        "VehicleStopRequested",
        "ExitSide",
        "MovingDirectionForward",
        "VehicleMode",
    ]
    for tag in ("TimeStamp", "VehicleRef", "DefaultLanguage", "CurrentStopIndex", "VehicleStopRequested"):
        assert all_data.find(f"{tag}/Value") is not None, tag
    assert all_data.findtext("RouteDeviation") == "onroute"
    assert all_data.findtext("DoorState") == "AllDoorsClosed"
    points = all_data.findall("TripInformation/StopSequence/StopPoint")
    assert len(points) == len(NAPLES_LINE_1)
    second = points[1]
    assert [child.tag for child in second] == [
        "StopIndex",
        "StopRef",
        "StopName",
        "DisplayContent",
        "ArrivalScheduled",
        "DepartureScheduled",
    ]
    assert second.findtext("StopName/Value") == "Chiaiano"
    assert second.findtext("StopName/Language") == "it"
    assert second.findtext("DisplayContent/LineInformation/LineRef/Value") == "L1"
    assert second.findtext("DisplayContent/LineInformation/LineName/Value") == "Linea 1"
    assert second.findtext("DisplayContent/LineInformation/LineNumber/Value") == "1"
    assert second.findtext("DisplayContent/Destination/DestinationRef/Value") == "L1-GAR"
    assert second.findtext("ArrivalScheduled/Value") == NOW.replace(hour=8, minute=17).isoformat()
    assert points[0].find("ArrivalScheduled") is None
    assert points[-1].find("DepartureScheduled") is None


def _schema_dir() -> Path | None:
    candidates = [os.environ.get("IBIS_COMMON_SCHEMA_DIR", "")]
    workspace = Path(__file__).resolve().parents[2]
    candidates.append(str(workspace / "vc_transit_ibis_interface" / "Protocol" / "schemas"))
    for candidate in candidates:
        if candidate and (Path(candidate) / "IBIS-IP_common_V2.2.xsd").is_file():
            return Path(candidate)
    return None


# El XSD de CustomerInformationService no está en el equipo. Este envoltorio copia
# la tabla 3 de VDV 301-2-3 v2.3 (CustomerInformationService.AllData): mismos campos,
# mismo orden y mismas cardinalidades. Los tipos salen de IBIS-IP common V2.2:
# TripInformationStructure, DisplayContentStructure, NetexMode y las enumeraciones.
_WRAPPER = """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" elementFormDefault="qualified">
  <xs:include schemaLocation="IBIS-IP_common_V2.2.xsd"/>
  <xs:element name="CustomerInformationService.GetAllDataResponse">
    <xs:complexType><xs:sequence>
      <xs:element name="AllData">
        <xs:complexType><xs:sequence>
          <xs:element name="TimeStamp" type="IBIS-IP.dateTime"/>
          <xs:element name="VehicleRef" type="IBIS-IP.NMTOKEN"/>
          <xs:element name="DefaultLanguage" type="IBIS-IP.language"/>
          <xs:element name="GlobalDisplayContent" type="DisplayContentStructure" minOccurs="0" maxOccurs="unbounded"/>
          <xs:element name="TripInformation" type="TripInformationStructure" minOccurs="0" maxOccurs="2"/>
          <xs:element name="CurrentStopIndex" type="IBIS-IP.int"/>
          <xs:element name="RouteDeviation" type="RouteDeviationEnumeration"/>
          <xs:element name="DoorState" type="DoorOpenStateEnumeration" minOccurs="0"/>
          <xs:element name="InPanic" type="IBIS-IP.boolean" minOccurs="0"/>
          <xs:element name="VehicleStopRequested" type="IBIS-IP.boolean" minOccurs="0"/>
          <xs:element name="ExitSide" type="ExitSideEnumeration" minOccurs="0"/>
          <xs:element name="MovingDirectionForward" type="IBIS-IP.boolean" minOccurs="0"/>
          <xs:element name="VehicleMode" type="VehicleModeEnumeration" minOccurs="0"/>
          <xs:element name="MyOwnVehicleMode" type="NetexMode" minOccurs="0"/>
          <xs:element name="SpeakerActive" type="IBIS-IP.boolean" minOccurs="0"/>
          <xs:element name="StopInformationActive" type="IBIS-IP.boolean" minOccurs="0"/>
          <xs:element name="TripState" type="TripStateEnumeration" minOccurs="0"/>
        </xs:sequence></xs:complexType>
      </xs:element>
    </xs:sequence></xs:complexType>
  </xs:element>
</xs:schema>
"""


def test_all_data_validates_against_the_common_v22_types(tmp_path):
    source = _schema_dir()
    if source is None:
        pytest.skip("no están IBIS-IP_common_V2.2.xsd y sus enumeraciones")
    from lxml import etree

    for name in ("IBIS-IP_common_V2.2.xsd", "IBIS-IP_Enumerations_V2.2.xsd"):
        shutil.copy(source / name, tmp_path / name)
    wrapper = tmp_path / "CustomerInformationService_AllData.xsd"
    wrapper.write_text(_WRAPPER, encoding="utf-8")
    schema = etree.XMLSchema(etree.parse(str(wrapper)))
    for data in (CisData(), replace(CisData(), door_state="DoorsOpen", stop_requested=True, current_index=19)):
        document = etree.fromstring(build_all_data(data, NOW))
        assert schema.validate(document), schema.error_log


# Campos de CustomerInformationService.AllData en VDV 301-2-3 v2.3, tabla 3, en su orden.
ALL_DATA_FIELDS = (
    "TimeStamp", "VehicleRef", "DefaultLanguage", "GlobalDisplayContent", "TripInformation",
    "CurrentStopIndex", "RouteDeviation", "DoorState", "InPanic", "VehicleStopRequested", "ExitSide",
    "MovingDirectionForward", "VehicleMode", "MyOwnVehicleMode", "SpeakerActive",
    "StopInformationActive", "TripState",
)


def test_all_data_only_has_fields_of_the_standard_in_its_order():
    root = ET.fromstring(build_all_data(CisData(), NOW))
    assert root.tag == "CustomerInformationService.GetAllDataResponse"
    assert [child.tag for child in root] == ["AllData"]
    sent = [child.tag for child in root.find("AllData")]
    extra = [tag for tag in sent if tag not in ALL_DATA_FIELDS]
    assert extra == [], f"campos fuera de VDV 301-2-3: {extra}"
    assert sent == sorted(sent, key=ALL_DATA_FIELDS.index), "orden distinto al de la tabla 3"
    for required in ("TimeStamp", "VehicleRef", "DefaultLanguage", "CurrentStopIndex", "RouteDeviation"):
        assert sent.count(required) == 1


def test_service_info_is_what_the_device_looks_for():
    info = service_info("192.168.4.10", 8090)
    assert info.type == "_ibisip_http._tcp.local."
    assert info.name == "CustomerInformationService._ibisip_http._tcp.local."
    assert "CustomerInformationService" in info.name
    assert info.port == 8090
    assert info.server == "192.168.4.10."
    assert info.parsed_addresses() == ["192.168.4.10"]
    assert info.properties[b"ver"] == b"2.2"


def test_cis_name_needs_non_strict_registration():
    with pytest.raises(BadTypeInNameException):
        service_type_name(CIS_NAME, strict=True)
    assert service_type_name(CIS_NAME, strict=False) == CIS_TYPE


def test_announcement_registers_non_strict_and_unregisters_on_close(monkeypatch):
    calls = []

    from ibis_bench import mdns

    class FakeZeroconf:
        def __init__(self, interfaces, ip_version=None):
            calls.append(("init", interfaces))

        def register_service(self, info, strict=True):
            calls.append(("register", info.name, info.port, strict))

        def unregister_service(self, info):
            calls.append(("unregister", info.name))

        def close(self):
            calls.append(("close",))

    monkeypatch.setattr(mdns, "Zeroconf", FakeZeroconf)
    announcement = CisAnnouncement("192.168.4.10", 8090)
    announcement.close()
    assert calls == [
        ("init", ["192.168.4.10"]),
        ("register", CIS_NAME, 8090, False),
        ("unregister", CIS_NAME),
        ("close",),
    ]


def test_announcement_uses_the_shared_publisher_and_leaves_it_open():
    calls = []

    class FakePublisher:
        def register(self, info):
            calls.append(("register", info.name))

        def unregister(self, info):
            calls.append(("unregister", info.name))

        def close(self):
            calls.append(("close",))

    announcement = CisAnnouncement("192.168.4.10", 8090, FakePublisher())
    announcement.close()
    assert calls == [("register", CIS_NAME), ("unregister", CIS_NAME)]


def test_server_answers_get_all_data_and_logs_each_request():
    events = queue.Queue()
    server = CisServer("127.0.0.1", 0, replace(CisData(), current_index=2), events)
    base = f"http://127.0.0.1:{server.port}/CustomerInformationService"
    try:
        with urllib.request.urlopen(base + "/GetAllData", timeout=5) as response:
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("text/xml")
            assert task_cis_parse(response.read())["stop_ref"] == "L1-CHI"
        server.set_data(replace(CisData(), current_index=5))
        request = urllib.request.Request(base + "/GetAllData", data=b"<CustomerInformationService.GetAllDataRequest/>")
        with urllib.request.urlopen(request, timeout=5) as response:
            assert task_cis_parse(response.read())["stop_ref"] == "L1-POL"
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(base + "/GetCurrentStopIndex", timeout=5)
        assert missing.value.code == 404
    finally:
        server.close()
    # El hilo de cada petición anota después de contestar: se espera a que llegue.
    logged = sorted((events.get(timeout=3) for _ in range(3)), key=lambda e: e.when)
    assert [(e.method, e.status, e.stop_ref) for e in logged] == [
        ("GET", 200, "L1-CHI"),
        ("POST", 200, "L1-POL"),
        ("GET", 404, "L1-POL"),
    ]
    assert logged[0].client_ip == "127.0.0.1"


# ---- Suscripción (SubscribeAllData / UnsubscribeAllData) ----


def _subscription_body(root, ip="192.168.4.55", port="8080", path="/CustomerInformationService/AllData"):
    return (
        f"<CustomerInformationService.{root}>"
        f"<Client-IP-Address><Value>{ip}</Value></Client-IP-Address>"
        f"<ReplyPort><Value>{port}</Value></ReplyPort>"
        f"<ReplyPath><Value>{path}</Value></ReplyPath>"
        f"</CustomerInformationService.{root}>"
    ).encode()


def _post(server, operation, body):
    url = f"http://127.0.0.1:{server.port}/CustomerInformationService/{operation}"
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "text/xml"})
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 200
        return ET.fromstring(response.read())


def _active(root):
    return root.findtext("Active/Value")


class FakeSender:
    def __init__(self, statuses=None):
        self.calls = []
        self.statuses = list(statuses or [])

    def __call__(self, url, body):
        self.calls.append((url, body))
        if self.statuses:
            return self.statuses.pop(0)
        return 200, ""

    def wait(self, count, timeout=3.0):
        deadline = time.monotonic() + timeout
        while len(self.calls) < count and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.05)
        return len(self.calls) >= count


def _server(sender, accept=True, data=None, events=None):
    return CisServer(
        "127.0.0.1", 0, data or CisData(), events or queue.Queue(), accept, sender=sender, notify_delay=0.05
    )


def _drain(events):
    items = []
    while not events.empty():
        items.append(events.get_nowait())
    return items


def test_subscribe_unsubscribe_and_duplicate():
    server = _server(FakeSender())
    try:
        first = _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert first.tag == "CustomerInformationService.SubscribeAllDataResponse"
        assert _active(first) == "true"
        again = _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert _active(again) == "true"
        assert [s.key for s in server.subscribers()] == [
            ("192.168.4.55", 8080, "/CustomerInformationService/AllData")
        ]
        gone = _post(server, "UnsubscribeAllData", _subscription_body("UnsubscribeAllDataRequest"))
        assert gone.tag == "CustomerInformationService.UnsubscribeAllDataResponse"
        assert _active(gone) == "true"
        assert server.subscribers() == ()
        missing = _post(server, "UnsubscribeAllData", _subscription_body("UnsubscribeAllDataRequest"))
        assert _active(missing) == "false"
    finally:
        server.close()


def test_every_subscription_gets_the_current_data_even_a_renewal():
    sender = FakeSender()
    server = _server(sender, data=replace(CisData(), current_index=4))
    try:
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert sender.wait(1)
        url, body = sender.calls[0]
        assert url == "http://192.168.4.55:8080/CustomerInformationService/AllData"
        assert task_cis_parse(body)["stop_ref"] == "L1-CAM"
        # El equipo se reinicia y se vuelve a suscribir con la misma dirección: necesita los datos.
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert sender.wait(2), "la renovación también recibe los datos actuales"
        assert task_cis_parse(sender.calls[1][1])["stop_ref"] == "L1-CAM"
        assert len(server.subscribers()) == 1
        subscriber = server.subscribers()[0]
        assert subscriber.last_result == "200"
        assert subscriber.failures == 0
    finally:
        server.close()


def test_changing_the_stop_notifies_and_same_data_does_not():
    sender = FakeSender()
    server = _server(sender)
    try:
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert sender.wait(1)
        server.set_data(CisData())
        time.sleep(0.3)
        assert len(sender.calls) == 1
        server.set_data(replace(CisData(), current_index=2))
        assert sender.wait(2)
        assert task_cis_parse(sender.calls[1][1])["stop_ref"] == "L1-CHI"
    finally:
        server.close()


def test_send_now_reaches_one_or_all_subscribers():
    sender = FakeSender()
    server = _server(sender)
    try:
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest", port="8081"))
        assert sender.wait(2)
        server.notify(("192.168.4.55", 8081, "/CustomerInformationService/AllData"))
        assert sender.wait(3)
        assert sender.calls[2][0].endswith(":8081/CustomerInformationService/AllData")
        server.notify()
        assert sender.wait(5)
    finally:
        server.close()


def test_subscriber_is_removed_after_three_failures_in_a_row():
    sender = FakeSender([(0, "timed out"), (500, "HTTP 500"), (0, "timed out")])
    events = queue.Queue()
    server = _server(sender, events=events)
    try:
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert sender.wait(1)
        assert server.subscribers()[0].failures == 1
        server.set_data(replace(CisData(), current_index=2))
        assert sender.wait(2)
        assert server.subscribers()[0].failures == 2
        server.set_data(replace(CisData(), current_index=3))
        assert sender.wait(3)
        assert server.subscribers() == ()
    finally:
        server.close()
    sent = [e for e in _drain(events) if e.method == "Notificación"]
    assert [e.status for e in sent] == [0, 500, 0]
    assert sent[0].detail == "fallo: timed out"
    assert "quitado tras 3 fallos seguidos" in sent[-1].detail


def test_a_success_resets_the_failure_count():
    sender = FakeSender([(0, "timed out"), (0, "timed out"), (202, "")])
    server = _server(sender)
    try:
        _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert sender.wait(1)
        server.set_data(replace(CisData(), current_index=2))
        assert sender.wait(2)
        server.set_data(replace(CisData(), current_index=3))
        assert sender.wait(3)
        assert server.subscribers()[0].failures == 0
        assert server.subscribers()[0].last_result == "202"
    finally:
        server.close()


def test_refusing_subscriptions_answers_active_false_and_keeps_get_all_data():
    server = _server(FakeSender(), accept=False)
    try:
        refused = _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert _active(refused) == "false"
        assert server.subscribers() == ()
        url = f"http://127.0.0.1:{server.port}/CustomerInformationService/GetAllData"
        with urllib.request.urlopen(url, timeout=5) as response:
            assert task_cis_parse(response.read())["vehicle_id"] == "MN1-101"
        server.set_accept_subscriptions(True)
        accepted = _post(server, "SubscribeAllData", _subscription_body("SubscribeAllDataRequest"))
        assert _active(accepted) == "true"
    finally:
        server.close()


def test_invalid_subscription_answers_active_false():
    server = _server(FakeSender())
    try:
        empty = b"<CustomerInformationService.SubscribeAllDataRequest/>"
        assert _active(_post(server, "SubscribeAllData", empty)) == "false"
        bad_port = _subscription_body("SubscribeAllDataRequest", port="x")
        assert _active(_post(server, "SubscribeAllData", bad_port)) == "false"
        assert _active(_post(server, "SubscribeAllData", b"no es xml")) == "false"
        assert server.subscribers() == ()
    finally:
        server.close()


def test_notification_is_a_real_post_with_text_xml():
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            received.append((self.path, self.headers.get("Content-Type"), self.rfile.read(length)))
            answer = b"<DataAcceptedResponse><DataAccepted><Value>true</Value></DataAccepted></DataAcceptedResponse>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            return

    device = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=device.serve_forever, daemon=True).start()
    server = CisServer("127.0.0.1", 0, CisData(), queue.Queue(), notify_delay=0.05)
    try:
        body = _subscription_body("SubscribeAllDataRequest", ip="127.0.0.1", port=str(device.server_address[1]))
        assert _active(_post(server, "SubscribeAllData", body)) == "true"
        deadline = time.monotonic() + 5
        while not received and time.monotonic() < deadline:
            time.sleep(0.05)
        path, content_type, payload = received[0]
        assert path == "/CustomerInformationService/AllData"
        assert content_type.startswith("text/xml")
        assert ET.fromstring(payload).tag == "CustomerInformationService.GetAllDataResponse"
        time.sleep(0.2)
        assert server.subscribers()[0].last_result == "200"
    finally:
        server.close()
        device.shutdown()
        device.server_close()

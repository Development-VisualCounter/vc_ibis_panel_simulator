import queue
import socket

import httpx

from apc_simulator.door_http import ReplyHolder, ReplySettings, door_counts, prepare_door, serve
from apc_simulator.http_in import PortListener, content_length


def test_content_length_reads_the_header():
    head = b"POST /PassengerCountingService/StartCounting HTTP/1.1\r\nContent-Length: 12\r\n"
    assert content_length(head) == 12
    assert content_length(b"GET / HTTP/1.1\r\n") == 0


def test_listener_records_the_request_that_arrives():
    events: queue.Queue = queue.Queue()
    listener = PortListener(0, events, "127.0.0.1")
    port = listener._sock.getsockname()[1]
    body = b"<PassengerCountingService.StartCountingRequest/>"
    request = (
        b"POST /PassengerCountingService/StartCounting HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/xml\r\n"
        b"Content-Length: " + str(len(body)).encode() + b"\r\n"
        b"\r\n" + body
    )
    sock = socket.socket()
    try:
        sock.connect(("127.0.0.1", port))
        sock.sendall(request)
        reply = b""
        while not reply.endswith(b"\r\n\r\n"):
            chunk = sock.recv(1024)
            if not chunk:
                break
            reply += chunk
    finally:
        sock.close()
        listener.close()
    arrival = events.get(timeout=2)
    assert arrival.ip == "127.0.0.1"
    assert "POST /PassengerCountingService/StartCounting" in arrival.payload
    assert "<PassengerCountingService.StartCountingRequest/>" in arrival.payload
    assert reply.startswith(b"HTTP/1.1 200")
    assert "DataAccepted" in arrival.response


def test_set_counter_is_used_by_the_next_request():
    events: queue.Queue = queue.Queue()
    holder = ReplyHolder()
    listener = PortListener(
        0,
        events,
        "127.0.0.1",
        settings_of=holder.get,
        apply_settings=holder.set,
    )
    port = listener._sock.getsockname()[1]
    body = (
        "<PassengerCountingService.SetCounterDataRequest>"
        "<DoorID><Value>4</Value></DoorID>"
        "<ObjectClass>Child</ObjectClass>"
        "<In><Value>12</Value></In>"
        "<Out><Value>7</Value></Out>"
        "<CountQuality>Defect</CountQuality>"
        "</PassengerCountingService.SetCounterDataRequest>"
    )
    try:
        accepted = httpx.post(
            f"http://127.0.0.1:{port}/PassengerCountingService/SetCounterData",
            content=body.encode(),
            headers={"Content-Type": "application/xml"},
            timeout=5,
        )
        reading = httpx.get(f"http://127.0.0.1:{port}/PassengerCountingService/GetAllData", timeout=5)
    finally:
        listener.close()
    assert accepted.status_code == 200
    assert "<Value>4</Value>" in reading.text
    assert "<ObjectClass>Child</ObjectClass>" in reading.text
    assert "<Value>12</Value>" in reading.text
    assert "<Value>7</Value>" in reading.text
    assert "Defect" in reading.text


def _counter_field() -> str:
    return (
        "0000000007"
        "0000000002"
        "0000"
        "0001"
        + "0000" * 4
        + "0000"
        + "0000"
    )


def test_door_counts_subtract_children_from_the_global_count():
    raw = "12345" + _counter_field() + "\n\x00"
    assert door_counts(raw) == (6, 2)


def test_routes_match_the_apc_server():
    calls: list[str] = []

    def core(command: str) -> str:
        calls.append(command)
        if "00002JN0000" in command:
            return "12345" + _counter_field() + "\n\x00"
        return "ok\n\x00"

    get_all = serve(b"GET /PassengerCountingService/GetAllData HTTP/1.1\r\n\r\n", core)
    assert get_all.status == 200
    assert "GetAllDataResponse" in get_all.body
    assert "<Value>0</Value>" in get_all.body
    assert calls == []

    start = serve(b"POST /PassengerCountingService/StartCounting HTTP/1.1\r\n\r\n", core)
    assert "DataAccepted" in start.body
    assert "00001C0000" in calls[-2]
    assert "00001I0000" in calls[-1]

    stop = serve(b"POST /PassengerCountingService/StopCounting HTTP/1.1\r\n\r\n", core)
    assert "StopCountingResponse" in stop.body
    assert "00001E0000" in calls[-1]

    retrieve = serve(
        b"POST /PassengerCountingService/RetrieveSpecificDoorData HTTP/1.1\r\n\r\n",
        core,
        settings=ReplySettings(use_core=True),
    )
    assert "<Value>6</Value>" in retrieve.body
    assert "<Value>2</Value>" in retrieve.body

    form = ReplySettings(door_id="3", object_class="Child", entered=4, left=1, open_state="DoorsOpen")
    asked = (
        b"POST /PassengerCountingService/RetrieveSpecificDoorData HTTP/1.1\r\n"
        b"Content-Length: 88\r\n\r\n"
        b"<Request><DoorID><Value>2</Value></DoorID></Request>"
    )
    answered = serve(asked, core, settings=form)
    assert "<Value>2</Value>" in answered.body
    assert "<ObjectClass>Child</ObjectClass>" in answered.body
    assert "<Value>4</Value>" in answered.body
    assert "DoorsOpen" in answered.body

    stored = serve(
        b"POST /PassengerCountingService/SetCounterData HTTP/1.1\r\n\r\n"
        b"<Request><DoorID><Value>5</Value></DoorID>"
        b"<ObjectClass>Bike</ObjectClass><In><Value>9</Value></In><Out><Value>8</Value></Out></Request>",
        core,
        settings=form,
    )
    assert stored.applied is not None
    assert stored.applied.door_id == "5"
    assert stored.applied.object_class == "Bike"
    assert stored.applied.entered == 9
    assert stored.applied.left == 8
    refused = serve(
        b"POST /PassengerCountingService/StartCounting HTTP/1.1\r\n\r\n",
        core,
        settings=ReplySettings(accepted=False, error_text="sensor ocupado"),
    )
    assert "<Value>false</Value>" in refused.body
    assert "sensor ocupado" in refused.body

    missing = serve(b"GET /otra HTTP/1.1\r\n\r\n", core)
    assert missing.status == 404


def test_auto_door_mode_is_switched_to_manual():
    seen: list[str] = []

    def core(command: str) -> str:
        seen.append(command)
        if "READ_DRMODE" in command:
            return "00004Auto0000\n\x00"
        return "version\n\x00"

    notes = prepare_door(core)
    assert any("00012DRMODEManual0000" in command for command in seen)
    assert "Cambiamos a manual" in notes

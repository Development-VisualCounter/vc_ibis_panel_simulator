import queue
import socket

import pytest
from zeroconf import BadTypeInNameException
from zeroconf._utils.name import service_type_name

from ibis_bench.sntp import (
    POLL_COPY,
    SntpServer,
    build_response,
    describe,
    ntp_timestamp,
    poll_text,
    port_taken,
    service_info,
    windows_time_state,
)


def _client_request() -> bytes:
    packet = bytearray(48)
    packet[0] = (4 << 3) | 3
    packet[2] = 6
    packet[40:48] = b"\x01\x02\x03\x04\x05\x06\x07\x08"
    return bytes(packet)


def test_windows_time_query_reads_the_spanish_state_line():
    running = "NOMBRE_SERVICIO: w32time\n        ESTADO             : 4  RUNNING\n"
    stopped = "        ESTADO             : 1  STOPPED\n"
    assert windows_time_state(running) == 4
    assert windows_time_state(stopped) == 1
    assert windows_time_state("sin estado") is None


def test_port_taken_covers_the_windows_bind_errors():
    assert port_taken(OSError(10048, "en uso"))
    assert port_taken(PermissionError(13, "permiso"))
    assert port_taken(OSError(10049, "direccion")) is False


def test_service_info_matches_the_ibis_time_service():
    info = service_info("192.168.16.18")
    assert info.type == "_ibisip_udp._udp.local."
    assert info.name == "TimeService._ibisip_udp._udp.local."
    assert "TimeService" in info.name
    assert info.port == 123
    assert info.server == "192.168.16.18."
    assert info.parsed_addresses() == ["192.168.16.18"]
    assert info.properties[b"ver"] == b"2.1"
    assert info.properties[b"sntp-server"] == b"192.168.16.18"
    assert info.properties[b"timezone"] == b"UTC+1"


def test_time_service_name_is_rejected_by_strict_registration():
    name = "TimeService._ibisip_udp._udp.local."
    with pytest.raises(BadTypeInNameException):
        service_type_name(name, strict=True)
    assert service_type_name(name, strict=False) == "_ibisip_udp._udp.local."


def test_response_copies_the_client_transmit_time_and_answers_as_server():
    received = 1_700_000_000.5
    transmit = 1_700_000_000.75
    response = build_response(_client_request(), received, transmit)
    assert response[0] & 0x07 == 4
    assert (response[0] >> 3) & 0x07 == 4
    assert response[1] == 1
    assert response[12:16] == b"LOCL"
    assert response[24:32] == b"\x01\x02\x03\x04\x05\x06\x07\x08"
    assert response[32:40] == ntp_timestamp(received)
    assert response[40:48] == ntp_timestamp(transmit)
    assert "servidor" in describe(response)
    assert "cliente" in describe(_client_request())


def test_response_copies_the_client_poll_unless_one_is_chosen():
    assert build_response(_client_request(), 1.0, 1.0)[2] == 6
    assert build_response(_client_request(), 1.0, 1.0, POLL_COPY)[2] == 6
    assert build_response(_client_request(), 1.0, 1.0, 12)[2] == 12
    assert build_response(_client_request(), 1.0, 1.0, 99)[2] == 6


def test_poll_is_shown_in_seconds():
    assert poll_text(6) == "6 → 64 s"
    assert poll_text(10) == "10 → 1024 s (17 min)"
    assert poll_text(17) == "17 → 131072 s (36 h)"
    assert poll_text(0) == "0"
    assert "POLL 6 → 64 s" in describe(_client_request())


def test_poll_can_change_while_the_server_runs():
    server = SntpServer("127.0.0.1", queue.Queue(), 0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2)
    polls = []
    try:
        for poll in (POLL_COPY, 8, POLL_COPY):
            server.poll = poll
            sock.sendto(_client_request(), ("127.0.0.1", server.port))
            polls.append(sock.recvfrom(128)[0][2])
    finally:
        sock.close()
        server.close()
    assert polls == [6, 8, 6]


def test_server_records_request_and_response_with_the_peer_address():
    events: queue.Queue = queue.Queue()
    server = SntpServer("127.0.0.1", events, 0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2)
    try:
        sock.sendto(_client_request(), ("127.0.0.1", server.port))
        reply, addr = sock.recvfrom(128)
    finally:
        sock.close()
        server.close()
    assert addr[0] == "127.0.0.1"
    assert len(reply) == 48
    logged = []
    while True:
        try:
            logged.append(events.get_nowait())
        except queue.Empty:
            break
    assert [item.direction for item in logged] == ["Solicitud", "Respuesta"]
    assert logged[0].ip == "127.0.0.1"
    assert logged[1].ip == "127.0.0.1"
    assert logged[0].local_ip == "127.0.0.1"
    assert logged[1].local_ip == "127.0.0.1"
    assert logged[0].port == logged[1].port

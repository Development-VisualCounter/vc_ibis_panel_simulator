from datetime import datetime, timezone

import pytest
from zeroconf import BadTypeInNameException
from zeroconf._utils.name import service_type_name

from apc_simulator.publish import DEFAULT_PORT, Publisher, apc_service_info
from apc_simulator.time_sync import (
    create_sntp_packet,
    ntp_to_human,
    parse_sntp_response,
    polling_from_poll,
    sntp_target,
)


def test_apc_announcement_matches_the_publish_script():
    info = apc_service_info("192.168.16.33")
    assert info.type == "_ibisip_http._tcp.local."
    assert info.name == "PassengerCountingService._ibisip_http._tcp.local."
    assert info.port == DEFAULT_PORT
    assert info.server == "APC-1.local."
    assert info.parsed_addresses() == ["192.168.16.33"]
    assert info.properties[b"version"] == b"2.1"


def test_ibisip_http_is_rejected_by_strict_registration_and_accepted_otherwise():
    name = "PassengerCountingService._ibisip_http._tcp.local."
    with pytest.raises(BadTypeInNameException, match="ibisip_http"):
        service_type_name(name, strict=True)
    assert service_type_name(name, strict=False) == "_ibisip_http._tcp.local."


def test_publisher_registers_without_strict_name_checks(monkeypatch):
    calls: dict[str, object] = {}

    class FakeZeroconf:
        def __init__(self, interfaces):
            calls["interfaces"] = interfaces

        def register_service(self, info, **kwargs):
            calls["name"] = info.name
            calls["strict"] = kwargs.get("strict", True)

        def unregister_service(self, info):
            calls["unregistered"] = info.name

        def close(self):
            calls["closed"] = True

    monkeypatch.setattr("apc_simulator.publish.Zeroconf", FakeZeroconf)
    publisher = Publisher("192.168.16.33")
    publisher.close()
    assert calls["strict"] is False
    assert calls["name"] == "PassengerCountingService._ibisip_http._tcp.local."
    assert calls["closed"] is True


def test_sntp_packet_uses_client_mode_and_version_4():
    packet = create_sntp_packet(1_700_000_000.0)
    assert packet[0] == (4 << 3) | 3
    assert packet[1] == 0
    assert packet[2] == 4
    assert int.from_bytes(packet[-8:], "big") == 1_700_000_000 + 2_208_988_800


def test_poll_interval_follows_the_sync_script():
    assert polling_from_poll(4) == 16
    assert polling_from_poll(6) == 64
    assert polling_from_poll(10) == 1024
    assert polling_from_poll(12) == 4096
    assert polling_from_poll(14) == 16384
    assert polling_from_poll(7, 1024) == 1024


def test_ntp_to_human_formats_utc_as_hhmmssddmmyyyy():
    moment = datetime(2026, 6, 3, 9, 3, 59, tzinfo=timezone.utc)
    unix = int(moment.timestamp())
    human = ntp_to_human((unix + 2_208_988_800) << 32)
    assert human == "09035903062026"


def test_sntp_server_txt_replaces_the_service_address():
    assert sntp_target("192.168.16.33", 123, {}) == ("192.168.16.33", 123)
    assert sntp_target("192.168.16.33", 50123, {"sntp-server": "192.168.10.2"}) == (
        "192.168.10.2",
        50123,
    )


def test_legacy_sntp_host_txt_still_replaces_the_service_address():
    assert sntp_target("192.168.16.33", 50123, {"sntp-host": "192.168.10.2"}) == (
        "192.168.10.2",
        50123,
    )


def test_sntp_server_wins_over_sntp_host():
    txt = {"sntp-host": "192.168.10.9", "sntp-server": "192.168.10.2"}
    assert sntp_target("192.168.16.33", 123, txt) == ("192.168.10.2", 123)


def test_blank_sntp_server_falls_back_to_the_service_address():
    assert sntp_target("192.168.16.33", 123, {"sntp-server": " "}) == ("192.168.16.33", 123)


def test_parse_reads_the_receive_timestamp():
    moment = datetime(2026, 6, 3, 9, 3, 59, tzinfo=timezone.utc)
    receive = (int(moment.timestamp()) + 2_208_988_800) << 32
    packet = create_sntp_packet(1_700_000_000.0)
    raw = bytearray(packet)
    raw[2] = 6
    raw[32:40] = receive.to_bytes(8, "big")
    reply = parse_sntp_response(bytes(raw), ("192.168.10.2", 123))
    assert reply.human == "09035903062026"
    assert reply.polling_interval == 64
    assert reply.peer_ip == "192.168.10.2"



import socket
import xml.etree.ElementTree as ET

from ibis_bench.gnss import GnssEmitter, GnssFix, GnssSettings, advance, build_message


def _scalar(node, tag):
    child = node.find(tag)
    value = child.find("Value")
    return value.text if value is not None else child.text


def _parse(data: bytes) -> dict:
    root = ET.fromstring(data)
    lat, lon = root.find("latitude"), root.find("longitude")
    return {
        "latitude": {"degree": _scalar(lat, "Degree"), "direction": _scalar(lat, "Direction")},
        "longitude": {"degree": _scalar(lon, "Degree"), "direction": _scalar(lon, "Direction")},
        "speed": _scalar(root, "SpeedOverGround"),
        "satellites": _scalar(root, "NumberOfSatellites"),
    }


def test_message_reads_like_the_transit_ibis_gnss_listener():
    data = build_message(GnssFix(50.78875, 6.06268, 0.0, 90.0, 7))
    assert ET.fromstring(data).tag == "GNSSLocationService.Data"
    assert _parse(data) == {
        "latitude": {"degree": "50.78875", "direction": "N"},
        "longitude": {"degree": "6.06268", "direction": "E"},
        "speed": "0",
        "satellites": "7",
    }


def test_southern_and_western_coordinates_use_s_and_w():
    parsed = _parse(build_message(GnssFix(-33.45, -70.66, 12.5, 0.0, 4)))
    assert parsed["latitude"] == {"degree": "33.45000", "direction": "S"}
    assert parsed["longitude"] == {"degree": "70.66000", "direction": "W"}
    assert parsed["speed"] == "12.5"


def test_stopped_vehicle_keeps_its_position():
    fix = GnssFix(52.3767, 9.741, 0.0, 90.0, 7)
    assert advance(fix, 10) == fix


def test_vehicle_heading_north_moves_ten_meters_per_second_at_36_kmh():
    fix = advance(GnssFix(52.0, 9.0, 36.0, 0.0, 7), 1.0)
    assert abs((fix.latitude - 52.0) * 111_320.0 - 10.0) < 0.01
    assert abs(fix.longitude - 9.0) < 1e-9


def test_emitter_sends_datagrams_to_the_configured_target():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(3)
    port = receiver.getsockname()[1]
    settings = GnssSettings(GnssFix(52.3767, 9.741, 0.0, 90.0, 9), 0.1, "127.0.0.1", port)
    emitter = GnssEmitter("127.0.0.1", settings)
    try:
        first, _ = receiver.recvfrom(4096)
        second, _ = receiver.recvfrom(4096)
    finally:
        emitter.close()
        receiver.close()
    assert _parse(first)["satellites"] == "9"
    assert first == second
    _fix, sent, error = emitter.status()
    assert sent >= 2
    assert error == ""


def test_speed_change_reaches_the_next_datagrams_without_restarting():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(3)
    port = receiver.getsockname()[1]
    settings = GnssSettings(GnssFix(52.0, 9.0, 0.0, 0.0, 7), 0.1, "127.0.0.1", port)
    emitter = GnssEmitter("127.0.0.1", settings)
    try:
        assert _parse(receiver.recvfrom(4096)[0])["speed"] == "0"
        emitter.set_speed(30.0)
        speeds = [_parse(receiver.recvfrom(4096)[0])["speed"] for _ in range(3)]
    finally:
        emitter.close()
        receiver.close()
    assert speeds[-1] == "30"
    fix, _sent, _error = emitter.status()
    assert fix.speed_kmh == 30.0
    assert fix.latitude > 52.0

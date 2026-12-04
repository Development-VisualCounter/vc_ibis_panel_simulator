from ibis_bench.discovery import (
    choose_ipv4,
    detail_rows,
    interfaces_with_services,
    parse_instance,
    service_record,
    txt_dict,
)


class FakeInfo:
    port = 8080
    properties = {b"version": b"2.1", b"path": b"apc", b"operations": b"passengerdoorcount"}

    def parsed_addresses(self):
        return ["169.254.23.81", "192.168.16.33"]


def test_ip_list_hides_interfaces_without_an_ibis_service():
    interfaces = [
        ("Ethernet", "192.168.16.18"),
        ("VMware", "172.16.168.1"),
        ("Tailscale", "100.1.1.1"),
    ]
    seen = {
        "192.168.16.18": {"PassengerCountingService._ibisip_http._tcp.local."},
        "172.16.168.1": set(),
    }
    assert interfaces_with_services(interfaces, seen) == [("Ethernet", "192.168.16.18")]


def test_choose_ipv4_skips_link_local_when_another_address_exists():
    assert choose_ipv4(["169.254.23.81", "192.168.16.33"]) == "192.168.16.33"
    assert choose_ipv4(["169.254.1.5"]) == "169.254.1.5"
    assert choose_ipv4(["fe80::1"]) is None


def test_instance_name_keeps_the_device_suffix():
    service, device = parse_instance(
        "PassengerCountingService_i6_0600006653._ibisip_http._tcp.local."
    )
    assert service == "PassengerCountingService"
    assert device == "i6_0600006653"
    assert parse_instance("PassengerCountingService._ibisip_http._tcp.local.") == (
        "PassengerCountingService",
        "",
    )


def test_service_record_from_a_fake_service_info():
    record = service_record(
        "_ibisip_http._tcp.local.",
        "PassengerCountingService._ibisip_http._tcp.local.",
        FakeInfo(),
    )
    assert record.ipv4 == "192.168.16.33"
    assert record.port == 8080
    assert record.txt == {"version": "2.1", "path": "apc", "operations": "passengerdoorcount"}
    assert record.operations == ["passengerdoorcount"]
    assert record.http is True
    assert record.addresses == ("169.254.23.81", "192.168.16.33")
    details = detail_rows(record)
    assert ("Servicio", "_ibisip_http._tcp.local.") in details
    assert ("Dirección IP", "169.254.23.81") in details
    assert ("Dirección IP", "192.168.16.33") in details
    assert ("Puerto", "8080") in details
    assert ("path", "apc") in details
    assert ("operations", "passengerdoorcount") in details
    udp = service_record("_ibisip_udp._udp.local.", "TimeService._ibisip_udp._udp.local.", FakeInfo())
    assert udp.http is False
    assert txt_dict({b"version": None}) == {"version": ""}

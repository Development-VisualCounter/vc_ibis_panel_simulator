"""Campos opcionales estándar del CIS simulado: todos de VDV 301-2-3 (tabla 3) o de IBIS-IP common V2.2.

Se validan contra el envoltorio de la tabla 3 con los tipos oficiales, y se comprueba que lo que
lee transitIBISInterface no cambia al activarlos.
"""

import json
import shutil
import xml.etree.ElementTree as ET
from dataclasses import asdict, replace

import pytest

from ibis_bench.cis import NAPLES_LINE_1, PT_SUBMODES, TRIP_STATES, CisData, build_all_data
from test_cis import _WRAPPER, ALL_DATA_FIELDS, NOW, _find, _scalar, _schema_dir

FULL = replace(
    CisData(),
    current_index=13,  # Museo: tiene transbordo y nombre alternativo
    door_state="DoorsOpen",
    stop_requested=True,
    in_panic=True,
    speaker_active=True,
    stop_information_active=False,
    timetable_delay=-45,
    trip_state="TripBreak",
)


@pytest.fixture(scope="module")
def schema(tmp_path_factory):
    source = _schema_dir()
    if source is None:
        pytest.skip("no están IBIS-IP_common_V2.2.xsd y sus enumeraciones")
    from lxml import etree

    folder = tmp_path_factory.mktemp("xsd")
    for name in ("IBIS-IP_common_V2.2.xsd", "IBIS-IP_Enumerations_V2.2.xsd"):
        shutil.copy(source / name, folder / name)
    (folder / "AllData.xsd").write_text(_WRAPPER, encoding="utf-8")
    return etree.XMLSchema(etree.parse(str(folder / "AllData.xsd")))


def _valid(schema, data):
    from lxml import etree

    document = etree.fromstring(build_all_data(data, NOW))
    assert schema.validate(document), schema.error_log
    return ET.fromstring(build_all_data(data, NOW))


def test_with_every_option_all_seventeen_fields_of_table_3_are_sent_and_valid(schema):
    root = _valid(schema, FULL)
    sent = [child.tag for child in root.find("AllData")]
    assert sorted(set(sent), key=ALL_DATA_FIELDS.index) == list(ALL_DATA_FIELDS)
    assert sent.count("TripInformation") == 2
    all_data = root.find("AllData")
    assert all_data.findtext("InPanic/Value") == "true"
    assert all_data.findtext("SpeakerActive/Value") == "true"
    assert all_data.findtext("StopInformationActive/Value") == "false"
    assert all_data.findtext("TripState") == "TripBreak"
    assert all_data.findtext("MyOwnVehicleMode/PtMainMode") == "MetroSubmode"
    assert all_data.findtext("MyOwnVehicleMode/MetroSubmode") == "metro"


def test_every_optional_element_of_the_common_structures_appears(schema):
    root = _valid(schema, FULL)
    tags = {element.tag for element in root.iter()}
    for tag in (
        # TripInformationStructure
        "TimetableDelay", "AdditionalTextMessage", "AdditionalAnnouncement", "RouteDirection", "LocationState",
        # StopInformationStructure
        "StopAlternativeName", "Platform", "StopAnnouncement", "ArrivalScheduled", "DepartureScheduled",
        "RecordedArrivalTime", "DistanceToNextStop", "Connection", "FareZone",
        # DisplayContent, LineInformation, Destination, ViaPoint
        "DisplayContentRef", "LineShortName", "LineCode", "DestinationShortName", "ViaPoint", "PlaceRef",
        "PlaceName", "PlaceShortName", "ViaPointDisplayPriority", "AdditionalInformation",
        # ConnectionStructure
        "ConnectionRef", "ConnectionType", "ConnectionState", "TransportMode", "VehicleTypeRef",
        "ConnectionMode", "ExpectedDepartureTime", "ScheduledDepartureTime",
        # Announcement
        "AnnouncementRef", "AnnouncementText", "AnnouncementTTSText", "PeriodicalInformation",
    ):
        assert tag in tags, tag
    trips = root.findall("AllData/TripInformation")
    assert trips[0].findtext("TimetableDelay/Value") == "-45"
    assert trips[1].findtext("TripRef/Value") == "L1-0815-R"
    assert trips[1].findtext("RouteDirection") == "Backward"
    assert trips[1].find("LocationState") is None, "el viaje siguiente no tiene posición"
    museo = trips[0].findall("StopSequence/StopPoint")[12]
    assert museo.findtext("Connection/DisplayContent/LineInformation/LineRef/Value") == "L2"
    assert museo.findtext("Connection/DisplayContent/Destination/DestinationName/Value") == "Pozzuoli"
    assert museo.find("RecordedArrivalTime") is not None, "con puertas abiertas en la parada actual"


@pytest.mark.parametrize("trip_state", TRIP_STATES)
def test_every_trip_state_is_valid(schema, trip_state):
    _valid(schema, replace(FULL, trip_state=trip_state))


@pytest.mark.parametrize(
    "main, sub", [(main, sub) for main, subs in PT_SUBMODES.items() for sub in (subs or ("",))]
)
def test_every_netex_mode_and_submode_is_valid(schema, main, sub):
    _valid(schema, replace(FULL, pt_main_mode=main, pt_submode=sub))


def test_without_options_only_the_minimal_set_is_sent(schema):
    root = _valid(schema, replace(FULL, optional_fields=False))
    assert [child.tag for child in root.find("AllData")] == [
        "TimeStamp", "VehicleRef", "DefaultLanguage", "TripInformation", "CurrentStopIndex", "RouteDeviation",
        "DoorState", "VehicleStopRequested", "ExitSide", "MovingDirectionForward", "VehicleMode",
    ]
    tags = {element.tag for element in root.iter()}
    assert not tags & {"Connection", "ViaPoint", "Platform", "StopAnnouncement", "TimetableDelay"}


def test_empty_stop_fields_are_simply_left_out(schema):
    bare = tuple(replace(stop, alt_name="", platform="", fare_zone="", distance_m=0, connection="")
                 for stop in NAPLES_LINE_1)
    root = _valid(schema, replace(FULL, stops=bare, additional_text="", global_text="", next_trip=False))
    tags = {element.tag for element in root.iter()}
    assert not tags & {"StopAlternativeName", "Platform", "FareZone", "DistanceToNextStop", "Connection",
                       "GlobalDisplayContent", "AdditionalTextMessage", "AdditionalAnnouncement",
                       "AdditionalInformation"}
    assert len(root.findall("AllData/TripInformation")) == 1


# Lo que extrae hoy CisConsumerTask.parse (taskCis.py) en Python 3, campo por campo.
def _task_cis_parse_full(data):
    root = ET.fromstring(data)
    all_data = _find(root, "AllData")
    current = _scalar(all_data, "CurrentStopIndex")
    stop = {}
    for point in [c for c in all_data.iter() if c.tag.split("}")[-1] == "StopPoint"]:
        if _scalar(point, "StopIndex") == current:
            line = _find(point, "LineInformation")
            stop = {
                "stop_ref": _scalar(point, "StopRef"),
                "stop_name": _scalar(point, "StopName"),
                "destination": _scalar(_find(point, "Destination"), "DestinationName"),
                "line_ref": _scalar(line, "LineRef"),
                "line_name": _scalar(line, "LineName"),
                "line_number": _scalar(line, "LineNumber"),
            }
            break
    trip = _find(all_data, "TripInformation")
    parsed = {
        "vehicle_id": _scalar(all_data, "VehicleRef"),
        "service_journey_id": _scalar(trip, "TripRef"),
        "route_direction": _scalar(trip, "RouteDirection"),
        "stop_index": current,
        "location_state": _scalar(trip, "LocationState"),
    }
    parsed.update(stop)
    for element in ("RouteDeviation", "DoorState", "VehicleStopRequested", "ExitSide", "MovingDirectionForward",
                    "VehicleMode"):
        parsed[element] = _scalar(all_data, element)
    return parsed


@pytest.mark.parametrize("index", [1, 9, 13, 16, 19])
def test_transit_ibis_interface_reads_the_same_with_or_without_options(index):
    data = replace(FULL, current_index=index)
    minimal = _task_cis_parse_full(build_all_data(replace(data, optional_fields=False), NOW))
    extended = _task_cis_parse_full(build_all_data(data, NOW))
    assert extended == minimal
    assert extended["stop_ref"] == NAPLES_LINE_1[index - 1].ref
    assert extended["line_ref"] == "L1" and extended["destination"] == "Garibaldi"


def test_settings_saved_before_the_options_existed_still_load():
    from ibis_bench.ui.main_window import _load_cis

    class Fake:
        def __init__(self, raw):
            self.raw = raw

        def value(self, key, default=None):
            return self.raw if key == "cis_data" else default

    old = asdict(CisData())
    for key in ("optional_fields", "trip_state", "pt_main_mode", "pt_submode", "in_panic", "speaker_active",
                "stop_information_active", "timetable_delay", "additional_text", "global_text", "next_trip"):
        old.pop(key)
    old["stops"] = [{"ref": s.ref, "name": s.name, "minutes": s.minutes} for s in NAPLES_LINE_1]
    loaded = _load_cis(Fake(json.dumps(old)))
    assert loaded.optional_fields is True
    assert loaded.stops[0].ref == "L1-PSC" and loaded.stops[0].platform == ""
    roundtrip = _load_cis(Fake(json.dumps(asdict(FULL))))
    assert roundtrip == FULL


def test_the_cis_page_shows_and_returns_every_optional_field():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from ibis_bench.ui.cis_page import CisPage

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    custom = replace(FULL, pt_main_mode="BusSubmode", pt_submode="nightBus", global_text="Deposito",
                     additional_text="Attenzione", next_trip=False)
    page = CisPage(custom)
    assert page.values() == custom
    assert page.pt_submode.count() == len(PT_SUBMODES["BusSubmode"])
    page.optional_box.setChecked(False)
    assert not page.trip_state.isEnabled()
    assert page.values() == replace(custom, optional_fields=False)
    page.deleteLater()
    app.processEvents()

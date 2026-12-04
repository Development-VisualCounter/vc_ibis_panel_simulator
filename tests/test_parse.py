from ibis_bench.parse import parse_document

V38_RETRIEVE = """<?xml version="1.0" encoding="UTF-8"?>
<PassengerCountingService.RetrieveSpecificDoorDataResponse
  xmlns="http://www.w3.org/2001/XMLSchema"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <SpecificDoorData>
    <TimeStamp><Value>2026-06-03T09:03:59+02:00</Value></TimeStamp>
    <CountingData>
      <DoorID><Value>1</Value></DoorID>
      <Count>
        <ObjectClass>Adult</ObjectClass>
        <In><Value>7</Value></In>
        <Out><Value>2</Value></Out>
        <CountQuality>Regular</CountQuality>
      </Count>
      <State>
        <OpenState><Value>SingleDoorOpen</Value></OpenState>
        <OperationState><Value>Normal</Value></OperationState>
      </State>
    </CountingData>
  </SpecificDoorData>
</PassengerCountingService.RetrieveSpecificDoorDataResponse>
"""


def test_v38_retrieve_ignores_the_xsd_namespace_and_reads_door_state():
    parsed = parse_document(V38_RETRIEVE)
    assert parsed.parse_error == ""
    assert len(parsed.counts) == 1
    row = parsed.counts[0]
    assert row.door_id == "1"
    assert row.object_class == "Adult"
    assert row.in_count == "7"
    assert row.out_count == "2"
    assert row.quality == "Regular"
    assert row.open_state == "SingleDoorOpen"
    assert row.operation_state == "Normal"
    assert row.timestamp == "2026-06-03T09:03:59+02:00"


def test_plain_text_value_and_error_code():
    xml = """
    <CountingData>
      <DoorID>4</DoorID>
      <Count>
        <ObjectClass>Child</ObjectClass>
        <In>5<ErrorCode>FaultData</ErrorCode></In>
        <Out><Value>1</Value></Out>
      </Count>
    </CountingData>
    """
    row = parse_document(xml).counts[0]
    assert row.door_id == "4"
    assert row.in_count == "5"
    assert row.in_error == "FaultData"
    assert row.out_count == "1"


def test_operation_error_and_missing_fields():
    error = parse_document(
        "<PassengerCountingService.GetAllDataResponse>"
        "<OperationErrorMessage><Value>sensor ocupado</Value></OperationErrorMessage>"
        "</PassengerCountingService.GetAllDataResponse>"
    )
    assert error.operation_error == "sensor ocupado"
    assert error.counts == []
    empty = parse_document("<PassengerCountingService.GetAllDataResponse/>")
    assert empty.operation_error == ""
    assert empty.counts == []
    broken = parse_document("<no-cierra")
    assert broken.parse_error


def test_device_service_and_counting_state():
    xml = """
    <DeviceManagementService.GetDeviceInformationResponse>
      <DeviceInformation>
        <DeviceName><Value>APC-1</Value></DeviceName>
        <Manufacturer><Value>iris</Value></Manufacturer>
        <SerialNumber><Value>0600006653</Value></SerialNumber>
        <DeviceClass>APC</DeviceClass>
        <WebInterfaceAddress><Value>http://192.168.16.33/</Value></WebInterfaceAddress>
        <DataVersionList>
          <DataVersion>
            <DataType><Value>Firmware</Value></DataType>
            <VersionRef><Value>5.1</Value></VersionRef>
          </DataVersion>
        </DataVersionList>
      </DeviceInformation>
    </DeviceManagementService.GetDeviceInformationResponse>
    """
    parsed = parse_document(xml)
    assert parsed.device_name == "APC-1"
    assert parsed.manufacturer == "iris"
    assert parsed.serial_number == "0600006653"
    assert parsed.device_class == "APC"
    assert parsed.versions[0].data_type == "Firmware"
    assert parsed.versions[0].version_ref == "5.1"

    status = parse_document(
        "<DeviceManagementService.GetDeviceStatusResponse>"
        "<DeviceState>running</DeviceState>"
        "</DeviceManagementService.GetDeviceStatusResponse>"
    )
    assert status.device_state == "running"

    services = parse_document(
        """
        <Root>
          <ServiceInformation>
            <Service>
              <ServiceName>PassengerCountingService</ServiceName>
              <IBIS-IP-Version><Value>2.1</Value></IBIS-IP-Version>
            </Service>
            <Autostart><Value>true</Value></Autostart>
          </ServiceInformation>
          <ServiceSpecificationWithState>
            <ServiceSpecification>
              <ServiceName>DoorStateService</ServiceName>
              <IBIS-IP-Version><Value>2.1</Value></IBIS-IP-Version>
            </ServiceSpecification>
            <ServiceState>standby</ServiceState>
          </ServiceSpecificationWithState>
        </Root>
        """
    )
    by_name = {item.name: item for item in services.services}
    assert by_name["PassengerCountingService"].autostart == "true"
    assert by_name["PassengerCountingService"].version == "2.1"
    assert by_name["DoorStateService"].state == "standby"

    state = parse_document(
        """
        <PassengerCountingService.CountingStatesStructure>
          <TimeStamp><Value>2026-06-03T10:00:00</Value></TimeStamp>
          <CountingStates>
            <DoorID><Value>1</Value></DoorID>
            <CountingState>Started</CountingState>
          </CountingStates>
        </PassengerCountingService.CountingStatesStructure>
        """
    )
    assert state.counting_states[0].door_id == "1"
    assert state.counting_states[0].state == "Started"
    assert state.counting_states[0].timestamp == "2026-06-03T10:00:00"


def test_subscribe_active_and_data_accepted():
    active = parse_document(
        "<PassengerCountingService.SubscribeAllDataResponse>"
        "<Active><Value>true</Value></Active>"
        "</PassengerCountingService.SubscribeAllDataResponse>"
    )
    assert active.subscribe_active is True
    rejected = parse_document(
        "<PassengerCountingService.StartCountingResponse>"
        "<DataAcceptedResponseData>"
        "<DataAccepted><Value>false</Value></DataAccepted>"
        "<ErrorInformation><Value>puerta desconocida</Value></ErrorInformation>"
        "</DataAcceptedResponseData>"
        "</PassengerCountingService.StartCountingResponse>"
    )
    assert rejected.data_accepted is False
    assert rejected.error_information == "puerta desconocida"


def test_door_state_rows():
    parsed = parse_document(
        """
        <DoorStateService.GetDoorOpenStatesResponse>
          <DoorOpenStates>
            <TimeStamp><Value>2026-06-03T11:00:00</Value></TimeStamp>
            <DoorID><Value>2</Value></DoorID>
            <OpenState><Value>DoorsOpen</Value></OpenState>
          </DoorOpenStates>
        </DoorStateService.GetDoorOpenStatesResponse>
        """
    )
    assert parsed.door_states[0].door_id == "2"
    assert parsed.door_states[0].open_state == "DoorsOpen"
    assert parsed.door_states[0].timestamp == "2026-06-03T11:00:00"

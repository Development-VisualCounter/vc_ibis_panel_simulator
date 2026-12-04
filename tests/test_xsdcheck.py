from pathlib import Path

import pytest

from ibis_bench.model import DEFAULT_SCHEMA_DIR
from ibis_bench.xsdcheck import validate

SCHEMA = Path(DEFAULT_SCHEMA_DIR)
VALID = """<?xml version="1.0" encoding="UTF-8"?>
<PassengerCountingService.GetAllDataResponse>
  <AllData>
    <TimeStamp><Value>2026-06-03T09:03:59</Value></TimeStamp>
    <CountingData>
      <DoorID><Value>1</Value></DoorID>
      <Count>
        <ObjectClass>Adult</ObjectClass>
        <In><Value>0</Value></In>
        <Out><Value>0</Value></Out>
      </Count>
    </CountingData>
  </AllData>
</PassengerCountingService.GetAllDataResponse>
"""
INVALID = "<PassengerCountingService.GetAllDataResponse><Nope/></PassengerCountingService.GetAllDataResponse>"


def test_schema_dir_missing_is_a_skip_not_a_failure(tmp_path):
    ok, message = validate(tmp_path, "PassengerCountingService", VALID)
    assert ok is None
    assert "no está el esquema" in message


@pytest.mark.skipif(not SCHEMA.is_dir(), reason="los XSD locales no están en esta máquina")
def test_local_schemas_accept_a_counting_response_and_reject_an_unknown_element():
    ok, message = validate(SCHEMA, "PassengerCountingService", VALID)
    assert ok is True, message
    bad, detail = validate(SCHEMA, "PassengerCountingService", INVALID)
    assert bad is False
    assert detail

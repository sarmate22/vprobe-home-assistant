"""Exercise the configuration, device registry and polling with synthetic probes."""

from datetime import timedelta

import pytest

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_API_KEY, CONF_NAME, STATE_UNAVAILABLE
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.dt import utcnow
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.vprobe.const import (
    CONF_POLL_INTERVAL,
    CONF_SERIAL_NUMBER,
    DOMAIN,
    LIVE_DATA_URL,
    SUBENTRY_PROBE,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

_KEY = "synthetic-test-key"
_REPLACEMENT_KEY = "synthetic-replacement-key"
_FIRST_SERIAL = "123"
_SECOND_SERIAL = "456"


def mock_probe(http, serial, *, key=_KEY, status=200, **overrides):
    sample = {
        "sn": int(serial),
        "moisture": 32.5,
        "tmp": 21.6,
        "hum": 46,
        "light": 800,
        "batt": 2.67,
        "ts": 1760000000,
        "rssi": -62,
        "ms1": 0,
        "ms2": 32,
        "ms3": 42,
        "mSnrs": 2,
        "lightInd": 0,
        "tempInd": 1,
        "humInd": 2,
        "moistureInd": 0,
        "message": ["N220", "N241", "N999"],
        "rev": 31,
        "SENSORS": "example units",
        "INDICATORS": "example legend",
    }
    sample.update(overrides)
    if sample["rev"] is None:
        del sample["rev"]
    http.get(
        LIVE_DATA_URL,
        params={"api-key": key, "vprobe-sn": serial},
        status=status,
        json=sample,
    )


async def set_up_account(hass, http):
    mock_probe(http, _FIRST_SERIAL)
    start = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert start["type"] == FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        start["flow_id"],
        {CONF_API_KEY: _KEY, CONF_NAME: "Test Fern", CONF_SERIAL_NUMBER: "000123"},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


async def add_probe(hass, entry, serial, name):
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PROBE), context={"source": SOURCE_USER}
    )
    return await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {CONF_SERIAL_NUMBER: serial, CONF_NAME: name}
    )


def sensor_state(hass, serial, field):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"vprobe_{serial}_{field}")
    assert entity_id
    state = hass.states.get(entity_id)
    assert state
    return state


async def test_creates_native_devices_and_preserves_entity_ids_on_rename(hass, aioclient_mock):
    entry = await set_up_account(hass, aioclient_mock)
    mock_probe(aioclient_mock, _SECOND_SERIAL)
    assert (await add_probe(hass, entry, _SECOND_SERIAL, "Test Ivy"))["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    original = {}
    for serial, name in [(_FIRST_SERIAL, "Test Fern"), (_SECOND_SERIAL, "Test Ivy")]:
        device = next(
            item for item in dr.async_entries_for_config_entry(devices, entry.entry_id)
            if (DOMAIN, serial) in item.identifiers
        )
        assert device is not None
        assert device.name == name
        assert device.serial_number == serial
        original[serial] = device.id
        assert len(er.async_entries_for_device(entities, device.id)) == 16

    first_entity = sensor_state(hass, _FIRST_SERIAL, "soil_moisture").entity_id
    first_probe = next(
        probe for probe in entry.subentries.values() if probe.unique_id == _FIRST_SERIAL
    )
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PROBE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": first_probe.subentry_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {CONF_NAME: "Renamed Fern"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert devices.async_get(original[_FIRST_SERIAL]).name == "Renamed Fern"
    assert sensor_state(hass, _FIRST_SERIAL, "soil_moisture").entity_id == first_entity

    assert hass.config_entries.async_remove_subentry(entry, first_probe.subentry_id)
    await hass.async_block_till_done()
    assert devices.async_get(original[_FIRST_SERIAL]) is None
    assert hass.states.get(first_entity) is None
    assert sensor_state(hass, _SECOND_SERIAL, "soil_moisture").state == "32.5"


async def test_one_cloud_request_per_probe_and_partial_failure_recovery(hass, aioclient_mock):
    entry = await set_up_account(hass, aioclient_mock)
    mock_probe(aioclient_mock, _SECOND_SERIAL)
    await add_probe(hass, entry, _SECOND_SERIAL, "Test Ivy")
    await hass.async_block_till_done()
    assert sensor_state(hass, _FIRST_SERIAL, "top_soil_moisture").state == "0"
    assert sensor_state(hass, _FIRST_SERIAL, "light_status").state == "Green"
    assert sensor_state(hass, _FIRST_SERIAL, "temperature_status").state == "Orange"
    assert sensor_state(hass, _FIRST_SERIAL, "humidity_status").state == "Red"
    messages = sensor_state(hass, _FIRST_SERIAL, "vplants_messages")
    assert messages.state == "Insufficient sunlight · Air is too humid · Unknown Vplants message"
    assert messages.attributes["message"] == ["N220", "N241", "N999"]
    assert messages.attributes["descriptions"] == [
        "Insufficient sunlight", "Air is too humid", "Unknown Vplants message",
    ]
    assert messages.attributes["rev"] == 31

    aioclient_mock.clear_requests()
    mock_probe(aioclient_mock, _FIRST_SERIAL, status=503)
    mock_probe(aioclient_mock, _SECOND_SERIAL, ms1=None, rev=99)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2
    assert sensor_state(hass, _FIRST_SERIAL, "soil_moisture").state == STATE_UNAVAILABLE
    assert sensor_state(hass, _SECOND_SERIAL, "soil_moisture").state == "32.5"
    assert sensor_state(hass, _SECOND_SERIAL, "top_soil_moisture").state == STATE_UNAVAILABLE
    assert sensor_state(hass, _SECOND_SERIAL, "vplants_messages").state == messages.state

    aioclient_mock.clear_requests()
    mock_probe(aioclient_mock, _FIRST_SERIAL, message=[])
    mock_probe(aioclient_mock, _SECOND_SERIAL, rev=None, message=["N220"])
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2
    assert sensor_state(hass, _FIRST_SERIAL, "vplants_messages").state == "No messages"
    without_revision = sensor_state(hass, _SECOND_SERIAL, "vplants_messages")
    assert without_revision.state == "Insufficient sunlight"
    assert "rev" not in without_revision.attributes


async def test_serial_number_guidance_is_loaded_for_both_forms(hass, aioclient_mock):
    await set_up_account(hass, aioclient_mock)
    config = await async_get_translations(hass, "en", "config", {DOMAIN})
    probes = await async_get_translations(hass, "en", "config_subentries", {DOMAIN})
    assert config[
        "component.vprobe.config.step.user.data_description.serial_number"
    ] == "Don’t include leading zeros."
    assert probes[
        "component.vprobe.config_subentries.probe.step.user.data_description.serial_number"
    ] == "Don’t include leading zeros."


async def test_settings_update_changes_polling_and_rejects_bad_keys(hass, aioclient_mock):
    entry = await set_up_account(hass, aioclient_mock)
    assert entry.runtime_data.update_interval == timedelta(minutes=30)
    previous = entry.runtime_data
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_POLL_INTERVAL: 5}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.runtime_data is not previous
    assert entry.runtime_data.update_interval == timedelta(minutes=5)
    assert entry.data[CONF_API_KEY] == _KEY

    aioclient_mock.clear_requests()
    mock_probe(aioclient_mock, _FIRST_SERIAL)
    now = utcnow()
    async_fire_time_changed(hass, now + timedelta(minutes=4))
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0
    async_fire_time_changed(hass, now + timedelta(minutes=5, seconds=1))
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1

    aioclient_mock.clear_requests()
    mock_probe(aioclient_mock, _FIRST_SERIAL, key=_REPLACEMENT_KEY, status=403)
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_POLL_INTERVAL: 7, CONF_API_KEY: _REPLACEMENT_KEY}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_API_KEY] == _KEY
    assert entry.data[CONF_POLL_INTERVAL] == 5
    assert _REPLACEMENT_KEY not in repr(result["data_schema"].schema)


async def test_duplicate_serial_and_reauthentication(hass, aioclient_mock):
    entry = await set_up_account(hass, aioclient_mock)
    request_count = aioclient_mock.call_count
    duplicate = await add_probe(hass, entry, "000123", "Duplicate")
    assert duplicate["errors"] == {CONF_SERIAL_NUMBER: "duplicate_probe"}
    assert aioclient_mock.call_count == request_count

    aioclient_mock.clear_requests()
    mock_probe(aioclient_mock, _FIRST_SERIAL, key=_REPLACEMENT_KEY)
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_API_KEY: _REPLACEMENT_KEY}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_API_KEY] == _REPLACEMENT_KEY
    assert sensor_state(hass, _FIRST_SERIAL, "soil_moisture").state == "32.5"

"""Expose each probe's live readings under one Home Assistant device."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_NAME, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SERIAL_NUMBER, DOMAIN, SUBENTRY_PROBE
from .coordinator import VprobeConfigEntry, VprobeCoordinator

_STATUS = {0: "Green", 1: "Orange", 2: "Red"}

# Published Vplants message table, revision 31. A reading can include a known
# code without identifying which revision of the table it uses.
_MESSAGES = {
    "N010": "Watering due on schedule",
    "N011": "Soil is draining poorly",
    "N012": "Needs more water",
    "N013": "Pot drainage may be obstructed",
    "N020": "Sunlight is too weak",
    "N021": "Sunlight is too strong",
    "N030": "Air is dangerously cold",
    "N031": "Air is dangerously hot",
    "N040": "Relative humidity below range",
    "N041": "Relative humidity above range",
    "N070": "Watering is overdue",
    "N201": "Multi-depth probe only partly inserted",
    "N210": "Soil is too dry",
    "N211": "Soil is too wet",
    "N220": "Insufficient sunlight",
    "N221": "Sunlight is above range",
    "N230": "Air is too cold",
    "N231": "Air is too hot",
    "N240": "Air is too dry",
    "N241": "Air is too humid",
    "N246": "Humidity has reached 100%",
    "N301": "Setup finished",
    "N340": "A plant photo is requested",
    "N350": "Care report is ready",
    "N410": "Plant reported healthy",
    "N411": "Healthy plant reminder",
    "N700": "Sensor disconnected",
    "N710": "Probe offline",
    "N711": "Probe did not respond",
    "N800": "Plant assessment underway",
    "N810": "Identifying plant",
    "N811": "Plant identified",
}


def _message_descriptions(codes: Any) -> list[str] | None:
    if not isinstance(codes, list) or any(not isinstance(code, str) for code in codes):
        return None
    return [_MESSAGES.get(code, "Unknown Vplants message") for code in codes]


def _measurement(value: Any) -> int | float | None:
    if type(value) is int or (isinstance(value, float) and isfinite(value)):
        return value
    return None


def _timestamp(value: Any) -> datetime | None:
    if _measurement(value) is None:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


@dataclass(frozen=True, kw_only=True)
class ProbeSensorDescription(SensorEntityDescription):
    """Identify the source field and the type of data it carries."""

    field: str


def _numeric_sensor(
    key: str,
    field: str,
    device_class: SensorDeviceClass,
    unit: str,
    *,
    diagnostic: bool = False,
) -> ProbeSensorDescription:
    return ProbeSensorDescription(
        key=key,
        translation_key=key,
        field=field,
        device_class=device_class,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
    )


_SENSORS = (
    _numeric_sensor("soil_moisture", "moisture", SensorDeviceClass.MOISTURE, "%"),
    _numeric_sensor("air_temperature", "tmp", SensorDeviceClass.TEMPERATURE, "°C"),
    _numeric_sensor("humidity", "hum", SensorDeviceClass.HUMIDITY, "%"),
    _numeric_sensor("light", "light", SensorDeviceClass.ILLUMINANCE, "lx"),
    _numeric_sensor(
        "battery_voltage", "batt", SensorDeviceClass.VOLTAGE, "V", diagnostic=True
    ),
    ProbeSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        field="ts",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _numeric_sensor(
        "wifi_signal", "rssi", SensorDeviceClass.SIGNAL_STRENGTH, "dBm", diagnostic=True
    ),
    _numeric_sensor("top_soil_moisture", "ms1", SensorDeviceClass.MOISTURE, "%"),
    _numeric_sensor("middle_soil_moisture", "ms2", SensorDeviceClass.MOISTURE, "%"),
    _numeric_sensor("bottom_soil_moisture", "ms3", SensorDeviceClass.MOISTURE, "%"),
    ProbeSensorDescription(
        key="active_moisture_sensors",
        translation_key="active_moisture_sensors",
        field="mSnrs",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    *(
        ProbeSensorDescription(
            key=key,
            translation_key=key,
            field=field,
            device_class=SensorDeviceClass.ENUM,
            options=list(_STATUS.values()),
        )
        for key, field in (
            ("light_status", "lightInd"),
            ("temperature_status", "tempInd"),
            ("humidity_status", "humInd"),
            ("moisture_status", "moistureInd"),
        )
    ),
    ProbeSensorDescription(
        key="vplants_messages", translation_key="vplants_messages", field="message"
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VprobeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Register sixteen entities on the native device for each probe."""
    for probe in entry.get_subentries_of_type(SUBENTRY_PROBE):
        async_add_entities(
            [VprobeSensor(entry.runtime_data, probe, sensor) for sensor in _SENSORS],
            config_subentry_id=probe.subentry_id,
        )


class VprobeSensor(CoordinatorEntity[VprobeCoordinator], SensorEntity):
    """Expose a field from a probe's latest shared sample."""

    _attr_has_entity_name = True
    entity_description: ProbeSensorDescription

    def __init__(
        self,
        coordinator: VprobeCoordinator,
        probe: ConfigSubentry,
        description: ProbeSensorDescription,
    ) -> None:
        super().__init__(coordinator, context=probe.data[CONF_SERIAL_NUMBER])
        self.entity_description = description
        self._serial = probe.data[CONF_SERIAL_NUMBER]
        self._attr_unique_id = f"vprobe_{self._serial}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._serial)},
            name=probe.data[CONF_NAME],
            manufacturer="Vortex Vitality",
            model="Vprobe",
            serial_number=self._serial,
        )

    @property
    def _sample(self) -> Mapping[str, Any]:
        return self.coordinator.data.get(self._serial, {})

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> int | float | str | datetime | None:
        field = self.entity_description.field
        value = self._sample.get(field)
        if field == "ts":
            return _timestamp(value)
        if field == "message":
            return self._message_summary(value)
        if self.entity_description.device_class is SensorDeviceClass.ENUM:
            return _STATUS.get(value) if type(value) is int else None
        if field == "mSnrs":
            return value if type(value) is int else None
        return _measurement(value)

    def _message_summary(self, codes: Any) -> str | None:
        descriptions = _message_descriptions(codes)
        if descriptions is None:
            return None
        if not descriptions:
            return "No messages"
        summary = " · ".join(descriptions)
        return summary if len(summary) <= 255 else f"{summary[:254]}…"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.field != "message":
            return None
        attributes = {
            key: self._sample[key]
            for key in ("message", "rev", "sn", "SENSORS", "INDICATORS")
            if key in self._sample
        }
        descriptions = _message_descriptions(self._sample.get("message"))
        if descriptions is not None:
            attributes["descriptions"] = descriptions
        return attributes

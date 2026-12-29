"""Sensoren."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import voluptuous as vol

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import STATUSES
from .coordinator import MeterConfigEntry, MeterData
from .entity import MeterEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MeterSensorDescription(SensorEntityDescription):
    """Beschreibung mit Wertfunktion."""

    value: Callable[[MeterData], float | int | str | None]


SENSORS = (
    MeterSensorDescription(
        key="zaehlerstand",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value=lambda d: round(d.liters / 1000, 3),
    ),
    MeterSensorDescription(
        key="durchfluss",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        suggested_display_precision=1,
        value=lambda d: None if d.flow is None else round(d.flow, 1),
    ),
    MeterSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUSES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.status,
    ),
    MeterSensorDescription(
        key="gelesen",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.raw,
    ),
    MeterSensorDescription(
        key="erkennungsguete",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        # grob gerundet, damit die Datenbank nicht volllaeuft
        value=lambda d: None if d.confidence is None else round(d.confidence * 20) * 5,
    ),
    MeterSensorDescription(
        key="verworfen",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.rejected,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MeterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    async_add_entities(MeterSensor(entry.runtime_data, d) for d in SENSORS)
    entity_platform.async_get_current_platform().async_register_entity_service(
        "stand_setzen",
        {vol.Required("stand"): vol.All(vol.Coerce(float), vol.Range(min=0, max=99999.999))},
        "async_set_reading",
    )


class MeterSensor(MeterEntity, SensorEntity):
    """Ein Sensor."""

    entity_description: MeterSensorDescription

    def __init__(self, coordinator, description: MeterSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | str | None:
        return self.entity_description.value(self.coordinator.data)

    async def async_set_reading(self, stand: float) -> None:
        """Aktion: Zaehlerstand in m³ setzen."""
        if self.entity_description.key == "zaehlerstand":
            await self.coordinator.async_set_liters(round(stand * 1000))

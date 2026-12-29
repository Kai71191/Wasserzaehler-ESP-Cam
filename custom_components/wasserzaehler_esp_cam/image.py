"""Kontrollbild mit eingezeichneter Erkennung."""

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MeterConfigEntry
from .entity import MeterEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MeterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Bild anlegen."""
    async_add_entities([MeterImage(hass, entry.runtime_data)])


class MeterImage(MeterEntity, ImageEntity):
    """Letztes Foto mit den erkannten Segmenten."""

    _attr_content_type = "image/jpeg"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        MeterEntity.__init__(self, coordinator, "kontrollbild")
        ImageEntity.__init__(self, hass)

    @property
    def image_last_updated(self) -> datetime | None:
        return self.coordinator.photo_time

    async def async_image(self) -> bytes | None:
        return await self.coordinator.async_overlay()

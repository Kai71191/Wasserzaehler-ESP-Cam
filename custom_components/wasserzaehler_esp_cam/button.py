"""Tasten."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MeterConfigEntry
from .entity import MeterEntity

PARALLEL_UPDATES = 1
BUTTONS = {
    "jetzt_lesen": "async_refresh",
    "neu_ausrichten": "async_realign",
    "gelesenen_stand_uebernehmen": "async_accept_raw",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MeterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Tasten anlegen."""
    async_add_entities(MeterButton(entry.runtime_data, key) for key in BUTTONS)


class MeterButton(MeterEntity, ButtonEntity):
    """Eine Taste."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._method = BUTTONS[key]

    async def async_press(self) -> None:
        await getattr(self.coordinator, self._method)()

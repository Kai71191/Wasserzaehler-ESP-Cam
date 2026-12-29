"""Wasserzaehler per Kamera ablesen."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import MeterConfigEntry, MeterCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.IMAGE, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: MeterConfigEntry) -> bool:
    """Eintrag einrichten."""
    coordinator = MeterCoordinator(hass, entry)
    await coordinator.async_load()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # nicht auf die Kamera warten, sie ist nach einem Neustart oft noch nicht da
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), "wasserzaehler_esp_cam erstes Bild"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MeterConfigEntry) -> bool:
    """Eintrag entladen."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: MeterConfigEntry) -> None:
    """Gespeicherten Stand loeschen."""
    await MeterCoordinator(hass, entry).async_remove_store()

"""Einrichtung ueber die Oberflaeche."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector

from . import reader
from .const import (
    CONF_ALIGNMENT,
    CONF_CAMERA,
    CONF_CONFIRM_LITERS,
    CONF_FLOW_WINDOW,
    CONF_INTERVAL,
    CONF_MAX_FLOW,
    CONF_MIN_CONFIDENCE,
    CONF_READING,
    CONF_WARN_AFTER,
    DEFAULTS,
    DOMAIN,
)

MAX_DIFFERENCE = 100  # Liter zwischen Eingabe und Foto


def _number(low: float, high: float, unit: str | None = None, step: float = 1):
    config: dict[str, Any] = {
        "min": low, "max": high, "step": step, "mode": selector.NumberSelectorMode.BOX,
    }
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**config))


BASE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CAMERA): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="camera")
        ),
        vol.Required(CONF_READING): _number(0, 99999.999, "m³", 0.001),
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_INTERVAL): _number(5, 3600, "s"),
        vol.Required(CONF_MAX_FLOW): _number(1, 500, "l/min"),
        vol.Required(CONF_CONFIRM_LITERS): _number(0, 1000, "l"),
        vol.Required(CONF_MIN_CONFIDENCE): _number(15, 90, "%"),
        vol.Required(CONF_WARN_AFTER): _number(2, 1000),
        vol.Required(CONF_FLOW_WINDOW): _number(15, 900, "s"),
    }
)


class MeterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Zaehler einrichten."""

    VERSION = 1

    async def _probe(self, user: dict[str, Any]) -> tuple[dict | None, str | None]:
        """Foto holen und die Anzeige darin suchen."""
        entered = round(user[CONF_READING] * 1000)
        try:
            image = await async_get_image(self.hass, user[CONF_CAMERA], timeout=20)
        except (HomeAssistantError, TimeoutError):
            return None, "kamera_fehler"
        try:
            _, alignment = await self.hass.async_add_executor_job(
                reader.calibrate, image.content, entered
            )
            result = await self.hass.async_add_executor_job(
                reader.read, image.content, alignment, entered
            )
        except reader.ReadError:
            return None, "anzeige_nicht_gefunden"
        if abs(result.liters - entered) > MAX_DIFFERENCE:
            return None, "stand_passt_nicht"
        return {
            CONF_CAMERA: user[CONF_CAMERA],
            CONF_READING: result.liters,
            CONF_ALIGNMENT: alignment.as_dict(),
        }, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Kamera waehlen und aktuellen Stand eingeben."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(
                user_input[CONF_CAMERA], raise_on_progress=False
            )
            self._abort_if_unique_id_configured()
            data, error = await self._probe(user_input)
            if data:
                return self.async_create_entry(
                    title="Wasserzähler", data=data, options=dict(DEFAULTS)
                )
            errors["base"] = error or "anzeige_nicht_gefunden"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(BASE_SCHEMA, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MeterOptionsFlow:
        """Einstellungen."""
        return MeterOptionsFlow()


class MeterOptionsFlow(OptionsFlowWithReload):
    """Absicherungen einstellen."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Formular."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, {**DEFAULTS, **self.config_entry.options}
            ),
        )

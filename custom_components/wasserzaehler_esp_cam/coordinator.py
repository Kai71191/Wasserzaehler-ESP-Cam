"""Holt Fotos, liest sie aus und prueft den Stand."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging

from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import reader
from .const import (
    CAMERA_ERROR,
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
    IMAGE_ERROR,
    OK,
    STARTING,
    WAITING,
)
from .guard import FlowMeter, Guard

_LOGGER = logging.getLogger(__name__)
CAMERA_TIMEOUT = 20
type MeterConfigEntry = ConfigEntry[MeterCoordinator]


@dataclass
class MeterData:
    """Aktueller Zustand."""

    liters: int
    flow: float | None = None
    status: str = STARTING
    raw: str | None = None
    raw_liters: int | None = None
    confidence: float | None = None
    rejected: int = 0
    problem: bool = False


class MeterCoordinator(DataUpdateCoordinator[MeterData]):
    """Koordinator fuer einen Zaehler."""

    config_entry: MeterConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MeterConfigEntry) -> None:
        self.options = {**DEFAULTS, **entry.options}
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(seconds=self.options[CONF_INTERVAL]),
        )
        self.camera: str = entry.data[CONF_CAMERA]
        self.alignment = reader.Alignment(**entry.data[CONF_ALIGNMENT])
        # Ausrichtungen aus Versionen vor 0.3 kennen den schraegen Blick noch nicht
        self._outdated = "tilt_x" not in entry.data[CONF_ALIGNMENT]
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.guard: Guard
        self.flow = FlowMeter(self.options[CONF_FLOW_WINDOW])
        self.photo: bytes | None = None
        self.photo_time: datetime | None = None
        self._reading: reader.Reading | None = None
        self._photo_key: tuple | None = None

    async def async_load(self) -> None:
        """Letzten Stand laden."""
        saved = await self._store.async_load() or {}
        self.guard = Guard(
            max_flow=self.options[CONF_MAX_FLOW],
            confirm_liters=int(self.options[CONF_CONFIRM_LITERS]),
            min_confidence=self.options[CONF_MIN_CONFIDENCE] / 100,
            last_liters=saved.get("liters", self.config_entry.data[CONF_READING]),
            last_time=saved.get("time", self.config_entry.created_at.timestamp()),
        )
        self.data = MeterData(liters=self.guard.last_liters)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"liters": self.guard.last_liters, "time": self.guard.last_time}, 30
        )

    async def async_flush(self) -> None:
        """Stand sofort sichern (beim Entladen)."""
        await self._store.async_save(
            {"liters": self.guard.last_liters, "time": self.guard.last_time}
        )

    async def async_remove_store(self) -> None:
        await self._store.async_remove()

    async def _photo(self) -> bytes:
        image = await async_get_image(self.hass, self.camera, timeout=CAMERA_TIMEOUT)
        return image.content

    async def _async_update_data(self) -> MeterData:
        old = self.data
        reading: reader.Reading | None = None
        try:
            photo = await self._photo()
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.debug("Kein Foto von %s: %s", self.camera, err)
            return self._result(old, CAMERA_ERROR, None)
        if self._outdated:
            self._outdated = False
            try:
                await self._align(photo)
            except HomeAssistantError as err:
                _LOGGER.warning("%s: %s. Bitte „Neu ausrichten“ drücken", self.name, err)
        now = dt_util.utcnow().timestamp()
        try:
            reading = await self.hass.async_add_executor_job(
                reader.read, photo, self.alignment, self.guard.last_liters
            )
        except reader.ReadError as err:
            _LOGGER.debug("Foto nicht lesbar: %s", err)
            status = IMAGE_ERROR
        else:
            status = self.guard.check(reading.liters, reading.confidence, now)
        if status == OK:
            if self.guard.last_liters != old.liters:
                self._save()
            self.flow.add(now, self.guard.last_liters)
        self._keep_photo(photo, reading, status)
        return self._result(old, status, reading)

    def _result(
        self, old: MeterData, status: str, reading: reader.Reading | None
    ) -> MeterData:
        rejected = old.rejected
        if status == OK:
            rejected = 0
        elif status != WAITING:
            rejected += 1
        problem = rejected >= self.options[CONF_WARN_AFTER]
        if problem and not old.problem:
            _LOGGER.warning(
                "%s: %s Bilder in Folge verworfen, letzter Grund: %s",
                self.name, rejected, status,
            )
        # ohne gueltige Bilder ist der Durchfluss nach dem Zeitfenster unbekannt
        age = dt_util.utcnow().timestamp() - self.guard.last_time
        stale = status != OK and age > self.options[CONF_FLOW_WINDOW]
        return MeterData(
            liters=self.guard.last_liters,
            flow=None if stale else self.flow.rate(),
            status=status,
            raw=reading.text if reading else None,
            raw_liters=reading.liters if reading else None,
            confidence=reading.confidence if reading else None,
            rejected=rejected,
            problem=problem,
        )

    @callback
    def _keep_photo(self, photo: bytes, reading, status: str) -> None:
        """Foto fuers Kontrollbild merken, aber nicht bei jedem Foto neu melden."""
        now = dt_util.utcnow()
        key = (status, reading.liters if reading else None)
        self.photo, self._reading = photo, reading
        if (
            key != self._photo_key
            or self.photo_time is None
            or now - self.photo_time > timedelta(minutes=5)
        ):
            self._photo_key, self.photo_time = key, now

    async def async_overlay(self) -> bytes | None:
        """Kontrollbild zeichnen."""
        if self.photo is None:
            return None
        reading = self._reading
        note = f"Status: {self.data.status}"
        if reading:
            note = f"{reading.text} m3   Guete {reading.confidence:.0%}   {note}"
        try:
            return await self.hass.async_add_executor_job(
                reader.draw_overlay, self.photo, self.alignment, reading, note
            )
        except reader.ReadError:
            return None

    async def async_set_liters(self, liters: int) -> None:
        """Stand von Hand setzen."""
        reader.split_digits(liters)
        self.guard.set(liters, dt_util.utcnow().timestamp())
        self.flow.reset()
        await self.async_flush()
        self.async_set_updated_data(MeterData(liters=liters, status=OK))

    async def async_accept_raw(self) -> None:
        """Den zuletzt gelesenen Stand uebernehmen, auch wenn er verworfen wurde."""
        if self.data.raw_liters is None:
            raise HomeAssistantError("Auf dem letzten Bild wurde kein Stand erkannt")
        if (self.data.confidence or 0) < self.guard.min_confidence:
            raise HomeAssistantError(
                "Das letzte Bild ist zu unsicher. Bitte erst neu ausrichten oder den "
                "Stand mit der Aktion „Zählerstand setzen“ eintragen."
            )
        await self.async_set_liters(self.data.raw_liters)

    async def _align(self, photo: bytes) -> None:
        """Anzeige suchen; bekannt ist der letzte oder der zuletzt gelesene Stand."""
        known = [self.guard.last_liters]
        raw = self.data.raw_liters
        if raw is not None and 0 < raw - self.guard.last_liters < 10_000:
            known.append(raw)
        error: reader.ReadError | None = None
        for liters in known:
            try:
                _, alignment = await self.hass.async_add_executor_job(
                    reader.calibrate, photo, liters
                )
                break
            except reader.ReadError as err:
                error = err
        else:
            raise HomeAssistantError(f"Ausrichten fehlgeschlagen: {error}") from error
        self.alignment = alignment
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, CONF_ALIGNMENT: alignment.as_dict()},
        )

    async def async_realign(self) -> None:
        """Anzeige im Bild neu suchen, z. B. nachdem die Kamera verrutscht ist."""
        await self._align(await self._photo())
        await self.async_request_refresh()

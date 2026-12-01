"""Poll configured probes together while isolating individual failures."""

import asyncio
from collections.abc import Mapping
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import VprobeAuthError, VprobeClient, VprobeError
from .const import CONF_POLL_INTERVAL, CONF_SERIAL_NUMBER, DOMAIN, SUBENTRY_PROBE

_LOGGER = logging.getLogger(__name__)

type Readings = Mapping[str, Any]
type ProbeResult = Readings | VprobeError
type VprobeConfigEntry = ConfigEntry[VprobeCoordinator]


class VprobeCoordinator(DataUpdateCoordinator[dict[str, Readings]]):
    """Fetch one live-data response per registered probe per cycle."""

    def __init__(self, hass: HomeAssistant, entry: VprobeConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=entry.data[CONF_POLL_INTERVAL]),
            always_update=False,
        )
        self._client = VprobeClient(async_get_clientsession(hass), entry.data[CONF_API_KEY])
        self._serials = tuple(
            probe.data[CONF_SERIAL_NUMBER]
            for probe in entry.get_subentries_of_type(SUBENTRY_PROBE)
        )
        self._request_slots = asyncio.Semaphore(4)

    async def _async_read_probe(self, serial: str) -> ProbeResult:
        async with self._request_slots:
            try:
                return await self._client.async_get_live_data(serial)
            except VprobeError as error:
                return error

    async def _async_update_data(self) -> dict[str, Readings]:
        if not self._serials:
            return {}

        results = await asyncio.gather(
            *(self._async_read_probe(serial) for serial in self._serials)
        )
        readings = {
            serial: result
            for serial, result in zip(self._serials, results, strict=True)
            if not isinstance(result, VprobeError)
        }
        if readings:
            return readings
        if all(isinstance(result, VprobeAuthError) for result in results):
            raise ConfigEntryAuthFailed("The Vprobe cloud rejected all requests")
        raise UpdateFailed("The Vprobe cloud returned no readings for any configured probe")

"""Read the latest sample from the documented Vprobe cloud API."""

from collections.abc import Mapping
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import LIVE_DATA_URL


class VprobeError(Exception):
    """The Vprobe service did not provide a usable response."""


class VprobeAuthError(VprobeError):
    """The service rejected the credential."""


class VprobeProbeError(VprobeError):
    """The service did not return readings for the requested serial."""


class VprobeClient:
    """Share Home Assistant's HTTP session and keep the API key out of errors."""

    def __init__(self, session: ClientSession, api_key: str) -> None:
        self._session = session
        self._api_key = api_key

    async def async_get_live_data(self, serial: str) -> Mapping[str, Any]:
        """Fetch one probe's latest cloud sample."""
        try:
            async with self._session.get(
                LIVE_DATA_URL,
                params={"api-key": self._api_key, "vprobe-sn": serial},
                timeout=ClientTimeout(total=10),
                allow_redirects=False,
                raise_for_status=False,
            ) as response:
                if response.status in (401, 403):
                    raise VprobeAuthError("The cloud rejected the request")
                if response.status in (400, 404):
                    raise VprobeProbeError("No readings returned for this probe")
                if response.status != 200:
                    raise VprobeError(f"The cloud returned HTTP {response.status}")
                payload = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError):
            raise VprobeError("The cloud did not return a valid response") from None

        if not isinstance(payload, dict) or str(payload.get("sn")) != serial:
            raise VprobeProbeError("No readings returned for this probe")
        return payload

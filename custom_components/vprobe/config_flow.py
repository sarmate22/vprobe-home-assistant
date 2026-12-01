"""Set up a Vplants account and manage each of its probes from the UI."""

from collections.abc import Iterable, Mapping
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import VprobeAuthError, VprobeClient, VprobeError, VprobeProbeError
from .const import (
    CONF_POLL_INTERVAL,
    CONF_SERIAL_NUMBER,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    MAX_POLL_INTERVAL,
    MIN_POLL_INTERVAL,
    SUBENTRY_PROBE,
)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_INTERVAL = NumberSelector(
    NumberSelectorConfig(
        min=MIN_POLL_INTERVAL,
        max=MAX_POLL_INTERVAL,
        step=1,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="min",
    )
)
_PROBE_FIELDS = {
    vol.Required(CONF_NAME): TextSelector(),
    vol.Required(CONF_SERIAL_NUMBER): TextSelector(),
}
_PROBE_SCHEMA = vol.Schema(_PROBE_FIELDS)
_RENAME_SCHEMA = vol.Schema({vol.Required(CONF_NAME): TextSelector()})


def _probe_details(
    user_input: Mapping[str, Any], errors: dict[str, str]
) -> dict[str, str]:
    name = user_input[CONF_NAME].strip()
    if not name:
        errors[CONF_NAME] = "empty_name"
    entered_serial = user_input[CONF_SERIAL_NUMBER].strip()
    serial = entered_serial.lstrip("0")
    if not serial or not re.fullmatch(r"[0-9]+", entered_serial):
        errors[CONF_SERIAL_NUMBER] = "invalid_serial"
    return {CONF_NAME: name, CONF_SERIAL_NUMBER: serial}


def _poll_interval(value: float, errors: dict[str, str]) -> int:
    if not float(value).is_integer() or not (
        MIN_POLL_INTERVAL <= value <= MAX_POLL_INTERVAL
    ):
        errors[CONF_POLL_INTERVAL] = "invalid_interval"
        return DEFAULT_POLL_INTERVAL
    return int(value)


async def _async_validate_key(
    hass: HomeAssistant, api_key: str, serials: Iterable[str]
) -> str | None:
    """Accept the credential as soon as it works for a configured probe."""
    client = VprobeClient(async_get_clientsession(hass), api_key)
    final_error = None
    for serial in serials:
        try:
            await client.async_get_live_data(serial)
        except VprobeAuthError:
            return "invalid_auth"
        except VprobeProbeError:
            final_error = "probe_not_found"
        except VprobeError:
            final_error = "cannot_connect"
        else:
            return None
    return final_error


class VprobeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create an account with its first probe and edit account settings."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_PROBE: VprobeSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            if not key:
                errors[CONF_API_KEY] = "invalid_auth"
            interval = _poll_interval(user_input[CONF_POLL_INTERVAL], errors)
            probe = _probe_details(user_input, errors)
            serial = probe[CONF_SERIAL_NUMBER]
            if not errors and (
                issue := await _async_validate_key(self.hass, key, [serial])
            ):
                errors["base"] = issue
            if not errors:
                return self.async_create_entry(
                    title="Vprobe",
                    data={CONF_API_KEY: key, CONF_POLL_INTERVAL: interval},
                    subentries=[
                        {
                            "subentry_type": SUBENTRY_PROBE,
                            "title": probe[CONF_NAME],
                            "unique_id": serial,
                            "data": probe,
                        }
                    ],
                )

        fields = {
            vol.Required(CONF_API_KEY): _PASSWORD,
            vol.Required(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): _INTERVAL,
            **_PROBE_FIELDS,
        }
        suggested = dict(user_input or {})
        suggested.pop(CONF_API_KEY, None)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), suggested),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_account_form(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_account_form(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def _async_account_form(
        self,
        step_id: str,
        entry: ConfigEntry,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        reauthenticating = step_id == "reauth_confirm"
        key_field = vol.Required if reauthenticating else vol.Optional
        fields = {key_field(CONF_API_KEY): _PASSWORD}
        if not reauthenticating:
            interval_field = vol.Required(
                CONF_POLL_INTERVAL, default=entry.data[CONF_POLL_INTERVAL]
            )
            fields[interval_field] = _INTERVAL
        errors: dict[str, str] = {}
        if user_input is not None:
            new_key = user_input.get(CONF_API_KEY, "").strip()
            updates: dict[str, str | int] = {}
            if reauthenticating and not new_key:
                errors[CONF_API_KEY] = "invalid_auth"
            if not reauthenticating:
                updates[CONF_POLL_INTERVAL] = _poll_interval(
                    user_input[CONF_POLL_INTERVAL], errors
                )
            if new_key and not errors:
                serials = (
                    probe.data[CONF_SERIAL_NUMBER]
                    for probe in entry.get_subentries_of_type(SUBENTRY_PROBE)
                )
                if issue := await _async_validate_key(self.hass, new_key, serials):
                    errors["base"] = issue
                else:
                    updates[CONF_API_KEY] = new_key
            if not errors:
                if entry.update_listeners:
                    return self.async_update_and_abort(entry, data_updates=updates)
                return self.async_update_reload_and_abort(entry, data_updates=updates)

        suggested = dict(user_input or {})
        suggested.pop(CONF_API_KEY, None)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), suggested),
            errors=errors,
        )


class VprobeSubentryFlow(ConfigSubentryFlow):
    """Add a linked serial or rename a configured probe."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            probe = _probe_details(user_input, errors)
            serial = probe[CONF_SERIAL_NUMBER]
            entry = self._get_entry()
            if any(
                subentry.unique_id == serial
                for subentry in entry.get_subentries_of_type(SUBENTRY_PROBE)
            ):
                errors[CONF_SERIAL_NUMBER] = "duplicate_probe"
            if not errors and (
                issue := await _async_validate_key(self.hass, entry.data[CONF_API_KEY], [serial])
            ):
                errors["base"] = issue
            if not errors:
                return self.async_create_entry(
                    title=probe[CONF_NAME], data=probe, unique_id=serial
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_PROBE_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        probe = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if name:
                return self.async_update_and_abort(
                    entry, probe, title=name, data_updates={CONF_NAME: name}
                )
            errors[CONF_NAME] = "empty_name"
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(_RENAME_SCHEMA, probe.data),
            errors=errors,
        )

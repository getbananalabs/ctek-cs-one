"""Config flow for the CTEK CS ONE integration."""

from collections.abc import Mapping
import logging
from typing import Any

import probatio as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    Credentials,
    CtekAuthError,
    CtekClientKeyError,
    CtekConnectionError,
    CtekError,
    hash_password,
)
from .client import create_client
from .const import CONF_PASSWORD_HASH, DOMAIN, SUBENTRY_VEHICLE, VEHICLE_NAME_MAX

_LOGGER = logging.getLogger(__name__)

_EMAIL = TextSelector(
    TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
)
_PASSWORD = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)
_SECRET = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): _EMAIL,
        vol.Required(CONF_PASSWORD): _PASSWORD,
        vol.Required(CONF_CLIENT_ID): str,
        vol.Required(CONF_CLIENT_SECRET): _SECRET,
    }
)
# The application key stays as it is unless a new one is entered.
CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): _PASSWORD,
        vol.Optional(CONF_CLIENT_ID): str,
        vol.Optional(CONF_CLIENT_SECRET): _SECRET,
    }
)
VEHICLE_SCHEMA = vol.Schema({vol.Required(CONF_NAME): TextSelector()})


class CtekConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry[Any]
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the kinds of subentries: the vehicles of the account."""
        return {SUBENTRY_VEHICLE: VehicleSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up an account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            data = {
                CONF_USERNAME: username,
                CONF_PASSWORD_HASH: hash_password(user_input[CONF_PASSWORD]),
                CONF_CLIENT_ID: user_input[CONF_CLIENT_ID].strip(),
                CONF_CLIENT_SECRET: user_input[CONF_CLIENT_SECRET].strip(),
            }
            if not (errors := await self._async_check(data, need_charger=True)):
                # The title gets into logs, so it does not contain the email address.
                return self.async_create_entry(title="CTEK CS ONE", data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, _without_secrets(user_input)
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle rejected credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials."""
        return await self._async_step_credentials("reauth_confirm", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the credentials."""
        return await self._async_step_credentials("reconfigure", user_input)

    async def _async_step_credentials(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        entry: ConfigEntry[Any] = (
            self._get_reauth_entry()
            if self.source == SOURCE_REAUTH
            else self._get_reconfigure_entry()
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            updates = {
                CONF_PASSWORD_HASH: hash_password(user_input[CONF_PASSWORD]),
                **{
                    key: value
                    for key in (CONF_CLIENT_ID, CONF_CLIENT_SECRET)
                    if (value := user_input.get(key, "").strip())
                },
            }
            if not (errors := await self._async_check({**entry.data, **updates})):
                # A loaded account reloads itself when it changes. Credentials that
                # work again also need a reload when nothing has changed.
                loaded = entry.state is ConfigEntryState.LOADED
                changed = self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, **updates}
                )
                if not (loaded and changed):
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(
                    reason="reauth_successful"
                    if self.source == SOURCE_REAUTH
                    else "reconfigure_successful"
                )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, _without_secrets(user_input)
            ),
            errors=errors,
            description_placeholders={"username": entry.data[CONF_USERNAME]},
        )

    async def _async_check(
        self, data: Mapping[str, Any], *, need_charger: bool = False
    ) -> dict[str, str]:
        """Sign in and, for a new account, look for a supported charger."""
        client = create_client(
            self.hass,
            Credentials(
                username=data[CONF_USERNAME],
                password_hash=data[CONF_PASSWORD_HASH],
                client_id=data[CONF_CLIENT_ID],
                client_secret=data[CONF_CLIENT_SECRET],
            ),
        )
        try:
            devices = await client.async_get_devices()
        except CtekClientKeyError:
            return {CONF_CLIENT_ID: "invalid_client_key"}
        except CtekAuthError:
            return {CONF_PASSWORD: "invalid_auth"}
        except CtekConnectionError:
            return {"base": "cannot_connect"}
        except CtekError as err:
            _LOGGER.warning("The CTEK cloud answered unexpectedly: %s", err)
            return {"base": "unexpected_response"}
        except Exception:
            _LOGGER.exception("Unexpected error")
            return {"base": "unknown"}
        return {"base": "no_chargers"} if need_charger and not devices else {}


class VehicleSubentryFlow(ConfigSubentryFlow):
    """Add or rename a vehicle. Removing one is built into Home Assistant."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a vehicle."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = _clean(user_input[CONF_NAME])
            if not (errors := self._check(name)):
                return self.async_create_entry(title=name, data={})
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(VEHICLE_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Rename a vehicle. Its ID and with it the history stay."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name = _clean(user_input[CONF_NAME])
            if not (errors := self._check(name, subentry.subentry_id)):
                # With an explicit reason, the message comes from this integration.
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=name,
                    reason="reconfigure_successful",
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                VEHICLE_SCHEMA, user_input or {CONF_NAME: subentry.title}
            ),
            errors=errors,
            description_placeholders={"name": subentry.title},
        )

    def _check(self, name: str, subentry_id: str | None = None) -> dict[str, str]:
        """Return the errors of a name. The name identifies the vehicle in actions."""
        if not name:
            return {CONF_NAME: "name_empty"}
        if len(name) > VEHICLE_NAME_MAX:
            return {CONF_NAME: "name_too_long"}
        if any(
            vehicle.subentry_id != subentry_id
            and vehicle.title.casefold() == name.casefold()
            for vehicle in self._get_entry().get_subentries_of_type(SUBENTRY_VEHICLE)
        ):
            return {CONF_NAME: "name_exists"}
        return {}


def _clean(name: str) -> str:
    """Return a name without repeated or surrounding spaces."""
    return " ".join(name.split())


def _without_secrets(user_input: dict[str, Any] | None) -> dict[str, Any]:
    """Return the values that may be sent back to the form."""
    return {
        key: value
        for key, value in (user_input or {}).items()
        if key in (CONF_USERNAME, CONF_CLIENT_ID)
    }

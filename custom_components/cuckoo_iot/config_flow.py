"""Sign in and renew expired sessions through the Home Assistant UI."""

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_PASSWORD, CONF_USERNAME

from . import make_client
from .api import AuthError, CloudError
from .const import DOMAIN, EXPIRES_AT, REFRESH_TOKEN

SCHEMA = vol.Schema(
    {vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): str}
)


class CuckooFlow(ConfigFlow, domain=DOMAIN):
    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        return await self._sign_in("user", user_input)

    async def async_step_reauth(self, entry_data) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None) -> ConfigFlowResult:
        return await self._sign_in("reauth_confirm", user_input)

    async def _sign_in(self, step, user_input):
        errors = {}
        if user_input is not None:
            client = make_client(self.hass)
            try:
                session = await client.login(
                    user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
                account = await client.account()
            except AuthError:
                errors["base"] = "invalid_auth"
            except CloudError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(account)
                data = {
                    CONF_ACCESS_TOKEN: session.token,
                    EXPIRES_AT: session.expires_at,
                    REFRESH_TOKEN: client.refresh_token,
                }
                if step == "reauth_confirm":
                    self._abort_if_unique_id_mismatch(reason="wrong_account")
                    return self.async_update_reload_and_abort(
                        self._get_reauth_entry(), data=data
                    )
                self._abort_if_unique_id_configured(updates=data)
                return self.async_create_entry(title="Cuckoo IoT", data=data)
        return self.async_show_form(step_id=step, data_schema=SCHEMA, errors=errors)

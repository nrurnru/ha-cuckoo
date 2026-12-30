"""Cuckoo IoT integration."""

import ssl

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AuthError, Client, CloudError, Cooldown, Session
from .const import DOMAIN, EXPIRES_AT, REFRESH_TOKEN
from .coordinator import Coordinator
from .push import Push

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
type CuckooEntry = ConfigEntry[list[Coordinator]]


def make_client(hass: HomeAssistant, session: Session | None = None) -> Client:
    return Client(
        async_get_clientsession(hass), hass.data.setdefault(DOMAIN, Cooldown()), session
    )


async def async_setup_entry(hass: HomeAssistant, entry: CuckooEntry) -> bool:
    def save(session: Session) -> None:
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_ACCESS_TOKEN: session.token,
                EXPIRES_AT: session.expires_at,
            },
        )

    client = make_client(
        hass, Session(entry.data[CONF_ACCESS_TOKEN], entry.data[EXPIRES_AT])
    )
    client.refresh_token = entry.data.get(REFRESH_TOKEN)
    client.on_refresh = save
    try:
        cookers = await client.discover()
    except AuthError:
        raise ConfigEntryAuthFailed from None
    except CloudError:
        raise ConfigEntryNotReady("Cannot discover cookers") from None
    entry.runtime_data = [
        Coordinator(hass, entry, client, cooker) for cooker in cookers
    ]
    for coordinator in entry.runtime_data:
        await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Building the SSL context reads the CA store, so keep it off the event loop.
    ssl_context = await hass.async_add_executor_job(ssl.create_default_context)
    push = Push(hass, entry.runtime_data, ssl_context)
    entry.async_on_unload(push.stop)
    push.start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CuckooEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

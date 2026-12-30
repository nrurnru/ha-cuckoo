"""One status request per cooker per polling interval."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import AuthError, Client, CloudError, Cooker
from .const import INTERVAL, PUSH_INTERVAL

MODES = {"none": "none", "keepingWarm": "keeping_warm", "cooking": "cooking"}
# Menu codes observed for CRP-NHTRNL0610TFGW.
MENUS = (
    "none",
    "rice_00001",
    "rice_00002",
    "rice_00003",
    "rice_00004",
    "rice_00005",
    "rice_00006",
    "rice_00007",
    "rice_00008",
    "rice_00009",
    "rice_00010",
    "rice_00011",
    "rice_00012",
    "rice_00013",
    "rice_00014",
    "rice_00015",
    "cook_00001",
)


def mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def minutes(value) -> int | None:
    data = mapping(value)
    parts = [data.get("hour"), data.get("minute")]
    if not all(isinstance(v, str) and v.isdecimal() and len(v) <= 4 for v in parts):
        return None
    hours, minute = map(int, parts)
    return hours * 60 + minute if minute < 60 else None


def parse_status(raw: dict) -> dict:
    op = mapping(raw.get("operation"))
    mode = op.get("mode")
    menu = op.get("riceMenu")
    lid = mapping(raw.get("sensorValue")).get("sensorLid")
    status = mapping(raw.get("deviceControl")).get("deviceStatus")
    return {
        "mode": MODES.get(mode) if isinstance(mode, str) else None,
        "menu": menu if menu in MENUS else None,
        # The cooker keeps the previous remaining time briefly after cooking ends.
        "remaining_time": 0
        if mode in ("keepingWarm", "none")
        else minutes(op.get("menuRemainingTime")),
        "keep_warm_time": minutes(op.get("keepWarmPassTime")),
        "lid": lid == "open" if lid in ("open", "close") else None,
        "online": status == "online" if status in ("online", "offline") else None,
    }


class Coordinator(DataUpdateCoordinator[dict]):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: Client, cooker: Cooker
    ):
        super().__init__(
            hass,
            logging.getLogger(__name__),
            name=f"Cuckoo IoT {cooker.name}",
            config_entry=entry,
            update_interval=INTERVAL,
            always_update=False,
        )
        self.client = client
        self.cooker = cooker

    @callback
    def handle_push(self, raw: dict) -> None:
        """Apply a status message received over MQTT."""
        self.async_set_updated_data(parse_status(raw))

    @callback
    def set_push_connected(self, connected: bool) -> None:
        """Slow polling while push is live; poll now to fill any gap."""
        self.update_interval = PUSH_INTERVAL if connected else INTERVAL
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> dict:
        try:
            return parse_status(await self.client.status(self.cooker.id))
        except AuthError:
            raise ConfigEntryAuthFailed from None
        except CloudError:
            raise UpdateFailed(
                "Cannot fetch cooker status", retry_after=self.client.cooldown.remaining
            ) from None

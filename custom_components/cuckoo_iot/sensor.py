"""Cooker operation and duration sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime

from .coordinator import MENUS, MODES
from .entity import CookerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        CookerSensor(c, key)
        for c in entry.runtime_data
        for key in ("mode", "menu", "remaining_time", "keep_warm_time")
    )


class CookerSensor(CookerEntity, SensorEntity):
    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        if key.endswith("_time"):
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        else:
            self._attr_device_class = SensorDeviceClass.ENUM

    @property
    def options(self):
        if self.key == "mode":
            return list(MODES.values())
        if self.key == "menu":
            return list(MENUS)
        return None

    @property
    def native_value(self):
        return self.coordinator.data[self.key]

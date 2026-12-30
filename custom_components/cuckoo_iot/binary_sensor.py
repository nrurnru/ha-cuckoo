"""Lid and connectivity sensors."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .entity import CookerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        CookerBinarySensor(c, key)
        for c in entry.runtime_data
        for key in ("lid", "online")
    )


class CookerBinarySensor(CookerEntity, BinarySensorEntity):
    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_device_class = (
            BinarySensorDeviceClass.OPENING
            if key == "lid"
            else BinarySensorDeviceClass.CONNECTIVITY
        )

    @property
    def is_on(self):
        return self.coordinator.data[self.key]

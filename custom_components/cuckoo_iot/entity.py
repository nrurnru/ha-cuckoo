"""Shared device identity and availability."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Coordinator


class CookerEntity(CoordinatorEntity[Coordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: Coordinator, key: str):
        super().__init__(coordinator)
        cooker = coordinator.cooker
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{cooker.id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cooker.id)},
            manufacturer="Cuckoo",
            model=cooker.model,
            name=cooker.name,
        )

    @property
    def available(self) -> bool:
        return super().available and (
            self.key == "online" or self.coordinator.data["online"] is not False
        )

"""Macless Haystack Companion sensors."""
import logging
from datetime import datetime

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_UPDATE

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up FindMy BLE sensors."""
    devices = hass.data[DOMAIN]["devices"]
    entities = []
    for name in devices:
        entities.append(FindMyRSSISensor(hass, name))
        entities.append(FindMyLastSeenSensor(hass, name))
    async_add_entities(entities)


class FindMyRSSISensor(SensorEntity):
    """RSSI sensor for a FindMy device."""

    def __init__(self, hass: HomeAssistant, device_name: str) -> None:
        self._hass = hass
        self._device_name = device_name
        self._attr_name = f"FindMy {device_name} RSSI"
        self._attr_unique_id = f"findmy_{device_name.lower()}_rssi"
        self._attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
        self._attr_icon = "mdi:bluetooth-audio"

    @property
    def native_value(self):
        return self._hass.data[DOMAIN]["devices"][self._device_name]["rssi"]

    @property
    def extra_state_attributes(self):
        dev = self._hass.data[DOMAIN]["devices"][self._device_name]
        attrs = {}
        if dev["mac"]:
            attrs["mac_address"] = dev["mac"]
        return attrs

    async def async_added_to_hass(self) -> None:
        @callback
        def _update(_):
            self.async_write_ha_state()
        self.async_on_remove(
            async_dispatcher_connect(self._hass, SIGNAL_UPDATE.format(self._device_name), _update)
        )


class FindMyLastSeenSensor(SensorEntity):
    """Last seen sensor for a FindMy device."""

    def __init__(self, hass: HomeAssistant, device_name: str) -> None:
        self._hass = hass
        self._device_name = device_name
        self._attr_name = f"FindMy {device_name} Last Seen"
        self._attr_unique_id = f"findmy_{device_name.lower()}_last_seen"
        self._attr_device_class = "timestamp"
        self._attr_icon = "mdi:clock-outline"

    @property
    def native_value(self) -> datetime | None:
        return self._hass.data[DOMAIN]["devices"][self._device_name]["last_seen"]

    async def async_added_to_hass(self) -> None:
        @callback
        def _update(_):
            self.async_write_ha_state()
        self.async_on_remove(
            async_dispatcher_connect(self._hass, SIGNAL_UPDATE.format(self._device_name), _update)
        )

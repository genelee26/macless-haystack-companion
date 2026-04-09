"""Macless Haystack Companion binary sensors."""
import logging

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from datetime import timedelta

from .const import DOMAIN, SIGNAL_UPDATE

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up FindMy BLE binary sensors."""
    devices = hass.data[DOMAIN]["devices"]
    entities = []
    for name in devices:
        entities.append(FindMyPresenceSensor(hass, name))
    async_add_entities(entities)


class FindMyPresenceSensor(BinarySensorEntity):
    """Presence binary sensor for a FindMy device."""

    def __init__(self, hass: HomeAssistant, device_name: str) -> None:
        self._hass = hass
        self._device_name = device_name
        self._attr_name = f"FindMy {device_name} Home"
        self._attr_unique_id = f"findmy_{device_name.lower()}_home"
        self._attr_device_class = BinarySensorDeviceClass.PRESENCE
        self._attr_icon = "mdi:map-marker-radius"

    @property
    def is_on(self) -> bool:
        dev = self._hass.data[DOMAIN]["devices"][self._device_name]
        last_seen = dev["last_seen"]
        if last_seen is None:
            return False
        age = (dt_util.utcnow() - last_seen).total_seconds()
        return age < dev["timeout"]

    async def async_added_to_hass(self) -> None:
        @callback
        def _update(_):
            self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(self._hass, SIGNAL_UPDATE.format(self._device_name), _update)
        )
        # Periodically check timeout to turn off
        self.async_on_remove(
            async_track_time_interval(self._hass, _update, timedelta(seconds=60))
        )

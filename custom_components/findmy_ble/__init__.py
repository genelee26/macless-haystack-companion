"""Macless Haystack Companion - identify FindMy beacons via BLE advertisements."""
import logging
import traceback
import voluptuous as vol
from datetime import timedelta

from homeassistant.components.bluetooth import (
    async_register_callback,
    async_last_service_info,
    BluetoothScanningMode,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import discovery
from homeassistant.helpers.event import async_track_time_interval
import homeassistant.helpers.config_validation as cv
from homeassistant.util import dt as dt_util
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN, APPLE_MFG_ID, FINDMY_TYPE, DEFAULT_TIMEOUT, SIGNAL_UPDATE

_LOGGER = logging.getLogger(__name__)

DEVICE_SCHEMA = vol.Schema({
    vol.Required("name"): cv.string,
    vol.Required("keyfile"): cv.string,
    vol.Optional("timeout", default=DEFAULT_TIMEOUT): cv.positive_int,
})

CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required("devices"): vol.All(cv.ensure_list, [DEVICE_SCHEMA]),
    })
}, extra=vol.ALLOW_EXTRA)


def _load_key_fragments(keyfile_path: str) -> list[bytes]:
    with open(keyfile_path, "rb") as f:
        data = f.read()
    num_keys = data[0]
    return [bytes(data[1 + i * 28 + 6 : 1 + (i + 1) * 28]) for i in range(num_keys)]


def _get_home_coords(hass):
    home_state = hass.states.get("zone.home")
    if not home_state:
        return None, None
    return home_state.attributes.get("latitude"), home_state.attributes.get("longitude")


def _apply_home_to_coordinator(coord, imei, home_lat, home_lon, dev):
    d = coord.data[imei]
    d["thislat"] = home_lat
    d["thislon"] = home_lon
    d["accuracy"] = 10
    d["source_type"] = "bluetooth_le"
    if "attrs" not in d:
        d["attrs"] = {}
    d["attrs"]["ble_source"] = "findmy_ble"
    d["attrs"]["ble_rssi"] = dev["rssi"]


def _is_device_home(dev):
    if dev["last_seen"] is None:
        return False
    return (dt_util.utcnow() - dev["last_seen"]).total_seconds() <= dev["timeout"]


def _sync_to_cloud_gps(hass, devices, registered_listeners):
    """Sync all home devices to cloud_gps coordinators and register listeners."""
    cloud_gps_data = hass.data.get("cloud_gps")
    if not cloud_gps_data:
        return
    home_lat, home_lon = _get_home_coords(hass)
    if home_lat is None:
        return

    for eid, edata in cloud_gps_data.items():
        if not isinstance(edata, dict):
            continue
        coord = edata.get("coordinator")
        if not coord or not coord.data:
            continue
        for imei in list(coord.data.keys()):
            dev_name_match = None
            for dev_name in devices:
                if dev_name.upper() == imei.upper():
                    dev_name_match = dev_name
                    break
            if dev_name_match is None:
                continue

            dev = devices[dev_name_match]

            listener_key = f"{eid}_{imei}"
            if listener_key not in registered_listeners:
                def _make_listener(c, im, dn):
                    def _on_coordinator_update():
                        d = devices.get(dn)
                        if d and _is_device_home(d):
                            hlat, hlon = _get_home_coords(hass)
                            if hlat is not None:
                                _apply_home_to_coordinator(c, im, hlat, hlon, d)
                    return _on_coordinator_update
                coord.async_add_listener(_make_listener(coord, imei, dev_name_match))
                registered_listeners.add(listener_key)

            if _is_device_home(dev):
                _apply_home_to_coordinator(coord, imei, home_lat, home_lon, dev)
                coord.async_set_updated_data(coord.data)


def _process_service_info(service_info, key_lookup, devices):
    """Extract FindMy key from BLE advertisement and update device state."""
    mfg_data = service_info.manufacturer_data.get(APPLE_MFG_ID)
    if not mfg_data or len(mfg_data) < 25 or mfg_data[0] != FINDMY_TYPE:
        return None
    key_frag = bytes(mfg_data[3:25])
    device_name = key_lookup.get(key_frag)
    if device_name is None:
        return None
    dev = devices[device_name]
    dev["rssi"] = service_info.rssi
    dev["last_seen"] = dt_util.utcnow()
    dev["mac"] = service_info.address
    return device_name


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    conf = config[DOMAIN]
    devices = {}
    key_lookup: dict[bytes, str] = {}
    # Track known MAC -> device_name for RSSI polling
    mac_to_device: dict[str, str] = {}

    for dev_conf in conf["devices"]:
        name = dev_conf["name"]
        fragments = await hass.async_add_executor_job(_load_key_fragments, dev_conf["keyfile"])
        for frag in fragments:
            key_lookup[frag] = name
        devices[name] = {"rssi": None, "last_seen": None, "timeout": dev_conf["timeout"], "mac": None}

    registered_listeners: set[str] = set()
    hass.data[DOMAIN] = {"devices": devices, "key_lookup": key_lookup}

    def _ble_callback(service_info, change) -> None:
        """Handle new/changed BLE advertisements (fires on first discovery + data change)."""
        try:
            device_name = _process_service_info(service_info, key_lookup, devices)
            if device_name:
                mac_to_device[service_info.address] = device_name
                async_dispatcher_send(hass, SIGNAL_UPDATE.format(device_name))
        except Exception:
            _LOGGER.error("findmy_ble callback error: %s", traceback.format_exc())

    async_register_callback(
        hass, _ble_callback, {"manufacturer_id": APPLE_MFG_ID}, BluetoothScanningMode.PASSIVE
    )

    async def _periodic_poll(_now):
        """Poll RSSI for known MACs and sync to cloud_gps."""
        try:
            # Poll latest RSSI for all known MACs
            for mac, device_name in list(mac_to_device.items()):
                info = async_last_service_info(hass, mac)
                if info is None:
                    continue
                result = _process_service_info(info, key_lookup, devices)
                if result:
                    async_dispatcher_send(hass, SIGNAL_UPDATE.format(result))

            # Sync home devices to cloud_gps
            _sync_to_cloud_gps(hass, devices, registered_listeners)
        except Exception:
            _LOGGER.error("findmy_ble poll error: %s", traceback.format_exc())

    async_track_time_interval(hass, _periodic_poll, timedelta(seconds=30))

    await discovery.async_load_platform(hass, "sensor", DOMAIN, {}, config)
    await discovery.async_load_platform(hass, "binary_sensor", DOMAIN, {}, config)
    _LOGGER.info("Macless Haystack Companion loaded: %d devices, %d keys", len(devices), len(key_lookup))
    return True

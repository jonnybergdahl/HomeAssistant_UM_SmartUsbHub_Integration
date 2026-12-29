"""The UM Smart USB Hub integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import UsbHubClient
from .const import DOMAIN
from .coordinator import UsbHubConfigEntry, UsbHubCoordinator
from .entity import hub_device_fields, port_device_identifier, port_device_name
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: UsbHubConfigEntry) -> bool:
    """Set up a hub from a config entry."""
    client = UsbHubClient(async_get_clientsession(hass), entry.data[CONF_HOST])
    coordinator = UsbHubCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Register the hub device first: it's the parent of the port devices.
    device_registry = dr.async_get(hass)
    hub_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id, **hub_device_fields(coordinator)
    )
    coordinator.hub_device_id = hub_device.id

    entry.async_on_unload(
        coordinator.async_add_listener(_device_sync_listener(hass, coordinator))
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _device_sync_listener(hass: HomeAssistant, coordinator: UsbHubCoordinator):
    """Keep device names and firmware version in step with the hub."""
    last: tuple[str, str, list[str]] | None = None

    @callback
    def _sync() -> None:
        nonlocal last
        if coordinator.data is None:
            return
        hub = coordinator.data.hub
        port_names = [port_device_name(port) for port in coordinator.data.ports]
        if last == (wanted := (hub.name, hub.fw, port_names)):
            return
        last = wanted
        registry = dr.async_get(hass)
        # The registry ignores values that haven't changed.
        if registry.async_get(coordinator.hub_device_id) is not None:
            registry.async_update_device(
                coordinator.hub_device_id, name=hub.name, sw_version=hub.fw
            )
        for port, name in zip(coordinator.data.ports, port_names, strict=True):
            child = registry.async_get_child_device_by_identifier(
                port_device_identifier(coordinator, port.n),
                coordinator.config_entry.entry_id,
            )
            if child is not None:
                registry.async_update_child_device(child.id, name=name)

    return _sync


async def async_unload_entry(hass: HomeAssistant, entry: UsbHubConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

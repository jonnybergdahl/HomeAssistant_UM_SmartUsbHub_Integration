"""Base entities for the UM Smart USB Hub."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    ChildDeviceInfo,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import PortState
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import UsbHubConfigEntry, UsbHubCoordinator, UsbHubData

# (key, supported by the hub's firmware?, entity factory)
type Feature = tuple[str, Callable[[UsbHubData], bool], Callable[[], Entity]]


@callback
def async_add_feature_entities(
    entry: UsbHubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    features: Iterable[Feature],
) -> None:
    """Add entities for firmware features, now or once the hub reports them.

    Checked at setup and after every coordinator update, so a hub that gets
    a firmware upgrade while Home Assistant runs gains the new entities
    without a reload. An entity is added once; if a later downgrade drops the
    feature, it stays and goes unavailable.
    """
    coordinator = entry.runtime_data
    pending = list(features)

    @callback
    def _add_supported() -> None:
        data = coordinator.data
        if data is None or not pending:
            return
        ready = [feature for feature in pending if feature[1](data)]
        if not ready:
            return
        for feature in ready:
            pending.remove(feature)
        async_add_entities([factory() for _key, _supported, factory in ready])

    _add_supported()
    if pending:
        entry.async_on_unload(coordinator.async_add_listener(_add_supported))


def hub_device_fields(coordinator: UsbHubCoordinator) -> dict[str, Any]:
    """Device registry fields for the hub itself, as a plain dict.

    `device_registry.async_get_or_create` takes these as keyword arguments;
    unpacking a `DeviceInfo` there is deprecated.
    """
    hub = coordinator.data.hub
    fields: dict[str, Any] = {
        "identifiers": {(DOMAIN, coordinator.id_prefix)},
        "name": hub.name,
        "manufacturer": MANUFACTURER,
        "model": MODEL,
        "sw_version": hub.fw,
        "configuration_url": f"http://{coordinator.client.host}",
    }
    if hub.mac:
        # Same normalisation as ESPHome, so both integrations share one device.
        fields["connections"] = {(CONNECTION_NETWORK_MAC, format_mac(hub.mac))}
    return fields


def hub_device_info(coordinator: UsbHubCoordinator) -> DeviceInfo:
    """Device info for the hub itself."""
    return DeviceInfo(**hub_device_fields(coordinator))


def port_device_name(port: PortState) -> str:
    """Name of a port's child device, following the name set on the hub.

    Without the hub's name: Home Assistant adds the parent's name where needed.
    """
    base = f"Port {port.n}"
    return f"{base} ({port.name})" if port.name else base


def port_device_identifier(coordinator: UsbHubCoordinator, n: int) -> tuple[str, str]:
    """Device registry identifier of a port.

    Unchanged since 0.1.0, where ports were main devices linked with
    `via_device_id`: Home Assistant finds those by it and converts them to
    child devices with their device ids kept.
    """
    return (DOMAIN, f"{coordinator.id_prefix}_port{n}")


def port_device_info(coordinator: UsbHubCoordinator, n: int) -> ChildDeviceInfo:
    """Device info for one port, a child device of the hub."""
    return ChildDeviceInfo(
        identifiers={port_device_identifier(coordinator, n)},
        name=port_device_name(coordinator.data.port(n)),
        parent_device_id=coordinator.hub_device_id,
    )


class UsbHubEntity(CoordinatorEntity[UsbHubCoordinator]):
    """An entity on the hub device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UsbHubCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.id_prefix}_{key}"
        self._attr_device_info = hub_device_info(coordinator)


class UsbHubPortEntity(CoordinatorEntity[UsbHubCoordinator]):
    """An entity on one port's child device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UsbHubCoordinator, n: int, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self.port_number = n
        self._attr_unique_id = f"{coordinator.id_prefix}_port{n}_{key}"
        self._attr_device_info = port_device_info(coordinator, n)

    @property
    def port(self) -> PortState:
        """Current state of this entity's port."""
        return self.coordinator.data.port(self.port_number)

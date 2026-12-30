"""Tests for entity setup, state and writes."""

from __future__ import annotations

from dataclasses import replace

from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.um_smart_usb_hub.const import CONF_ID_PREFIX, DOMAIN
from custom_components.um_smart_usb_hub.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import BASE, load


async def test_setup_and_unload(
    hass: HomeAssistant, setup_integration: MockConfigEntry
) -> None:
    assert setup_integration.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(setup_integration.entry_id)
    assert setup_integration.state is ConfigEntryState.NOT_LOADED


async def test_setup_retry_on_error(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(f"{BASE}/hub", exc=TimeoutError)
    aioclient_mock.get(f"{BASE}/ports", exc=TimeoutError)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_devices(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    # The hub is the only main device; the ports are its children.
    (hub,) = dr.async_entries_for_config_entry(
        device_registry, setup_integration.entry_id
    )
    assert hub.identifiers == {(DOMAIN, "usb-hub")}
    assert hub.sw_version == "2.3.0"
    assert hub.manufacturer == "Unexpected Maker"
    ports = {
        ident: port
        for port in dr.async_entries_for_parent_device(device_registry, hub.id)
        for _domain, ident in port.identifiers
    }
    assert {ident: port.name for ident, port in ports.items()} == {
        f"usb-hub_port{n}": f"Port {n}" for n in range(1, 7)
    }


async def test_upgrade_converts_port_devices(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Port devices from 0.2.0 and older become children and keep their settings."""
    config_entry.add_to_hass(hass)
    hub = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, "usb-hub")},
        name="Smart USB Hub",
    )
    old = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, "usb-hub_port1")},
        name="Smart USB Hub Port 1",
        manufacturer="Unexpected Maker",
        model="Smart USB Hub 6 port",
        via_device_id=hub.id,
    )
    device_registry.async_update_device(
        old.id, area_id="office", name_by_user="Printer", labels={"usb"}
    )
    switch = entity_registry.async_get_or_create(
        "switch",
        DOMAIN,
        "usb-hub_port1_power",
        config_entry=config_entry,
        device_id=old.id,
        suggested_object_id="my_printer",
    )
    # A restart: the devices weren't registered during this run.
    device_registry._live_device_ids.clear()

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    port = device_registry.async_get_child_device_by_identifier(
        (DOMAIN, "usb-hub_port1"), config_entry.entry_id
    )
    assert port.id == old.id
    assert port.parent_device_id == hub.id
    assert (port.area_id, port.name_by_user, port.labels) == (
        "office",
        "Printer",
        {"usb"},
    )
    assert port.name == "Port 1"
    assert entity_registry.async_get(switch.entity_id).device_id == old.id
    assert hass.states.get(switch.entity_id).state == STATE_ON


async def test_device_names_follow_hub(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Names and firmware changed on the hub reach the hub and port devices."""
    coordinator = setup_integration.runtime_data
    data = coordinator.data
    coordinator.async_set_updated_data(
        replace(
            data,
            hub=replace(data.hub, name="Desk hub", fw="2.4.0"),
            ports=[replace(p, name="Pi") if p.n == 2 else p for p in data.ports],
        )
    )
    await hass.async_block_till_done()
    hub = device_registry.async_get(coordinator.hub_device_id)
    assert (hub.name, hub.sw_version) == ("Desk hub", "2.4.0")
    names = {
        port.name
        for port in dr.async_entries_for_parent_device(device_registry, hub.id)
    }
    assert names == {"Port 1", "Port 2 (Pi)", *(f"Port {n}" for n in range(3, 7))}


async def test_states(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    assert hass.states.get("switch.smart_usb_hub_port_1").state == STATE_ON
    assert hass.states.get("switch.smart_usb_hub_port_2").state == STATE_OFF
    assert (
        hass.states.get("binary_sensor.smart_usb_hub_port_1_device_connected").state
        == STATE_ON
    )
    assert (
        hass.states.get("binary_sensor.smart_usb_hub_port_1_over_current").state
        == STATE_OFF
    )
    assert float(hass.states.get("sensor.smart_usb_hub_port_1_current").state) == 77.6
    assert float(hass.states.get("sensor.smart_usb_hub_port_1_voltage").state) == 4.64
    # mW reported, shown in W
    assert float(hass.states.get("sensor.smart_usb_hub_port_1_power").state) == 0.3601
    assert hass.states.get("sensor.smart_usb_hub_port_1_led_state").state == "green"
    assert float(hass.states.get("sensor.smart_usb_hub_temperature").state) == 32.1
    assert hass.states.get("sensor.smart_usb_hub_reset_reason").state == "usb"
    assert hass.states.get("binary_sensor.smart_usb_hub_main_5v").state == STATE_ON
    assert (
        hass.states.get("binary_sensor.smart_usb_hub_hardware_problem").state
        == STATE_OFF
    )
    assert hass.states.get("select.smart_usb_hub_port_1_power_mode").state == "connect"
    assert hass.states.get("select.smart_usb_hub_port_2_power_mode").state == "manual"
    assert hass.states.get("switch.smart_usb_hub_leds").state == STATE_ON
    assert float(hass.states.get("number.smart_usb_hub_led_brightness").state) == 50
    assert hass.states.get("text.smart_usb_hub_port_1_name").state == ""


async def test_disabled_by_default(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    for entity_id in (
        "sensor.smart_usb_hub_wifi_signal",
        "switch.smart_usb_hub_esphome_api",
        "select.smart_usb_hub_measurement_averaging",
        "number.smart_usb_hub_utc_offset",
    ):
        entry = entity_registry.async_get(entity_id)
        assert entry is not None, entity_id
        assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_monitor_missing_makes_readings_unavailable(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    ports = load("ports")
    ports["ports"][0]["monitor"] = False
    aioclient_mock.get(f"{BASE}/hub", json=load("hub"))
    aioclient_mock.get(f"{BASE}/ports", json=ports)
    aioclient_mock.get(f"{BASE}/settings/schema", json=load("settings_schema"))
    aioclient_mock.get(f"{BASE}/schedules", json=load("schedules"))
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.smart_usb_hub_port_1_current").state == "unavailable"
    assert hass.states.get("sensor.smart_usb_hub_port_2_current").state != "unavailable"


async def test_turn_on_port(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
) -> None:
    status = load("status")
    status["ports"][1]["enabled"] = True
    status["ports"][1]["state"] = "pulse"
    mock_hub.post(f"{BASE}/port", json=status)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {ATTR_ENTITY_ID: "switch.smart_usb_hub_port_2"},
        blocking=True,
    )
    call = mock_hub.mock_calls[-1]
    assert call[0] == "POST"
    assert dict(call[1].query) == {"n": "2", "on": "1"}
    assert hass.states.get("switch.smart_usb_hub_port_2").state == STATE_ON


async def test_all_ports_off(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
) -> None:
    ports = load("ports")
    for p in ports["ports"]:
        p["enabled"] = False
    mock_hub.post(f"{BASE}/hub/ports", json=ports)
    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: "button.smart_usb_hub_all_ports_off"},
        blocking=True,
    )
    assert dict(mock_hub.mock_calls[-1][1].query) == {"on": "0"}
    assert hass.states.get("switch.smart_usb_hub_port_1").state == STATE_OFF


async def test_identify(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
) -> None:
    mock_hub.post(f"{BASE}/identify", json={"ok": True})
    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: "button.smart_usb_hub_port_3_identify"},
        blocking=True,
    )
    assert dict(mock_hub.mock_calls[-1][1].query) == {"n": "3"}


async def test_set_power_mode(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
) -> None:
    mock_hub.post(f"{BASE}/settings", json={"ok": True})
    # The hub accepts the write; reads after it return the new value.
    updated = load("settings_schema")
    for group in updated["groups"]:
        if group["name"] == "ports":
            group["values"]["power_mode"][1] = "boot"
    original = load("settings_schema")
    calls = {"n": 0}

    async def schema_response(method, url, data):
        calls["n"] += 1
        # First read is the read-modify-write snapshot, later reads verify.
        return AiohttpClientMockResponse(
            method, url, json=original if calls["n"] == 1 else updated
        )

    mock_hub.clear_requests()
    mock_hub.get(f"{BASE}/hub", json=load("hub"))
    mock_hub.get(f"{BASE}/ports", json=load("ports"))
    mock_hub.get(f"{BASE}/schedules", json=load("schedules"))
    mock_hub.get(f"{BASE}/settings/schema", side_effect=schema_response)
    mock_hub.post(f"{BASE}/settings", json={"ok": True})

    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: "select.smart_usb_hub_port_2_power_mode", "option": "boot"},
        blocking=True,
    )
    posts = [c for c in mock_hub.mock_calls if c[0] == "POST"]
    assert posts[-1][2] == {
        "ports": {
            "power_mode": ["connect", "boot", "connect", "manual", "manual", "manual"]
        }
    }
    assert hass.states.get("select.smart_usb_hub_port_2_power_mode").state == "boot"


async def test_diagnostics_redacts(
    hass: HomeAssistant, setup_integration: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_integration)
    assert diag["hub"]["network"]["ssid"] == "**REDACTED**"
    assert diag["entry"]["data"]["host"] == "**REDACTED**"
    assert "wifi" not in diag["settings"]


async def test_mac_links_device(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    device_registry: dr.DeviceRegistry,
) -> None:
    hub = load("hub")
    hub["mac"] = "98A316C8D324"
    aioclient_mock.get(f"{BASE}/hub", json=hub)
    aioclient_mock.get(f"{BASE}/ports", json=load("ports"))
    aioclient_mock.get(f"{BASE}/settings/schema", json=load("settings_schema"))
    aioclient_mock.get(f"{BASE}/schedules", json=load("schedules"))
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    devices = [
        d
        for d in dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        )
        if (DOMAIN, "usb-hub") in d.identifiers
    ]
    assert devices[0].connections == {(dr.CONNECTION_NETWORK_MAC, "98:a3:16:c8:d3:24")}


async def test_existing_entry_gets_mac_and_keeps_entities(
    hass: HomeAssistant, setup_integration: MockConfigEntry
) -> None:
    """An entry added with the host name changes id; its entities don't."""
    assert setup_integration.unique_id == "aa:bb:cc:dd:ee:ff"
    assert setup_integration.data[CONF_ID_PREFIX] == "usb-hub"

    def ids() -> tuple[set[str], set[tuple[str, str]]]:
        entities = er.async_entries_for_config_entry(
            er.async_get(hass), setup_integration.entry_id
        )
        return (
            {device_id for e in entities if (device_id := e.device_id)},
            {(e.entity_id, e.unique_id) for e in entities},
        )

    before = ids()
    assert all(unique_id.startswith("usb-hub_") for _, unique_id in before[1])
    assert await hass.config_entries.async_reload(setup_integration.entry_id)
    await hass.async_block_till_done()
    assert ids() == before
    assert setup_integration.data[CONF_ID_PREFIX] == "usb-hub"


async def test_hub_set_up_twice_keeps_ids(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two entries never get the same MAC address."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="aa:bb:cc:dd:ee:ff",
        data={},
        disabled_by=ConfigEntryDisabler.USER,
    ).add_to_hass(hass)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.unique_id == "usb-hub"
    assert "is set up twice" in caplog.text

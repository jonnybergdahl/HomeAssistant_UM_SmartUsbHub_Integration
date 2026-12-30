"""Tests for the config flow."""

from __future__ import annotations

from ipaddress import ip_address
import json
from pathlib import Path
from typing import Any

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.um_smart_usb_hub.const import (
    CONF_ID_PREFIX,
    CONF_SCAN_INTERVAL,
    DOMAIN,
)

from .conftest import BASE, HOST, load

MAC = "aa:bb:cc:dd:ee:ff"
OTHER_MAC = "aa:bb:cc:dd:ee:00"

ZEROCONF = ZeroconfServiceInfo(
    ip_address=ip_address(HOST),
    ip_addresses=[ip_address(HOST)],
    hostname="usb-hub.local.",
    name="usb-hub._http._tcp.local.",
    port=80,
    type="_http._tcp.local.",
    properties={},
)


async def test_user_flow(hass: HomeAssistant, mock_hub: AiohttpClientMocker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Smart USB Hub"
    assert result["data"] == {CONF_HOST: HOST}
    assert result["result"].unique_id == MAC


async def test_user_flow_cannot_connect(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/hub", exc=TimeoutError)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/hub", json=load("hub"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_not_a_hub(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/hub", json={"hello": "world"})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["errors"] == {"base": "not_a_hub"}


async def test_user_flow_already_configured(
    hass: HomeAssistant, mock_hub: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_flow(
    hass: HomeAssistant, mock_hub: AiohttpClientMocker
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=ZEROCONF
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: HOST}


async def test_zeroconf_updates_host(
    hass: HomeAssistant, mock_hub: AiohttpClientMocker
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "10.0.0.9"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=ZEROCONF
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure(
    hass: HomeAssistant, setup_integration: MockConfigEntry
) -> None:
    result = await setup_integration.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"


async def test_options(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    result = await hass.config_entries.options.async_init(setup_integration.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 10}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_integration.options == {CONF_SCAN_INTERVAL: 10}


async def test_zeroconf_renamed_hub_by_txt_records(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A renamed hub is found through its vendor/model TXT records."""
    hub = load("hub")
    hub["network"]["hostname"] = "lab-hub"
    aioclient_mock.get(f"{BASE}/hub", json=hub)
    info = ZeroconfServiceInfo(
        ip_address=ip_address(HOST),
        ip_addresses=[ip_address(HOST)],
        hostname="lab-hub.local.",
        name="lab-hub._http._tcp.local.",
        port=80,
        type="_http._tcp.local.",
        properties={"vendor": "unexpectedmaker", "model": "smart-usb-hub"},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
    )
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == MAC


def test_manifest_matches_txt_records() -> None:
    """The manifest discovers hubs by TXT records, whatever their name."""
    manifest = json.loads(
        (
            Path(__file__).parents[1]
            / "custom_components/um_smart_usb_hub/manifest.json"
        ).read_text()
    )
    assert {
        "type": "_http._tcp.local.",
        "properties": {"vendor": "unexpectedmaker", "model": "smart-usb-hub"},
    } in manifest["zeroconf"]


OTHER_HOST = "192.168.1.101"


def _hub(*, mac: str | None = MAC, hostname: str = "usb-hub") -> dict[str, Any]:
    """The hub's info, with another MAC address (None: old firmware) or name."""
    hub = load("hub")
    hub["network"]["hostname"] = hostname
    if mac is None:
        del hub["network"]["mac"]
    else:
        hub["network"]["mac"] = mac.upper()
    return hub


def _mock_other_hub(mock: AiohttpClientMocker, hub: dict[str, Any]) -> None:
    """Answer as a hub at OTHER_HOST."""
    base = f"http://{OTHER_HOST}/api"
    mock.get(f"{base}/hub", json=hub)
    mock.get(f"{base}/ports", json=load("ports"))
    mock.get(f"{base}/settings/schema", json=load("settings_schema"))
    mock.get(f"{base}/schedules", json=load("schedules"))


async def _add(hass: HomeAssistant, source: str, host: str) -> dict[str, Any]:
    """Run a user or discovery flow for the hub at host, to its end."""
    if source == SOURCE_USER:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data={CONF_HOST: host}
        )
    else:
        info = ZeroconfServiceInfo(
            ip_address=ip_address(host),
            ip_addresses=[ip_address(host)],
            hostname="usb-hub.local.",
            name="usb-hub._http._tcp.local.",
            port=80,
            type="_http._tcp.local.",
            properties={},
        )
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
        )
        if result["type"] is FlowResultType.FORM:
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {}
            )
    await hass.async_block_till_done()
    return result


@pytest.mark.parametrize("source", [SOURCE_USER, SOURCE_ZEROCONF])
async def test_two_hubs_with_the_same_hostname(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    source: str,
) -> None:
    """A second hub gets its own entry and leaves the first one alone."""
    registry = er.async_get(hass)
    first = er.async_entries_for_config_entry(registry, setup_integration.entry_id)
    _mock_other_hub(aioclient_mock, _hub(mac=OTHER_MAC))

    result = await _add(hass, source, OTHER_HOST)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER_MAC
    assert result["result"].data == {CONF_HOST: OTHER_HOST}
    assert setup_integration.data[CONF_HOST] == HOST
    second = er.async_entries_for_config_entry(registry, result["result"].entry_id)
    assert len(second) == len(first)
    assert (
        er.async_entries_for_config_entry(registry, setup_integration.entry_id) == first
    )


async def test_same_hostname_while_entry_has_no_mac(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """An entry that still has the host name isn't pointed at another hub."""
    config_entry.add_to_hass(hass)
    _mock_other_hub(aioclient_mock, _hub(mac=OTHER_MAC))
    result = await _add(hass, SOURCE_ZEROCONF, OTHER_HOST)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data[CONF_HOST] == HOST


@pytest.mark.parametrize("first_has_mac", [True, False])
async def test_old_firmware_hostname_match_keeps_address(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, first_has_mac: bool
) -> None:
    """Without a MAC address, a match on the host name never moves an entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=MAC if first_has_mac else "usb-hub",
        data={CONF_HOST: HOST} | ({CONF_ID_PREFIX: "usb-hub"} if first_has_mac else {}),
    )
    entry.add_to_hass(hass)
    _mock_other_hub(aioclient_mock, _hub(mac=None))
    result = await _add(hass, SOURCE_USER, OTHER_HOST)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


async def test_old_firmware_uses_hostname(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    _mock_other_hub(aioclient_mock, _hub(mac=None))
    result = await _add(hass, SOURCE_USER, OTHER_HOST)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "usb-hub"


async def test_user_flow_while_discovered(
    hass: HomeAssistant, mock_hub: AiohttpClientMocker
) -> None:
    """A hub waiting as discovered can be added by hand."""
    discovered = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=ZEROCONF
    )
    assert discovered["step_id"] == "zeroconf_confirm"
    result = await _add(hass, SOURCE_USER, HOST)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not hass.config_entries.flow.async_progress()


async def test_confirm_discovery_after_entry_got_mac(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_hub: AiohttpClientMocker,
) -> None:
    """Confirming a stale discovery doesn't replace the hub's entry."""
    discovered = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=ZEROCONF
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(discovered["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]


@pytest.mark.parametrize("source", [SOURCE_USER, SOURCE_ZEROCONF])
async def test_renamed_and_moved_hub_is_recognised(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    source: str,
) -> None:
    """A hub with a new host name and address is still the same hub."""
    _mock_other_hub(aioclient_mock, _hub(hostname="lab-hub"))
    result = await _add(hass, source, OTHER_HOST)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert setup_integration.data[CONF_HOST] == OTHER_HOST


@pytest.mark.parametrize(
    ("hub", "reason"),
    [
        (_hub(hostname="lab-hub"), "reconfigure_successful"),
        (_hub(mac=OTHER_MAC), "wrong_device"),
        (_hub(mac=None), "wrong_device"),
    ],
)
async def test_reconfigure_checks_mac(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    hub: dict[str, Any],
    reason: str,
) -> None:
    """Reconfigure accepts a renamed hub, but not another one."""
    _mock_other_hub(aioclient_mock, hub)
    result = await setup_integration.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: OTHER_HOST}
    )
    await hass.async_block_till_done()
    assert result["reason"] == reason
    accepted = reason == "reconfigure_successful"
    assert setup_integration.data[CONF_HOST] == (OTHER_HOST if accepted else HOST)


@pytest.mark.parametrize(
    ("other_entry", "reason"),
    [(False, "reconfigure_successful"), (True, "already_configured")],
)
async def test_reconfigure_entry_without_mac(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    other_entry: bool,
    reason: str,
) -> None:
    """An entry without a MAC address gets it, unless another entry has it."""
    config_entry.add_to_hass(hass)
    if other_entry:
        MockConfigEntry(
            domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "10.0.0.9"}
        ).add_to_hass(hass)
    _mock_other_hub(aioclient_mock, _hub())
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: OTHER_HOST}
    )
    await hass.async_block_till_done()
    assert result["reason"] == reason
    assert config_entry.unique_id == ("usb-hub" if other_entry else MAC)

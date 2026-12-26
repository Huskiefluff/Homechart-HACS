"""The Homechart integration."""
from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import HomechartApi, HomechartApiError, HomechartAuthError
from .const import CONF_API_KEY, CONF_URL, DEFAULT_URL, DOMAIN
from .coordinator import (
    HomechartConfigEntry,
    HomechartData,
    HomechartEventCoordinator,
    HomechartTaskCoordinator,
)
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.CALENDAR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Homechart actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HomechartConfigEntry) -> bool:
    """Set up Homechart from a config entry."""
    api = HomechartApi(
        url=entry.data.get(CONF_URL, DEFAULT_URL),
        api_key=entry.data[CONF_API_KEY],
        time_zone=dt_util.get_default_time_zone(),
    )

    try:
        account = await hass.async_add_executor_job(api.get_account)
        members = await hass.async_add_executor_job(api.get_household_members)
    except HomechartAuthError as err:
        # Home Assistant asks for a new session
        raise ConfigEntryAuthFailed(str(err)) from err
    except HomechartApiError as err:
        # Home Assistant tries again by itself
        raise ConfigEntryNotReady(str(err)) from err

    _update_unique_id(hass, entry, account.get("id"))

    tasks = HomechartTaskCoordinator(hass, entry, api)
    events = HomechartEventCoordinator(hass, entry, api)
    await tasks.async_config_entry_first_refresh()
    await events.async_config_entry_first_refresh()

    device_registry = dr.async_get(hass)
    household = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_household")},
        name="Homechart Household",
        manufacturer="Homechart",
        model="Household",
        entry_type=dr.DeviceEntryType.SERVICE,
    )
    for member in members:
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, f"{entry.entry_id}_{member.id}")},
            name=f"Homechart: {member.name}",
            manufacturer="Homechart",
            model="Member",
            entry_type=dr.DeviceEntryType.SERVICE,
            via_device_id=household.id,
        )

    entry.runtime_data = HomechartData(api, members, tasks, events)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomechartConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _update_unique_id(
    hass: HomeAssistant, entry: HomechartConfigEntry, account_id: str | None
) -> None:
    """Let the entry be known by its account.

    Up to v1.0.0 the ID was a random number, so the same account could be added
    twice.
    """
    if not account_id or entry.unique_id == account_id:
        return
    if hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, account_id):
        return
    hass.config_entries.async_update_entry(entry, unique_id=account_id)

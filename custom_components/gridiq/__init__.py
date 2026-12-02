"""The GridIQ Energy Controller integration."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN, FRONTEND_SCRIPT_URL, VERSION
from .coordinator import GridIQCoordinator
from .storage import GridIQStorage

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.BUTTON,
]


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve frontend/gridiq-card.js and register it as a Lovelace resource."""
    frontend_file = Path(__file__).parent / "frontend" / "gridiq-card.js"
    if not frontend_file.exists():
        _LOGGER.debug(
            "GridIQ frontend bundle not found at %s; skipping auto-registration",
            frontend_file,
        )
        return

    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_SCRIPT_URL, str(frontend_file), cache_headers=False)]
        )
    except RuntimeError:
        # Path already registered on reload
        pass

    lovelace = hass.data.get("lovelace")
    if lovelace is None or getattr(lovelace, "mode", None) != "storage":
        return

    resources = getattr(lovelace, "resources", None)
    if resources is None:
        return

    await resources.async_load()
    versioned_url = f"{FRONTEND_SCRIPT_URL}?v={VERSION}"

    for item in resources.async_items():
        url = item.get("url", "")
        if url.startswith(FRONTEND_SCRIPT_URL):
            if url != versioned_url:
                await resources.async_update_item(
                    item["id"], {"res_type": "module", "url": versioned_url}
                )
                _LOGGER.info("Updated GridIQ Lovelace resource to %s", versioned_url)
            return

    await resources.async_create_item({"res_type": "module", "url": versioned_url})
    _LOGGER.info("Registered GridIQ Lovelace resource: %s", versioned_url)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridIQ Energy Controller from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    await _async_register_frontend(hass)

    storage = GridIQStorage(hass)
    await storage.async_load()

    coordinator = GridIQCoordinator(hass, entry, storage)
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Run initial calculation once Restored entities have populated coordinator.controls
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_setup_listeners()

    _async_register_services(hass, coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


def _async_register_services(hass: HomeAssistant, coordinator: GridIQCoordinator) -> None:
    """Register GridIQ domain services for automations and dashboard buttons."""

    async def handle_dispatch(call: ServiceCall) -> None:
        await coordinator.async_run_dispatcher()

    async def handle_overnight(call: ServiceCall) -> None:
        await coordinator.async_calculate_overnight_target()

    async def handle_tariff_sim(call: ServiceCall) -> None:
        await coordinator.async_run_tariff_simulation()

    async def handle_kernel(call: ServiceCall) -> None:
        await coordinator.async_find_best_kernel()

    async def handle_damping(call: ServiceCall) -> None:
        await coordinator.async_update_solar_damping()

    async def handle_hp_predict(call: ServiceCall) -> None:
        await coordinator.async_predict_heatpump_load()

    async def handle_dhw_sim(call: ServiceCall) -> None:
        await coordinator.async_optimize_dhw()

    async def handle_dhw_boost(call: ServiceCall) -> None:
        await coordinator.async_trigger_dhw_boost()

    services = {
        "dispatch_now": handle_dispatch,
        "calculate_overnight_target": handle_overnight,
        "run_tariff_simulation": handle_tariff_sim,
        "find_best_kernel": handle_kernel,
        "tune_solcast": handle_damping,
        "predict_heatpump_load": handle_hp_predict,
        "optimize_dhw": handle_dhw_sim,
        "boost_dhw": handle_dhw_boost,
    }
    for srv_name, handler in services.items():
        if not hass.services.has_service(DOMAIN, srv_name):
            hass.services.async_register(DOMAIN, srv_name, handler)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a GridIQ config entry."""
    coordinator: GridIQCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_unload_listeners()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok

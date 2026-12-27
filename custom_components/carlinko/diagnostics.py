"""CarLinko diagnostics. Never export config entries, telemetry or raw responses."""

from homeassistant.core import HomeAssistant

from . import CarlinkoConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: CarlinkoConfigEntry) -> dict:
    """Return only 0x44 counters since this entry was loaded."""
    return {"permission_44": entry.runtime_data.permissions.diagnostics()}

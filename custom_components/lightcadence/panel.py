"""Same-origin, administrator-only HA panel; no credentials in static assets."""
from pathlib import Path
import hashlib

from homeassistant.components import panel_custom
from homeassistant.components.http import StaticPathConfig

from .const import DOMAIN

MODULE_URL = "/lightcadence_assets/panel.js"


async def register_panel(hass):
    bundle = Path(__file__).parent / "frontend" / "panel.js"
    if not await hass.async_add_executor_job(bundle.is_file):
        # Fail setup explicitly instead of silently exposing a broken panel.
        return False
    digest=await hass.async_add_executor_job(lambda: hashlib.sha256(bundle.read_bytes()).hexdigest())
    versioned_url=f"/lightcadence_assets/{digest}/panel.js"
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE_URL, str(bundle), False),
        StaticPathConfig(versioned_url, str(bundle), False),
    ])
    await panel_custom.async_register_panel(
        hass, frontend_url_path=DOMAIN, webcomponent_name="lightcadence-ha-panel",
        sidebar_title="LightCadence", sidebar_icon="mdi:lightbulb-group",
        module_url=versioned_url, require_admin=True,
    )
    # Optional simulation uses the same component inside the primary panel.
    # Do not advertise a second, often unconfigured HA sidebar application.
    return True

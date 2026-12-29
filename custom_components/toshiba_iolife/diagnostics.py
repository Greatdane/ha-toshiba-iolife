"""Diagnostics for Toshiba IoLIFE (credentials and IDs redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import IoLifeConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD}
# Only these appliance fields are included; everything else (IDs, home and user details) is left out.
ALLOWED = ("type", "modelName", "modelNumber", "pluginType", "onlineStatus", "wifiVersion")


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: IoLifeConfigEntry) -> dict[str, Any]:
    c = entry.runtime_data
    out = []
    for n, (aid, a) in enumerate(c.appliances.items()):
        st = c.data.get(aid) if c.data else None
        out.append({
            "appliance": {k: a.raw.get(k) for k in ALLOWED if k in a.raw},
            "appliance_fields": sorted(a.raw),
            "decoder": c.types[aid].key,
            "experimental": c.types[aid].experimental,
            "online": st.online if st else None,
            "failures": st.failures if st else None,
            "last_error": st.last_error if st else None,
            "body_hex": st.status.body.hex() if st and st.status else None,
            "index": n,
        })
    return {"entry": async_redact_data(dict(entry.data), TO_REDACT),
            "control": {"control_enabled": c.control_enabled, "heating_enabled": c.heating_enabled},
            "appliances": out}

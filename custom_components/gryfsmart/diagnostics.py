"""Only diagnostic metadata, never settings, credentials or user projects."""

from .gateways import connection_info, manager


async def async_get_config_entry_diagnostics(hass, entry):
    hub = getattr(entry, "runtime_data", None)
    client = getattr(hub, "client", None)
    states = getattr(getattr(client, "store", None), "states", {})
    return {
        "connection": connection_info(entry, hub, manager(hass).devices),
        "modules": [
            {
                "id": module.id,
                "model": module.display_model,
                "firmware": module.firmware,
                "online": bool(client.connected and getattr(states.get(module.id), "online", False)),
            }
            for module in getattr(client, "modules", {}).values()
        ],
    }

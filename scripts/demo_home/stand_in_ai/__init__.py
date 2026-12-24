"""A stand-in with an AI Task entity. It never connects to anything."""


async def async_setup_entry(hass, entry):
    """Set up the entity."""
    await hass.config_entries.async_forward_entry_setups(entry, ["ai_task"])
    return True

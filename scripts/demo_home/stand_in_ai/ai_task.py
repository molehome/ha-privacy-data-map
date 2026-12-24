from homeassistant.components.ai_task import AITaskEntity, AITaskEntityFeature


class T(AITaskEntity):
    _attr_name = "Claude"
    _attr_unique_id = "c"
    _attr_supported_features = (
        AITaskEntityFeature.GENERATE_DATA | AITaskEntityFeature.SUPPORT_ATTACHMENTS
    )


async def async_setup_entry(hass, entry, add):
    add([T()])

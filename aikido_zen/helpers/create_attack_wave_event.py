import json
from aikido_zen.helpers.get_current_unixtime_ms import get_unixtime_ms
from aikido_zen.helpers.logging import logger
from aikido_zen.storage.attack_wave_detector_store import attack_wave_detector_store


def create_attack_wave_event(context):
    try:
        metadata = {}

        samples = attack_wave_detector_store.get_samples_for_ip(context.remote_address)
        if samples:
            # Convert samples to JSON string, since metadata is a key-value store of strings.
            # If the text is too long, drop samples, because cutting it would break the JSON.
            while len(encoded := json.dumps(samples)) > 32000:
                samples = samples[:-1]
            metadata["samples"] = encoded

        attack_wave_detector_store.clear_samples_for_ip(context.remote_address)

        return {
            "type": "detected_attack_wave",
            "attack": {
                "user": getattr(context, "user", None),
                "metadata": metadata,
            },
            "request": extract_request_if_possible(context),
            "time": get_unixtime_ms(),
        }
    except Exception as e:
        logger.error("Failed to create detected_attack_wave API event: %s", str(e))
        return None


def extract_request_if_possible(context):
    if not context:
        return None
    return {
        "ipAddress": getattr(context, "remote_address", None),
        "source": getattr(context, "source", None),
        "userAgent": context.get_user_agent(),
    }

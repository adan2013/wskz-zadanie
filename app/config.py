import os

OLLAMA = "http://ollama:11434"
MODELS = {"qwen": "qwen3:1.7b", "basal": "basal-2.0-mini:q8_0"}


def routing_mode() -> str:
    mode = os.getenv("ROUTING_MODE", "qwen")
    if mode not in MODELS:
        raise ValueError("ROUTING_MODE must be qwen or basal")
    return mode


def basal_threshold() -> float:
    try:
        value = float(os.getenv("BASAL_CONFIDENCE_THRESHOLD", "0.50"))
        if 0 <= value <= 1:
            return value
    except ValueError:
        pass
    raise ValueError("BASAL_CONFIDENCE_THRESHOLD must be a number from 0 to 1")

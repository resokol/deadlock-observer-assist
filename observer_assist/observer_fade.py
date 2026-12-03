"""One operator transition preference shared by local and OBS graphics."""

DEFAULT_FADE_MS = 200
MAX_FADE_MS = 1000


def valid_fade_ms(value):
    return type(value) is int and 0 <= value <= MAX_FADE_MS


def saved_fade_duration(settings):
    try:
        value = settings.value('observerFadeMs', DEFAULT_FADE_MS, type=int) if settings is not None else DEFAULT_FADE_MS
    except (TypeError, ValueError):
        return DEFAULT_FADE_MS
    return value if valid_fade_ms(value) else DEFAULT_FADE_MS


def observer_fade_ms(settings):
    if settings is not None and not settings.value('observerFadeEnabled', True, type=bool):
        return 0
    return saved_fade_duration(settings)

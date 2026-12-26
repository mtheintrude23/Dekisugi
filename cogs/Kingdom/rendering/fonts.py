from .assets import font

def get_font(size=18):
    """Return a cached font with a Unicode fallback for Vietnamese text."""
    return font(size)

import json
import math
from pathlib import Path

REQUIRED_KEYS = ["recipient_email", "default_location", "anthropic_api_key", "weatherkit"]
REQUIRED_WEATHERKIT_KEYS = ["team_id", "service_id", "key_id", "key_file"]

class ConfigError(Exception):
    pass

def load_config(path: str = None) -> dict:
    if path is None:
        path = Path.home() / ".niederdaily" / "config.json"
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"Config file not found: {p}")
    try:
        cfg = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise ConfigError(f"Invalid JSON in config: {e}")
    for key in REQUIRED_KEYS:
        if key not in cfg:
            raise ConfigError(f"Missing required config key: {key}")
        if cfg[key] == "FILL_IN":
            raise ConfigError(f"Config key not filled in: {key}")
    wk = cfg.get("weatherkit") or {}
    for sub in REQUIRED_WEATHERKIT_KEYS:
        if sub not in wk:
            raise ConfigError(f"Missing required weatherkit config key: {sub}")
        if not wk[sub] or wk[sub] == "FILL_IN":
            raise ConfigError(f"weatherkit config key not filled in: {sub}")
    min_miles = cfg.get("weather_travel_min_miles", 25)
    if (isinstance(min_miles, bool) or not isinstance(min_miles, (int, float))
            or not math.isfinite(min_miles) or min_miles < 0):
        raise ConfigError("weather_travel_min_miles must be a finite, non-negative number")
    feeds = cfg.get("news_feeds")
    if feeds is not None:
        if (not isinstance(feeds, list) or not feeds
                or not all(isinstance(f, dict) and isinstance(f.get("url"), str)
                           and f["url"].startswith("https://") for f in feeds)):
            raise ConfigError('news_feeds must be a non-empty list of {"name": ..., "url": "https://..."}')
    return cfg

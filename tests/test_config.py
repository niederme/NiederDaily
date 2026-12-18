import json
import pytest

from config import load_config, ConfigError

def test_load_valid_config(tmp_path):
    cfg = {
        "recipient_email": "me@example.com",
        "default_location": {"name": "Warwick, NY", "lat": 41.2512, "lon": -74.3607},
        "nyt_api_key": "abc123",
        "anthropic_api_key": "sk-ant-123",
        "weatherkit": {
            "team_id": "TEAMID1234",
            "service_id": "com.niederme.weatherkit",
            "key_id": "KEYID12345",
            "key_file": "/fake/path/AuthKey.p8",
        },
        "reminders_lists": []
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    result = load_config(str(p))
    assert result["recipient_email"] == "me@example.com"
    assert result["default_location"]["lat"] == 41.2512

def test_missing_required_key_raises(tmp_path):
    cfg = {"recipient_email": "me@example.com"}
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    with pytest.raises(ConfigError, match="default_location"):
        load_config(str(p))

def test_missing_file_raises():
    with pytest.raises(ConfigError, match="not found"):
        load_config("/nonexistent/path/config.json")


@pytest.mark.parametrize("radius", [-1, "25", True, None, float("inf"), float("nan")])
def test_invalid_weather_travel_radius_raises(tmp_path, radius):
    cfg = {
        "recipient_email": "me@example.com",
        "default_location": {"name": "Warwick, NY", "lat": 41.2512, "lon": -74.3607},
        "nyt_api_key": "abc123",
        "anthropic_api_key": "test-key",
        "weatherkit": {"team_id": "T", "service_id": "S", "key_id": "K", "key_file": "/fake/key.p8"},
        "weather_travel_min_miles": radius,
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))

    with pytest.raises(ConfigError, match="weather_travel_min_miles"):
        load_config(str(p))

def test_unfilled_placeholder_raises(tmp_path):
    cfg = {
        "recipient_email": "me@example.com",
        "default_location": {"name": "Warwick, NY", "lat": 41.2512, "lon": -74.3607},
        "anthropic_api_key": "FILL_IN",
        "reminders_lists": []
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    with pytest.raises(ConfigError, match="anthropic_api_key"):
        load_config(str(p))


def _base_cfg(**extra):
    cfg = {
        "recipient_email": "me@example.com",
        "default_location": {"name": "Warwick, NY", "lat": 41.2512, "lon": -74.3607},
        "anthropic_api_key": "test-key",
        "weatherkit": {"team_id": "T", "service_id": "S", "key_id": "K", "key_file": "/fake/key.p8"},
    }
    cfg.update(extra)
    return cfg


def test_nyt_api_key_is_no_longer_required(tmp_path):
    """The NYT API is gone; Top Stories reads public RSS feeds with no key."""
    p = tmp_path / "config.json"
    p.write_text(json.dumps(_base_cfg()))
    assert "nyt_api_key" not in load_config(str(p))


def test_custom_news_feeds_accepted(tmp_path):
    feeds = [{"name": "Example", "url": "https://example.com/rss"}]
    p = tmp_path / "config.json"
    p.write_text(json.dumps(_base_cfg(news_feeds=feeds)))
    assert load_config(str(p))["news_feeds"] == feeds


@pytest.mark.parametrize("feeds", [[], "https://example.com/rss", [{"name": "x"}],
                                   [{"url": "http://example.com/rss"}]])
def test_invalid_news_feeds_raise(tmp_path, feeds):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(_base_cfg(news_feeds=feeds)))
    with pytest.raises(ConfigError, match="news_feeds"):
        load_config(str(p))

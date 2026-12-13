"""Tests for configuration loading."""

import os
import tempfile
from pathlib import Path

import pytest

from clip_automation.config import Settings


def test_settings_from_yaml():
    """Test loading settings from YAML with env var expansion."""
    yaml_content = """
sources:
  twitch:
    enabled: true
    client_id: "${TWITCH_CLIENT_ID}"
    client_secret: "${TWITCH_CLIENT_SECRET}"
    streamers: ["test_streamer"]
    lookback_hours: 24
    min_viewers: 1000
  youtube:
    enabled: false
    api_key: ""
    channels: []
    lookback_hours: 48
    min_views: 10000
  kick:
    enabled: false
    streamers: []
    lookback_hours: 24

selection:
  methods:
    chat_peaks: true
    viewer_spikes: false
    keywords: true
    sentiment_shifts: false
  trigger_keywords: ["test", "clip"]
  min_duration_seconds: 15
  max_duration_seconds: 60
  target_duration_seconds: 30
  pre_buffer_seconds: 5
  post_buffer_seconds: 5
  min_engagement_score: 0.7
  max_clips_per_video: 5
  streamer_cooldown_hours: 4

processing:
  output:
    codec: "libx264"
    preset: "fast"
    crf: 22
    width: 1080
    height: 1920
    fps: 30
    audio_codec: "aac"
    audio_bitrate: "128k"
  branding:
    enabled: true
    watermark_path: "assets/watermark.png"
    watermark_position: "bottom-right"
    watermark_opacity: 0.8
    watermark_scale: 0.15
    show_streamer_name: true
    streamer_name_position: "top-center"
    streamer_name_font_size: 48
    streamer_name_color: "white"
    streamer_name_bg_color: "black@0.5"
    show_platform_logo: true
  captions:
    enabled: true
    model: "base"
    language: "en"
    font_size: 42
    font_color: "white"
    outline_color: "black"
    outline_width: 2
    position: "bottom-center"
    max_chars_per_line: 32

destinations:
  tiktok:
    enabled: false
    client_key: ""
    client_secret: ""
    access_token: ""
    schedule: "0 12 * * *"
    hashtags: []
    privacy_level: "PUBLIC"
    allow_comments: true
    allow_duet: true
    allow_stitch: true
  instagram:
    enabled: false
    app_id: ""
    app_secret: ""
    access_token: ""
    instagram_account_id: ""
    schedule: "0 14 * * *"
    hashtags: []
    caption_template: ""
  youtube_shorts:
    enabled: false
    api_key: ""
    client_id: ""
    client_secret: ""
    refresh_token: ""
    schedule: "0 16 * * *"
    hashtags: []
    title_template: ""
    privacy_status: "public"
    category_id: "20"

scheduler:
  check_interval_minutes: 30
  max_concurrent_jobs: 2
  retry_delay_minutes: 60
  max_retries: 3

storage:
  database_url: "sqlite:///data/clip_automation.db"
  local_storage_path: "data/videos"
  retention_days: 7

logging:
  level: "INFO"
  format: "json"
  file: "logs/clip_automation.log"
  max_size_mb: 100
  backup_count: 5
"""

    with tempfile.TemporaryDirectory() as tmpdir:
        config_path = Path(tmpdir) / "settings.yaml"
        config_path.write_text(yaml_content)

        # Set env vars
        os.environ["TWITCH_CLIENT_ID"] = "test_id"
        os.environ["TWITCH_CLIENT_SECRET"] = "test_secret"

        try:
            settings = Settings.from_yaml(config_path)

            assert settings.sources.twitch.enabled is True
            assert settings.sources.twitch.client_id == "test_id"
            assert settings.sources.twitch.client_secret == "test_secret"
            assert settings.sources.twitch.streamers == ["test_streamer"]
            assert settings.selection.trigger_keywords == ["test", "clip"]
            assert settings.processing.output.width == 1080
            assert settings.processing.output.height == 1920
        finally:
            del os.environ["TWITCH_CLIENT_ID"]
            del os.environ["TWITCH_CLIENT_SECRET"]


def test_settings_defaults():
    """Test default values are set correctly."""
    yaml_content = """
sources:
  twitch:
    enabled: false
  youtube:
    enabled: false
  kick:
    enabled: false
selection: {}
processing: {}
destinations: {}
scheduler: {}
storage: {}
logging: {}
"""

    with tempfile.TemporaryDirectory() as tmpdir:
        config_path = Path(tmpdir) / "settings.yaml"
        config_path.write_text(yaml_content)

        settings = Settings.from_yaml(config_path)

        # Check defaults
        assert settings.selection.min_duration_seconds == 15
        assert settings.selection.max_duration_seconds == 60
        assert settings.processing.output.codec == "libx264"
        assert settings.scheduler.check_interval_minutes == 30


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

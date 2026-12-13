"""Configuration management for Clip Automation."""

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TwitchSourceConfig(BaseModel):
    enabled: bool = True
    client_id: str = ""
    client_secret: str = ""
    streamers: list[str] = Field(default_factory=list)
    lookback_hours: int = 24
    min_viewers: int = 1000
    download_quality: str = "HD_720P"


class YouTubeSourceConfig(BaseModel):
    enabled: bool = True
    api_key: str = ""
    channels: list[str] = Field(default_factory=list)
    lookback_hours: int = 48
    min_views: int = 10000


class KickSourceConfig(BaseModel):
    enabled: bool = True
    streamers: list[str] = Field(default_factory=list)
    lookback_hours: int = 24


class SourcesConfig(BaseModel):
    twitch: TwitchSourceConfig = Field(default_factory=TwitchSourceConfig)
    youtube: YouTubeSourceConfig = Field(default_factory=YouTubeSourceConfig)
    kick: KickSourceConfig = Field(default_factory=KickSourceConfig)


class SelectionConfig(BaseModel):
    methods: dict[str, bool] = Field(default_factory=lambda: {
        "chat_peaks": True,
        "viewer_spikes": True,
        "keywords": True,
        "sentiment_shifts": True,
    })
    trigger_keywords: list[str] = Field(default_factory=list)
    min_duration_seconds: int = 15
    max_duration_seconds: int = 60
    target_duration_seconds: int = 30
    pre_buffer_seconds: int = 5
    post_buffer_seconds: int = 5
    min_engagement_score: float = 0.7
    max_clips_per_video: int = 5
    streamer_cooldown_hours: int = 4


class OutputVideoConfig(BaseModel):
    codec: str = "libx264"
    preset: str = "fast"
    crf: int = 22
    width: int = 1080
    height: int = 1920
    fps: int = 30
    audio_codec: str = "aac"
    audio_bitrate: str = "128k"


class BrandingConfig(BaseModel):
    enabled: bool = True
    watermark_path: str = "assets/watermark.png"
    watermark_position: str = "bottom-right"
    watermark_opacity: float = 0.8
    watermark_scale: float = 0.15
    show_streamer_name: bool = True
    streamer_name_position: str = "top-center"
    streamer_name_font_size: int = 48
    streamer_name_color: str = "white"
    streamer_name_bg_color: str = "black@0.5"
    show_platform_logo: bool = True


class CaptionsConfig(BaseModel):
    enabled: bool = True
    model: str = "base"
    language: str = "en"
    font_size: int = 42
    font_color: str = "white"
    outline_color: str = "black"
    outline_width: int = 2
    position: str = "bottom-center"
    max_chars_per_line: int = 32


class ProcessingConfig(BaseModel):
    output: OutputVideoConfig = Field(default_factory=OutputVideoConfig)
    branding: BrandingConfig = Field(default_factory=BrandingConfig)
    captions: CaptionsConfig = Field(default_factory=CaptionsConfig)


class TikTokDestinationConfig(BaseModel):
    enabled: bool = True
    client_key: str = ""
    client_secret: str = ""
    access_token: str = ""
    schedule: str = "0 12 * * *"
    hashtags: list[str] = Field(default_factory=list)
    privacy_level: str = "PUBLIC"
    allow_comments: bool = True
    allow_duet: bool = True
    allow_stitch: bool = True


class InstagramDestinationConfig(BaseModel):
    enabled: bool = True
    app_id: str = ""
    app_secret: str = ""
    access_token: str = ""
    instagram_account_id: str = ""
    schedule: str = "0 14 * * *"
    hashtags: list[str] = Field(default_factory=list)
    caption_template: str = ""


class YouTubeShortsDestinationConfig(BaseModel):
    enabled: bool = True
    api_key: str = ""
    client_id: str = ""
    client_secret: str = ""
    refresh_token: str = ""
    schedule: str = "0 16 * * *"
    hashtags: list[str] = Field(default_factory=list)
    title_template: str = ""
    privacy_status: str = "public"
    category_id: str = "20"


class DestinationsConfig(BaseModel):
    tiktok: TikTokDestinationConfig = Field(default_factory=TikTokDestinationConfig)
    instagram: InstagramDestinationConfig = Field(default_factory=InstagramDestinationConfig)
    youtube_shorts: YouTubeShortsDestinationConfig = Field(default_factory=YouTubeShortsDestinationConfig)


class SchedulerConfig(BaseModel):
    check_interval_minutes: int = 30
    max_concurrent_jobs: int = 2
    retry_delay_minutes: int = 60
    max_retries: int = 3


class StorageConfig(BaseModel):
    database_url: str = "sqlite:///data/clip_automation.db"
    local_storage_path: str = "data/videos"
    retention_days: int = 7


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: str = "json"
    file: str = "logs/clip_automation.log"
    max_size_mb: int = 100
    backup_count: int = 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        nested_model_default_partial_update=True,
    )

    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    selection: SelectionConfig = Field(default_factory=SelectionConfig)
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    destinations: DestinationsConfig = Field(default_factory=DestinationsConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "Settings":
        """Load settings from YAML file with environment variable expansion."""
        with open(path) as f:
            content = f.read()

        # Expand environment variables in the form ${VAR_NAME}
        import re
        def expand_env(match: re.Match) -> str:
            var_name = match.group(1)
            return os.environ.get(var_name, match.group(0))

        content = re.sub(r"\$\{([^}]+)\}", expand_env, content)
        data = yaml.safe_load(content)
        return cls(**data)


# Global settings instance
_settings: Settings | None = None


def get_settings() -> Settings:
    """Get global settings instance (lazy load)."""
    global _settings
    if _settings is None:
        config_path = Path(__file__).parent.parent.parent / "config" / "settings.yaml"
        _settings = Settings.from_yaml(config_path)
    return _settings


def reload_settings() -> Settings:
    """Force reload settings from file."""
    global _settings
    config_path = Path(__file__).parent.parent.parent / "config" / "settings.yaml"
    _settings = Settings.from_yaml(config_path)
    return _settings

"""Base classes for source platform adapters."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp

from clip_automation.models import SourcePlatform, SourceVideo, Streamer, VideoQuality


@dataclass
class VideoMetadata:
    """Raw video metadata from platform API."""
    external_id: str
    title: str
    description: str
    url: str
    thumbnail_url: str
    duration_seconds: int
    view_count: int
    peak_viewers: int = 0
    average_viewers: int = 0
    game_category: str = ""
    tags: list[str] = None
    started_at: datetime | None = None
    published_at: datetime | None = None
    streamer: Streamer | None = None
    raw_data: dict[str, Any] = None

    def __post_init__(self):
        if self.tags is None:
            self.tags = []
        if self.raw_data is None:
            self.raw_data = {}


class SourceAdapter(ABC):
    """Abstract base class for source platform adapters."""

    def __init__(self, config: dict[str, Any], session: aiohttp.ClientSession | None = None):
        self.config = config
        self._session = session
        self._own_session = session is None

    @property
    @abstractmethod
    def platform(self) -> SourcePlatform:
        """Platform identifier."""
        pass

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self):
        if self._own_session and self._session:
            await self._session.close()
            self._session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    @abstractmethod
    async def get_streamer(self, identifier: str) -> Streamer | None:
        """Get streamer info by login/username."""
        pass

    @abstractmethod
    async def get_recent_videos(
        self,
        streamer: Streamer,
        lookback_hours: int,
        min_viewers: int = 0
    ) -> list[VideoMetadata]:
        """Get recent videos for a streamer within lookback window."""
        pass

    @abstractmethod
    async def get_video_metadata(self, video_id: str) -> VideoMetadata | None:
        """Get detailed metadata for a specific video."""
        pass

    @abstractmethod
    async def download_video(
        self,
        video: VideoMetadata,
        output_path: Path,
        quality: VideoQuality = VideoQuality.SOURCE
    ) -> Path:
        """Download video to local path. Returns the downloaded file path."""
        pass

    def to_source_video(self, metadata: VideoMetadata, downloaded_path: Path | None = None) -> SourceVideo:
        """Convert VideoMetadata to SourceVideo model."""
        return SourceVideo(
            platform=self.platform,
            streamer=metadata.streamer,
            external_id=metadata.external_id,
            title=metadata.title,
            description=metadata.description,
            url=metadata.url,
            thumbnail_url=metadata.thumbnail_url,
            duration_seconds=metadata.duration_seconds,
            view_count=metadata.view_count,
            peak_viewers=metadata.peak_viewers,
            average_viewers=metadata.average_viewers,
            game_category=metadata.game_category,
            tags=metadata.tags or [],
            started_at=metadata.started_at,
            published_at=metadata.published_at,
            downloaded_path=downloaded_path,
            metadata=metadata.raw_data or {},
        )

"""Source platform adapters package."""

import aiohttp

from clip_automation.config import get_settings
from clip_automation.models import SourcePlatform
from clip_automation.sources.base import SourceAdapter, VideoMetadata
from clip_automation.sources.kick import KickAdapter
from clip_automation.sources.twitch import TwitchAdapter
from clip_automation.sources.youtube import YouTubeAdapter


class SourceManager:
    """Manages all source platform adapters."""

    def __init__(self, session: aiohttp.ClientSession | None = None):
        self.settings = get_settings()
        self._session = session
        self._adapters: dict[SourcePlatform, SourceAdapter] = {}

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self._session

    def get_adapter(self, platform: SourcePlatform) -> SourceAdapter | None:
        """Get or create adapter for platform."""
        if platform in self._adapters:
            return self._adapters[platform]

        config = getattr(self.settings.sources, platform.value, None)
        if not config or not config.enabled:
            return None

        adapter: SourceAdapter | None = None
        if platform == SourcePlatform.TWITCH:
            adapter = TwitchAdapter(config.model_dump(), self.session)
        elif platform == SourcePlatform.YOUTUBE:
            adapter = YouTubeAdapter(config.model_dump(), self.session)
        elif platform == SourcePlatform.KICK:
            adapter = KickAdapter(config.model_dump(), self.session)

        if adapter:
            self._adapters[platform] = adapter
        return adapter

    def get_enabled_adapters(self) -> list[SourceAdapter]:
        """Get all enabled adapters."""
        adapters = []
        for platform in SourcePlatform:
            adapter = self.get_adapter(platform)
            if adapter:
                adapters.append(adapter)
        return adapters

    async def close(self):
        """Close all adapters and session."""
        for adapter in self._adapters.values():
            await adapter.close()
        self._adapters.clear()
        if self._session:
            await self._session.close()
            self._session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()


__all__ = [
    "SourceAdapter",
    "VideoMetadata",
    "TwitchAdapter",
    "YouTubeAdapter",
    "KickAdapter",
    "SourceManager",
]

"""Destination platform posters package."""

from clip_automation.config import get_settings
from clip_automation.destinations.base import DestinationPoster, PostConfig
from clip_automation.destinations.instagram import InstagramPoster
from clip_automation.destinations.tiktok import TikTokPoster
from clip_automation.destinations.youtube import YouTubeShortsPoster
from clip_automation.models import DestinationPlatform


class DestinationManager:
    """Manages all destination platform posters."""

    def __init__(self):
        self.settings = get_settings()
        self._posters: dict[DestinationPlatform, DestinationPoster] = {}

    def get_poster(self, platform: DestinationPlatform) -> DestinationPoster | None:
        """Get or create poster for platform."""
        if platform in self._posters:
            return self._posters[platform]

        config = getattr(self.settings.destinations, platform.value, None)
        if not config or not config.enabled:
            return None

        poster: DestinationPoster | None = None
        if platform == DestinationPlatform.TIKTOK:
            poster = TikTokPoster(config.model_dump())
        elif platform == DestinationPlatform.INSTAGRAM:
            poster = InstagramPoster(config.model_dump())
        elif platform == DestinationPlatform.YOUTUBE_SHORTS:
            poster = YouTubeShortsPoster(config.model_dump())

        if poster:
            self._posters[platform] = poster
        return poster

    def get_enabled_posters(self) -> list[DestinationPoster]:
        """Get all enabled posters."""
        posters = []
        for platform in DestinationPlatform:
            poster = self.get_poster(platform)
            if poster:
                posters.append(poster)
        return posters

    async def validate_all(self) -> dict[DestinationPlatform, bool]:
        """Validate credentials for all enabled platforms."""
        results = {}
        for platform in DestinationPlatform:
            poster = self.get_poster(platform)
            if poster:
                try:
                    results[platform] = await poster.validate_credentials()
                except Exception:
                    results[platform] = False
        return results


__all__ = [
    "DestinationPoster",
    "PostConfig",
    "TikTokPoster",
    "InstagramPoster",
    "YouTubeShortsPoster",
    "DestinationManager",
]

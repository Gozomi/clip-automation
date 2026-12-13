"""Kick source adapter using unofficial API endpoints."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import yt_dlp

from clip_automation.models import SourcePlatform, Streamer, VideoQuality
from clip_automation.sources.base import SourceAdapter, VideoMetadata


class KickAdapter(SourceAdapter):
    """Kick.com adapter using unofficial endpoints.

    Note: Kick doesn't have an official public API. This uses reverse-engineered
    endpoints which may break without notice.
    """

    BASE_URL = "https://kick.com/api/v2"
    PUBLIC_API = "https://kick.com/api/v1"

    def __init__(self, config: dict[str, Any], session: aiohttp.ClientSession | None = None):
        super().__init__(config, session)

    @property
    def platform(self) -> SourcePlatform:
        return SourcePlatform.KICK

    async def get_streamer(self, identifier: str) -> Streamer | None:
        """Get Kick channel by slug."""
        async with self.session.get(
            f"{self.PUBLIC_API}/channels/{identifier}"
        ) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
            channel = data.get("channel", data)
            return Streamer(
                platform=SourcePlatform.KICK,
                identifier=channel.get("slug", identifier),
                display_name=channel.get("user", {}).get("username", channel.get("slug", identifier)),
                avatar_url=channel.get("user", {}).get("profile_pic"),
                profile_url=f"https://kick.com/{channel.get('slug', identifier)}",
                metadata={
                    "channel_id": channel.get("id"),
                    "followers": channel.get("followers_count"),
                },
            )

    async def get_recent_videos(
        self,
        streamer: Streamer,
        lookback_hours: int,
        min_viewers: int = 0
    ) -> list[VideoMetadata]:
        """Get recent VODs for a Kick channel."""
        channel_id = streamer.metadata.get("channel_id")
        if not channel_id:
            return []

        cutoff = datetime.now(UTC) - timedelta(hours=lookback_hours)
        all_videos = []
        page = 1

        while True:
            async with self.session.get(
                f"{self.PUBLIC_API}/channels/{channel_id}/videos",
                params={"page": page, "per_page": 50}
            ) as resp:
                if resp.status != 200:
                    break
                data = await resp.json()

            videos = data.get("data", [])
            if not videos:
                break

            for v in videos:
                created_at = datetime.fromisoformat(v["created_at"].replace("Z", "+00:00"))
                if created_at < cutoff:
                    return all_videos

                view_count = v.get("views_count", 0)
                if view_count < min_viewers:
                    continue

                all_videos.append(VideoMetadata(
                    external_id=str(v["id"]),
                    title=v.get("title", "Kick VOD"),
                    description=v.get("description", ""),
                    url=f"https://kick.com/video/{v['id']}",
                    thumbnail_url=v.get("thumbnail", {}).get("url", ""),
                    duration_seconds=v.get("duration", 0),
                    view_count=view_count,
                    peak_viewers=v.get("peak_viewers", 0),
                    average_viewers=0,
                    game_category=v.get("category", {}).get("name", ""),
                    tags=[],
                    started_at=created_at,
                    published_at=created_at,
                    streamer=streamer,
                    raw_data=v,
                ))

            # Check if there are more pages
            if page >= data.get("last_page", 1):
                break
            page += 1

        return all_videos

    async def get_video_metadata(self, video_id: str) -> VideoMetadata | None:
        """Get detailed metadata for a specific video."""
        # Kick doesn't have a direct video-by-id endpoint easily accessible
        # This would require searching through channel videos
        return None

    async def download_video(
        self,
        video: VideoMetadata,
        output_path: Path,
        quality: VideoQuality = VideoQuality.SOURCE
    ) -> Path:
        """Download Kick VOD using yt-dlp."""
        output_path.parent.mkdir(parents=True, exist_ok=True)

        format_map = {
            VideoQuality.SOURCE: "best",
            VideoQuality.HD_1080P: "best[height<=1080]",
            VideoQuality.HD_720P: "best[height<=720]",
            VideoQuality.SD_480P: "best[height<=480]",
        }

        ydl_opts = {
            "format": format_map.get(quality, "best"),
            "outtmpl": str(output_path),
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "retries": 3,
            "fragment_retries": 3,
            "skip_unavailable_fragments": True,
        }

        def download():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video.url])

        await asyncio.to_thread(download)

        if not output_path.exists():
            raise FileNotFoundError(f"Download failed: {output_path}")

        return output_path

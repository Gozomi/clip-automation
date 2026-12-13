"""Twitch source adapter using Helix API."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import yt_dlp

from clip_automation.models import SourcePlatform, Streamer, VideoQuality
from clip_automation.sources.base import SourceAdapter, VideoMetadata


class TwitchAdapter(SourceAdapter):
    """Twitch API adapter for fetching VODs and clips."""

    BASE_URL = "https://api.twitch.tv/helix"
    AUTH_URL = "https://id.twitch.tv/oauth2/token"

    def __init__(self, config: dict[str, Any], session: aiohttp.ClientSession | None = None):
        super().__init__(config, session)
        self.client_id = config.get("client_id", "")
        self.client_secret = config.get("client_secret", "")
        self._access_token: str | None = None
        self._token_expires: datetime | None = None

    @property
    def platform(self) -> SourcePlatform:
        return SourcePlatform.TWITCH

    async def _get_access_token(self) -> str:
        """Get or refresh OAuth access token."""
        if self._access_token and self._token_expires and datetime.now(UTC) < self._token_expires:
            return self._access_token

        async with self.session.post(
            self.AUTH_URL,
            params={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
            }
        ) as resp:
            data = await resp.json()
            self._access_token = data["access_token"]
            # Token expires in ~60 days, refresh 5 min early
            self._token_expires = datetime.now(UTC) + timedelta(seconds=data["expires_in"] - 300)
            return self._access_token

    def _headers(self) -> dict[str, str]:
        return {
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self._access_token}",
        }

    async def get_streamer(self, identifier: str) -> Streamer | None:
        """Get Twitch user by login name."""
        token = await self._get_access_token()
        async with self.session.get(
            f"{self.BASE_URL}/users",
            headers=self._headers(),
            params={"login": identifier}
        ) as resp:
            data = await resp.json()
            if not data.get("data"):
                return None
            user = data["data"][0]
            return Streamer(
                platform=SourcePlatform.TWITCH,
                identifier=user["login"],
                display_name=user["display_name"],
                avatar_url=user.get("profile_image_url"),
                profile_url=f"https://twitch.tv/{user['login']}",
                metadata={"twitch_id": user["id"]},
            )

    async def get_recent_videos(
        self,
        streamer: Streamer,
        lookback_hours: int,
        min_viewers: int = 0
    ) -> list[VideoMetadata]:
        """Get recent VODs for a streamer."""
        token = await self._get_access_token()
        twitch_id = streamer.metadata.get("twitch_id")
        if not twitch_id:
            # Fetch user ID if not in metadata
            user = await self.get_streamer(streamer.identifier)
            if user:
                twitch_id = user.metadata.get("twitch_id")
            if not twitch_id:
                return []

        cutoff = datetime.now(UTC) - timedelta(hours=lookback_hours)

        all_videos = []
        cursor = None
        while True:
            params = {
                "user_id": twitch_id,
                "type": "archive",  # VODs
                "first": 100,
            }
            if cursor:
                params["after"] = cursor

            async with self.session.get(
                f"{self.BASE_URL}/videos",
                headers=self._headers(),
                params=params
            ) as resp:
                data = await resp.json()

            videos = data.get("data", [])
            for v in videos:
                started_at = datetime.fromisoformat(v["created_at"].replace("Z", "+00:00"))
                if started_at < cutoff:
                    return all_videos  # Reached cutoff, stop pagination

                if v.get("view_count", 0) < min_viewers:
                    continue

                all_videos.append(VideoMetadata(
                    external_id=v["id"],
                    title=v["title"],
                    description=v.get("description", ""),
                    url=f"https://twitch.tv/videos/{v['id']}",
                    thumbnail_url=v.get("thumbnail_url", "").replace("%{width}", "1280").replace("%{height}", "720"),
                    duration_seconds=self._parse_duration(v["duration"]),
                    view_count=v.get("view_count", 0),
                    game_category=v.get("game_name", ""),
                    tags=v.get("tag_ids", []),
                    started_at=started_at,
                    published_at=started_at,
                    streamer=streamer,
                    raw_data=v,
                ))

            cursor = data.get("pagination", {}).get("cursor")
            if not cursor:
                break

        return all_videos

    async def get_video_metadata(self, video_id: str) -> VideoMetadata | None:
        """Get detailed metadata for a specific VOD."""
        token = await self._get_access_token()
        async with self.session.get(
            f"{self.BASE_URL}/videos",
            headers=self._headers(),
            params={"id": video_id}
        ) as resp:
            data = await resp.json()
            if not data.get("data"):
                return None

        v = data["data"][0]
        # Get streamer info
        streamer = await self.get_streamer_by_id(v["user_id"])

        return VideoMetadata(
            external_id=v["id"],
            title=v["title"],
            description=v.get("description", ""),
            url=f"https://twitch.tv/videos/{v['id']}",
            thumbnail_url=v.get("thumbnail_url", "").replace("%{width}", "1280").replace("%{height}", "720"),
            duration_seconds=self._parse_duration(v["duration"]),
            view_count=v.get("view_count", 0),
            game_category=v.get("game_name", ""),
            tags=v.get("tag_ids", []),
            started_at=datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")),
            published_at=datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")),
            streamer=streamer,
            raw_data=v,
        )

    async def get_streamer_by_id(self, user_id: str) -> Streamer | None:
        """Get streamer by Twitch user ID."""
        token = await self._get_access_token()
        async with self.session.get(
            f"{self.BASE_URL}/users",
            headers=self._headers(),
            params={"id": user_id}
        ) as resp:
            data = await resp.json()
            if not data.get("data"):
                return None
            user = data["data"][0]
            return Streamer(
                platform=SourcePlatform.TWITCH,
                identifier=user["login"],
                display_name=user["display_name"],
                avatar_url=user.get("profile_image_url"),
                profile_url=f"https://twitch.tv/{user['login']}",
                metadata={"twitch_id": user["id"]},
            )

    async def download_video(
        self,
        video: VideoMetadata,
        output_path: Path,
        quality: VideoQuality = VideoQuality.SOURCE
    ) -> Path:
        """Download Twitch VOD using yt-dlp."""
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Quality format selection - use explicit format selectors for HLS
        # Twitch HLS formats use specific format IDs like "1080p60", "720p60", "480p", etc.
        format_map = {
            VideoQuality.SOURCE: "1080p60/best",
            VideoQuality.HD_1080P: "1080p60/bestvideo[height<=1080]+bestaudio/best[height<=1080]",
            VideoQuality.HD_720P: "720p60/bestvideo[height<=720][vcodec^=avc]+bestaudio/best[height<=720]",
            VideoQuality.SD_480P: "480p/bestvideo[height<=480][vcodec^=avc]+bestaudio/best[height<=480]",
        }

        # Add max filesize limit (2GB)
        selected_format = format_map.get(quality, "720p60")
        ydl_opts = {
            "format": selected_format,
            "outtmpl": str(output_path),
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "retries": 3,
            "fragment_retries": 3,
            "skip_unavailable_fragments": True,
            "max_filesize": 2 * 1024 * 1024 * 1024,  # 2GB max
        }

        def download():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video.url])

        # Run in thread pool to avoid blocking
        await asyncio.to_thread(download)

        if not output_path.exists():
            raise FileNotFoundError(f"Download failed: {output_path}")

        return output_path

    def _parse_duration(self, duration: str) -> int:
        """Parse Twitch duration format (e.g., '1h30m45s') to seconds."""
        pattern = r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?"
        match = re.match(pattern, duration)
        if not match:
            return 0
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        seconds = int(match.group(3) or 0)
        return hours * 3600 + minutes * 60 + seconds

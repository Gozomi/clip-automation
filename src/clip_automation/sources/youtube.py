"""YouTube source adapter using Data API v3."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import yt_dlp

from clip_automation.models import SourcePlatform, Streamer, VideoQuality
from clip_automation.sources.base import SourceAdapter, VideoMetadata


class YouTubeAdapter(SourceAdapter):
    """YouTube Data API v3 adapter."""

    BASE_URL = "https://www.googleapis.com/youtube/v3"

    def __init__(self, config: dict[str, Any], session: aiohttp.ClientSession | None = None):
        super().__init__(config, session)
        self.api_key = config.get("api_key", "")

    @property
    def platform(self) -> SourcePlatform:
        return SourcePlatform.YOUTUBE

    async def get_streamer(self, identifier: str) -> Streamer | None:
        """Get YouTube channel by handle or ID."""
        # Try as handle first (@name)
        if identifier.startswith("@"):
            identifier = identifier[1:]

        async with self.session.get(
            f"{self.BASE_URL}/channels",
            params={
                "part": "snippet,contentDetails,statistics",
                "forHandle": identifier,
                "key": self.api_key,
            }
        ) as resp:
            data = await resp.json()
            if data.get("items"):
                return self._parse_channel(data["items"][0])

        # Try as channel ID
        async with self.session.get(
            f"{self.BASE_URL}/channels",
            params={
                "part": "snippet,contentDetails,statistics",
                "id": identifier,
                "key": self.api_key,
            }
        ) as resp:
            data = await resp.json()
            if data.get("items"):
                return self._parse_channel(data["items"][0])

        return None

    def _parse_channel(self, data: dict) -> Streamer:
        snippet = data["snippet"]
        return Streamer(
            platform=SourcePlatform.YOUTUBE,
            identifier=data["id"],
            display_name=snippet["title"],
            avatar_url=snippet.get("thumbnails", {}).get("high", {}).get("url"),
            profile_url=f"https://youtube.com/channel/{data['id']}",
            metadata={
                "custom_url": snippet.get("customUrl"),
                "published_at": snippet.get("publishedAt"),
                "country": snippet.get("country"),
            },
        )

    async def get_recent_videos(
        self,
        streamer: Streamer,
        lookback_hours: int,
        min_viewers: int = 0  # min_views for YouTube
    ) -> list[VideoMetadata]:
        """Get recent uploads/livestreams for a channel."""
        channel_id = streamer.identifier
        cutoff = datetime.now(UTC) - timedelta(hours=lookback_hours)

        # Get uploads playlist ID
        async with self.session.get(
            f"{self.BASE_URL}/channels",
            params={
                "part": "contentDetails",
                "id": channel_id,
                "key": self.api_key,
            }
        ) as resp:
            data = await resp.json()
            if not data.get("items"):
                return []
            uploads_playlist = data["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

        all_videos = []
        next_page_token = None

        while True:
            params = {
                "part": "snippet,contentDetails",
                "playlistId": uploads_playlist,
                "maxResults": 50,
                "key": self.api_key,
            }
            if next_page_token:
                params["pageToken"] = next_page_token

            async with self.session.get(
                f"{self.BASE_URL}/playlistItems",
                params=params
            ) as resp:
                data = await resp.json()

            video_ids = [item["contentDetails"]["videoId"] for item in data.get("items", [])]
            if not video_ids:
                break

            # Get video details in batch
            videos = await self._get_videos_batch(video_ids)
            for v in videos:
                published_at = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
                if published_at < cutoff:
                    return all_videos

                view_count = int(v.get("statistics", {}).get("viewCount", 0))
                if view_count < min_viewers:
                    continue

                all_videos.append(VideoMetadata(
                    external_id=v["id"],
                    title=v["snippet"]["title"],
                    description=v["snippet"].get("description", ""),
                    url=f"https://youtube.com/watch?v={v['id']}",
                    thumbnail_url=v["snippet"]["thumbnails"].get("maxres", v["snippet"]["thumbnails"].get("high", {})).get("url", ""),
                    duration_seconds=self._parse_duration(v["contentDetails"]["duration"]),
                    view_count=view_count,
                    game_category="",  # Would need game categorization
                    tags=v["snippet"].get("tags", []),
                    started_at=published_at,
                    published_at=published_at,
                    streamer=streamer,
                    raw_data=v,
                ))

            next_page_token = data.get("nextPageToken")
            if not next_page_token:
                break

        return all_videos

    async def _get_videos_batch(self, video_ids: list[str]) -> list[dict]:
        """Get video details for multiple IDs."""
        all_videos = []
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i:i+50]
            async with self.session.get(
                f"{self.BASE_URL}/videos",
                params={
                    "part": "snippet,contentDetails,statistics",
                    "id": ",".join(batch),
                    "key": self.api_key,
                }
            ) as resp:
                data = await resp.json()
                all_videos.extend(data.get("items", []))
        return all_videos

    async def get_video_metadata(self, video_id: str) -> VideoMetadata | None:
        """Get detailed metadata for a specific video."""
        videos = await self._get_videos_batch([video_id])
        if not videos:
            return None
        v = videos[0]

        # Get channel info
        channel_id = v["snippet"]["channelId"]
        streamer = await self.get_streamer(channel_id)

        return VideoMetadata(
            external_id=v["id"],
            title=v["snippet"]["title"],
            description=v["snippet"].get("description", ""),
            url=f"https://youtube.com/watch?v={v['id']}",
            thumbnail_url=v["snippet"]["thumbnails"].get("maxres", v["snippet"]["thumbnails"].get("high", {})).get("url", ""),
            duration_seconds=self._parse_duration(v["contentDetails"]["duration"]),
            view_count=int(v.get("statistics", {}).get("viewCount", 0)),
            game_category="",
            tags=v["snippet"].get("tags", []),
            started_at=datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")),
            published_at=datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")),
            streamer=streamer,
            raw_data=v,
        )

    async def download_video(
        self,
        video: VideoMetadata,
        output_path: Path,
        quality: VideoQuality = VideoQuality.SOURCE
    ) -> Path:
        """Download YouTube video using yt-dlp."""
        output_path.parent.mkdir(parents=True, exist_ok=True)

        format_map = {
            VideoQuality.SOURCE: "bestvideo+bestaudio/best",
            VideoQuality.HD_1080P: "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
            VideoQuality.HD_720P: "bestvideo[height<=720]+bestaudio/best[height<=720]",
            VideoQuality.SD_480P: "bestvideo[height<=480]+bestaudio/best[height<=480]",
        }

        ydl_opts = {
            "format": format_map.get(quality, "bestvideo+bestaudio/best"),
            "outtmpl": str(output_path),
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "retries": 3,
            "fragment_retries": 3,
            "skip_unavailable_fragments": True,
            "merge_output_format": "mp4",
        }

        def download():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video.url])

        await asyncio.to_thread(download)

        if not output_path.exists():
            raise FileNotFoundError(f"Download failed: {output_path}")

        return output_path

    def _parse_duration(self, duration: str) -> int:
        """Parse ISO 8601 duration (PT1H30M45S) to seconds."""
        import re
        pattern = r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?"
        match = re.match(pattern, duration)
        if not match:
            return 0
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        seconds = int(match.group(3) or 0)
        return hours * 3600 + minutes * 60 + seconds

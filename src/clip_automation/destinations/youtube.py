"""YouTube Shorts poster using YouTube Data API v3."""

from typing import Any

import aiohttp

from clip_automation.destinations.base import DestinationPoster, PostConfig
from clip_automation.models import DestinationPlatform, PostResult, ProcessedClip


class YouTubeShortsPoster(DestinationPoster):
    """Post clips to YouTube Shorts."""

    BASE_URL = "https://www.googleapis.com/upload/youtube/v3"
    API_URL = "https://www.googleapis.com/youtube/v3"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.api_key = config.get("api_key", "")
        self.client_id = config.get("client_id", "")
        self.client_secret = config.get("client_secret", "")
        self.refresh_token = config.get("refresh_token", "")
        self.access_token: str | None = None
        self.title_template = config.get("title_template", "")
        self.privacy_status = config.get("privacy_status", "public")
        self.category_id = config.get("category_id", "20")  # Gaming

    @property
    def platform(self) -> DestinationPlatform:
        return DestinationPlatform.YOUTUBE_SHORTS

    async def validate_credentials(self) -> bool:
        """Verify we can get a valid access token."""
        token = await self._get_access_token()
        return bool(token)

    async def _get_access_token(self) -> str | None:
        """Get access token, refreshing if needed."""
        if self.access_token:
            return self.access_token

        if not self.refresh_token:
            return None

        async with aiohttp.ClientSession() as session, session.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            }
        ) as resp:
            data = await resp.json()
            if resp.status == 200:
                self.access_token = data["access_token"]
                return self.access_token
        return None

    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Upload video as YouTube Short."""
        access_token = await self._get_access_token()
        if not access_token:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to get access token",
            )

        # Build title and description
        title = self._build_title(config)
        description = self._build_description(config)

        # Upload video
        video_id = await self._upload_video(clip, title, description, access_token)
        if not video_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Video upload failed",
            )

        # Set as Short (add #Shorts tag if not present, ensure vertical)
        # YouTube auto-detects Shorts from vertical format (<= 60s, 9:16)
        await self._set_video_metadata(video_id, title, description, access_token)

        return PostResult(
            clip_id=clip.clip_candidate_id,
            platform=self.platform,
            success=True,
            external_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
        )

    async def _upload_video(
        self,
        clip: ProcessedClip,
        title: str,
        description: str,
        access_token: str
    ) -> str | None:
        """Upload video using resumable upload."""
        # Start resumable upload session
        async with aiohttp.ClientSession() as session, session.post(
            f"{self.BASE_URL}/videos",
            params={
                "part": "snippet,status",
                "uploadType": "resumable",
            },
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(clip.file_size_bytes),
            },
            json={
                "snippet": {
                    "title": title,
                    "description": description,
                    "categoryId": self.category_id,
                    "tags": config.hashtags,
                },
                "status": {
                    "privacyStatus": self.privacy_status,
                    "selfDeclaredMadeForKids": False,
                },
            }
        ) as resp:
            if resp.status != 200:
                return None
            upload_url = resp.headers.get("Location")
            if not upload_url:
                return None

        # Upload video file
        async with aiohttp.ClientSession() as session:
            with open(clip.file_path, "rb") as f:
                async with session.put(
                    upload_url,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Length": str(clip.file_size_bytes),
                    },
                    data=f
                ) as resp:
                    if resp.status not in (200, 201):
                        return None
                    data = await resp.json()
                    return data.get("id")

    async def _set_video_metadata(
        self,
        video_id: str,
        title: str,
        description: str,
        access_token: str
    ):
        """Update video metadata after upload."""
        async with aiohttp.ClientSession() as session:
            await session.put(
                f"{self.API_URL}/videos",
                params={"part": "snippet,status", "key": self.api_key},
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                json={
                    "id": video_id,
                    "snippet": {
                        "title": title,
                        "description": description,
                        "categoryId": self.category_id,
                    },
                    "status": {
                        "privacyStatus": self.privacy_status,
                    },
                }
            )

    def _build_title(self, config: PostConfig) -> str:
        """Build title from template."""
        if self.title_template:
            return self.title_template.format(
                title=config.title,
                streamer=config.metadata.get("streamer", ""),
                game=config.metadata.get("game", ""),
            )[:100]  # YouTube title limit

        # Default: clip title + #shorts
        title = config.title or "Stream Clip"
        if "#shorts" not in title.lower():
            title += " #shorts"
        return title[:100]

    def _build_description(self, config: PostConfig) -> str:
        """Build description with hashtags."""
        parts = []
        if config.description:
            parts.append(config.description)
        if config.hashtags:
            parts.append(" ".join(config.hashtags))
        # Add source credit
        streamer = config.metadata.get("streamer")
        if streamer:
            parts.append(f"\nClip from: {streamer}")
        return "\n\n".join(parts)[:5000]  # YouTube description limit


class YouTubeShortsPosterSimple(DestinationPoster):
    """Simplified YouTube Shorts poster using youtube-upload or direct API."""

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.api_key = config.get("api_key", "")

    @property
    def platform(self) -> DestinationPlatform:
        return DestinationPlatform.YOUTUBE_SHORTS

    async def validate_credentials(self) -> bool:
        return bool(self.api_key)

    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Use youtube-upload CLI tool or API."""
        # This would use the youtube-upload Python package
        # or the google-api-python-client
        pass

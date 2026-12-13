"""TikTok poster using TikTok Content Posting API."""

from typing import Any

import aiohttp

from clip_automation.destinations.base import DestinationPoster, PostConfig
from clip_automation.models import DestinationPlatform, PostResult, ProcessedClip


class TikTokPoster(DestinationPoster):
    """Post clips to TikTok."""

    BASE_URL = "https://open.tiktokapis.com/v2"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.client_key = config.get("client_key", "")
        self.client_secret = config.get("client_secret", "")
        self.access_token = config.get("access_token", "")
        self.privacy_level = config.get("privacy_level", "PUBLIC")
        self.allow_comments = config.get("allow_comments", True)
        self.allow_duet = config.get("allow_duet", True)
        self.allow_stitch = config.get("allow_stitch", True)

    @property
    def platform(self) -> DestinationPlatform:
        return DestinationPlatform.TIKTOK

    async def validate_credentials(self) -> bool:
        """Verify access token is valid."""
        if not self.access_token:
            return False

        async with aiohttp.ClientSession() as session, session.get(
            f"{self.BASE_URL}/user/info/",
            headers={"Authorization": f"Bearer {self.access_token}"}
        ) as resp:
            return resp.status == 200

    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Post video to TikTok using the Content Posting API."""
        if not self.access_token:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="No access token configured",
            )

        # Step 1: Initialize upload
        video_id = await self._initialize_upload(clip)
        if not video_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to initialize upload",
            )

        # Step 2: Upload video in chunks
        success = await self._upload_video(clip, video_id)
        if not success:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to upload video",
            )

        # Step 3: Create post
        post_id = await self._create_post(video_id, config)
        if not post_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to create post",
            )

        return PostResult(
            clip_id=clip.clip_candidate_id,
            platform=self.platform,
            success=True,
            external_id=post_id,
            url=f"https://www.tiktok.com/@user/video/{post_id}",
            metadata={"video_id": video_id},
        )

    async def _initialize_upload(self, clip: ProcessedClip) -> str | None:
        """Initialize video upload, get upload URL."""
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.BASE_URL}/post/publish/video/init/",
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": "application/json",
                },
                json={
                    "post_info": {
                        "title": config.title[:150],  # TikTok title limit
                        "privacy_level": self.privacy_level,
                        "disable_comment": not self.allow_comments,
                        "disable_duet": not self.allow_duet,
                        "disable_stitch": not self.allow_stitch,
                    },
                    "source_info": {
                        "source": "FILE_UPLOAD",
                        "video_size": clip.file_size_bytes,
                        "chunk_size": 10 * 1024 * 1024,  # 10MB chunks
                        "total_chunk_count": (clip.file_size_bytes + 10 * 1024 * 1024 - 1) // (10 * 1024 * 1024),
                    },
                }
            ) as resp:
                data = await resp.json()
                if resp.status != 200 or data.get("error", {}).get("code") != "ok":
                    return None
                return data["data"]["video_id"]

    async def _upload_video(self, clip: ProcessedClip, video_id: str) -> bool:
        """Upload video file in chunks."""
        chunk_size = 10 * 1024 * 1024  # 10MB
        file_size = clip.file_size_bytes
        total_chunks = (file_size + chunk_size - 1) // chunk_size

        async with aiohttp.ClientSession() as session:
            with open(clip.file_path, "rb") as f:
                for chunk_index in range(total_chunks):
                    chunk_data = f.read(chunk_size)
                    if not chunk_data:
                        break

                    async with session.put(
                        f"{self.BASE_URL}/post/publish/video/upload/",
                        headers={
                            "Authorization": f"Bearer {self.access_token}",
                            "Content-Type": "video/mp4",
                            "Content-Range": f"bytes {chunk_index * chunk_size}-{min((chunk_index + 1) * chunk_size, file_size) - 1}/{file_size}",
                        },
                        data=chunk_data,
                        params={"video_id": video_id},
                    ) as resp:
                        if resp.status != 200:
                            return False

        return True

    async def _create_post(self, video_id: str, config: PostConfig) -> str | None:
        """Create the actual post from uploaded video."""
        # Build caption with hashtags
        hashtags_str = " ".join(config.hashtags)
        caption = f"{config.description}\n\n{hashtags_str}" if config.description else hashtags_str
        caption = caption[:2200]  # TikTok caption limit

        async with aiohttp.ClientSession() as session, session.post(
            f"{self.BASE_URL}/post/publish/",
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/json",
            },
            json={
                "video_id": video_id,
                "post_info": {
                    "title": config.title[:150],
                    "description": caption,
                },
            }
        ) as resp:
            data = await resp.json()
            if resp.status != 200 or data.get("error", {}).get("code") != "ok":
                return None
            return data["data"]["post_id"]


# For personal accounts, use the simpler Video Posting API
class TikTokPersonalPoster(DestinationPoster):
    """Post to TikTok using personal account API (simpler, but requires different auth)."""

    BASE_URL = "https://open-api.tiktok.com"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.access_token = config.get("access_token", "")

    @property
    def platform(self) -> DestinationPlatform:
        return DestinationPlatform.TIKTOK

    async def validate_credentials(self) -> bool:
        return bool(self.access_token)

    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Post using personal account video posting API."""
        # This uses the /v2/video/upload/ and /v2/video/publish/ endpoints
        # Requires user access token with video.upload and video.publish scopes
        pass

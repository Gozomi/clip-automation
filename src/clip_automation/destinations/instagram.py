"""Instagram Reels poster using Meta Graph API."""

import asyncio
from pathlib import Path
from typing import Any

import aiohttp

from clip_automation.destinations.base import DestinationPoster, PostConfig
from clip_automation.models import DestinationPlatform, PostResult, ProcessedClip


class InstagramPoster(DestinationPoster):
    """Post clips to Instagram Reels via Meta Graph API."""

    BASE_URL = "https://graph.facebook.com/v20.0"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.app_id = config.get("app_id", "")
        self.app_secret = config.get("app_secret", "")
        self.access_token = config.get("access_token", "")
        self.instagram_account_id = config.get("instagram_account_id", "")
        self.caption_template = config.get("caption_template", "")

    @property
    def platform(self) -> DestinationPlatform:
        return DestinationPlatform.INSTAGRAM

    async def validate_credentials(self) -> bool:
        """Verify access token and account access."""
        if not self.access_token or not self.instagram_account_id:
            return False

        async with aiohttp.ClientSession() as session, session.get(
            f"{self.BASE_URL}/{self.instagram_account_id}",
            params={"fields": "id,username", "access_token": self.access_token}
        ) as resp:
            return resp.status == 200

    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Post video as Instagram Reel."""
        if not self.access_token or not self.instagram_account_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Missing credentials",
            )

        # Get video path from metadata
        video_path = Path(config.metadata.get("video_path", ""))
        if not video_path.exists():
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message=f"Video file not found: {video_path}",
            )

        # Step 1: Upload video using resumable upload
        container_id = await self._upload_video(video_path, config)
        if not container_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to upload video",
            )

        # Step 2: Wait for processing
        ready = await self._wait_for_processing(container_id)
        if not ready:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Media processing failed or timed out",
            )

        # Step 3: Publish
        media_id = await self._publish_media(container_id)
        if not media_id:
            return PostResult(
                clip_id=clip.clip_candidate_id,
                platform=self.platform,
                success=False,
                error_message="Failed to publish media",
            )

        return PostResult(
            clip_id=clip.clip_candidate_id,
            platform=self.platform,
            success=True,
            external_id=media_id,
            url=f"https://www.instagram.com/reel/{media_id}/",
        )

    async def _upload_video(self, video_path: Path, config: PostConfig) -> str | None:
        """Upload video using resumable upload protocol."""
        caption = self._build_caption(config)

        async with aiohttp.ClientSession() as session:
            # Step 1: Initialize upload session
            async with session.post(
                f"{self.BASE_URL}/{self.instagram_account_id}/media",
                params={
                    "access_token": self.access_token,
                    "media_type": "REELS",
                    "upload_type": "resumable",
                }
            ) as resp:
                data = await resp.json()
                if resp.status != 200:
                    print(f"Failed to init upload: {data}")
                    return None
                upload_url = data.get("uri")
                container_id = data.get("id")

            if not upload_url or not container_id:
                print("No upload URL or container ID returned")
                return None

            # Step 2: Upload video file in chunks
            success = await self._upload_chunks(session, upload_url, video_path)
            if not success:
                return None

            # Step 3: Finish upload and set caption
            async with session.post(
                f"{self.BASE_URL}/{container_id}",
                params={"access_token": self.access_token},
                data={"caption": caption, "share_to_feed": "true"}
            ) as resp:
                data = await resp.json()
                if resp.status != 200:
                    print(f"Failed to finalize: {data}")
                    return None

            return container_id

    async def _upload_chunks(self, session: aiohttp.ClientSession, upload_url: str, video_path: Path, chunk_size: int = 4 * 1024 * 1024) -> bool:
        """Upload video file in chunks."""
        file_size = video_path.stat().st_size
        offset = 0

        with open(video_path, "rb") as f:
            while offset < file_size:
                chunk = f.read(chunk_size)
                if not chunk:
                    break

                headers = {
                    "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{file_size}",
                    "Content-Type": "video/mp4",
                }

                async with session.post(upload_url, data=chunk, headers=headers) as resp:
                    if resp.status not in (200, 201, 308):
                        data = await resp.json()
                        print(f"Chunk upload failed: {data}")
                        return False

                offset += len(chunk)

        return True

    async def _wait_for_processing(self, container_id: str, max_wait: int = 300) -> bool:
        """Poll for media processing completion."""
        async with aiohttp.ClientSession() as session:
            for _ in range(max_wait // 5):
                await asyncio.sleep(5)
                async with session.get(
                    f"{self.BASE_URL}/{container_id}",
                    params={"fields": "status_code", "access_token": self.access_token}
                ) as resp:
                    data = await resp.json()
                    status = data.get("status_code")
                    if status == "FINISHED":
                        return True
                    if status in ("ERROR", "EXPIRED"):
                        return False
        return False

    async def _publish_media(self, container_id: str) -> str | None:
        """Publish the processed media container."""
        async with aiohttp.ClientSession() as session, session.post(
            f"{self.BASE_URL}/{self.instagram_account_id}/media_publish",
            params={"access_token": self.access_token},
            data={"creation_id": container_id}
        ) as resp:
            data = await resp.json()
            if resp.status != 200:
                return None
            return data.get("id")

    def _build_caption(self, config: PostConfig) -> str:
        """Build caption from template and config."""
        if self.caption_template:
            return self.caption_template.format(
                title=config.title,
                streamer=config.metadata.get("streamer", ""),
                game=config.metadata.get("game", ""),
            )

        # Default: title + hashtags
        hashtags = " ".join(config.hashtags)
        parts = []
        if config.title:
            parts.append(config.title)
        if config.description:
            parts.append(config.description)
        parts.append(hashtags)
        return "\n\n".join(parts)[:2200]  # Instagram caption limit
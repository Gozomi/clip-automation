"""Core data models for Clip Automation."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4


class SourcePlatform(str, Enum):
    TWITCH = "twitch"
    YOUTUBE = "youtube"
    KICK = "kick"


class DestinationPlatform(str, Enum):
    TIKTOK = "tiktok"
    INSTAGRAM = "instagram"
    YOUTUBE_SHORTS = "youtube_shorts"


class JobStatus(str, Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    ANALYZING = "analyzing"
    CLIPS_DETECTED = "clips_detected"
    PROCESSING = "processing"
    PROCESSED = "processed"
    UPLOADING = "uploading"
    POSTED = "posted"
    FAILED = "failed"
    SKIPPED = "skipped"


class VideoQuality(str, Enum):
    SOURCE = "source"
    HD_1080P = "1080p"
    HD_720P = "720p"
    SD_480P = "480p"


@dataclass
class Streamer:
    """Streamer/channel information."""
    platform: SourcePlatform
    identifier: str  # login name, channel ID, etc.
    display_name: str
    avatar_url: str | None = None
    profile_url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def unique_key(self) -> str:
        return f"{self.platform.value}:{self.identifier}"


@dataclass
class SourceVideo:
    """A source video (VOD, stream, upload) to process."""
    id: str = field(default_factory=lambda: str(uuid4()))
    platform: SourcePlatform = SourcePlatform.TWITCH
    streamer: Streamer | None = None
    external_id: str = ""  # Platform-specific video ID
    title: str = ""
    description: str = ""
    url: str = ""
    thumbnail_url: str = ""
    duration_seconds: int = 0
    view_count: int = 0
    peak_viewers: int = 0
    average_viewers: int = 0
    game_category: str = ""
    tags: list[str] = field(default_factory=list)
    started_at: datetime | None = None
    published_at: datetime | None = None
    downloaded_path: Path | None = None
    download_quality: VideoQuality = VideoQuality.SOURCE
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self):
        if isinstance(self.started_at, str):
            self.started_at = datetime.fromisoformat(self.started_at)
        if isinstance(self.published_at, str):
            self.published_at = datetime.fromisoformat(self.published_at)
        if isinstance(self.created_at, str):
            self.created_at = datetime.fromisoformat(self.created_at)
        if isinstance(self.updated_at, str):
            self.updated_at = datetime.fromisoformat(self.updated_at)


@dataclass
class EngagementSegment:
    """A segment of video with high engagement."""
    start_seconds: float
    end_seconds: float
    score: float  # 0.0 - 1.0
    triggers: list[str] = field(default_factory=list)  # What triggered this segment
    peak_metric: str = ""  # e.g., "chat_rate", "viewer_count", "keyword"
    peak_value: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end_seconds - self.start_seconds


@dataclass
class ClipCandidate:
    """A candidate clip to be created from a source video."""
    id: str = field(default_factory=lambda: str(uuid4()))
    source_video_id: str = ""
    segment: EngagementSegment | None = None
    start_seconds: float = 0.0
    end_seconds: float = 0.0
    title: str = ""
    description: str = ""
    engagement_score: float = 0.0
    game_category: str = ""
    streamer_name: str = ""
    tags: list[str] = field(default_factory=list)
    status: JobStatus = JobStatus.PENDING
    processed_path: Path | None = None
    error_message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def duration(self) -> float:
        return self.end_seconds - self.start_seconds


@dataclass
class ProcessedClip:
    """A fully processed clip ready for posting."""
    id: str = field(default_factory=lambda: str(uuid4()))
    clip_candidate_id: str = ""
    file_path: Path = Path()
    file_size_bytes: int = 0
    duration_seconds: float = 0.0
    width: int = 1080
    height: int = 1920
    fps: int = 30
    codec: str = "libx264"
    has_captions: bool = False
    has_watermark: bool = False
    thumbnail_path: Path | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class PostResult:
    """Result of posting to a destination platform."""
    clip_id: str = ""
    platform: DestinationPlatform = DestinationPlatform.TIKTOK
    success: bool = False
    external_id: str | None = None  # Platform's post/video ID
    url: str | None = None
    error_message: str | None = None
    posted_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProcessingJob:
    """A complete processing job tracking all stages."""
    id: str = field(default_factory=lambda: str(uuid4()))
    source_video: SourceVideo | None = None
    clips: list[ClipCandidate] = field(default_factory=list)
    processed_clips: list[ProcessedClip] = field(default_factory=list)
    post_results: list[PostResult] = field(default_factory=list)
    status: JobStatus = JobStatus.PENDING
    current_stage: str = ""
    error_message: str | None = None
    retry_count: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

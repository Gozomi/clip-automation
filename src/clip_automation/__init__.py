"""Clip Automation - Automated clip creation and posting for streamers."""

__version__ = "0.1.0"

from clip_automation.config import Settings, get_settings
from clip_automation.destinations import DestinationManager
from clip_automation.models import (
    ClipCandidate,
    DestinationPlatform,
    EngagementSegment,
    JobStatus,
    PostResult,
    ProcessedClip,
    ProcessingJob,
    SourcePlatform,
    SourceVideo,
    Streamer,
)
from clip_automation.processing.transcription import transcribe_video
from clip_automation.processing.video import process_clip_candidate
from clip_automation.scheduler.orchestrator import ClipAutomationOrchestrator
from clip_automation.selection.engine import detect_clips
from clip_automation.sources import KickAdapter, SourceManager, TwitchAdapter, YouTubeAdapter
from clip_automation.storage.database import Database

__all__ = [
    "get_settings",
    "Settings",
    "SourcePlatform",
    "DestinationPlatform",
    "JobStatus",
    "Streamer",
    "SourceVideo",
    "ClipCandidate",
    "ProcessedClip",
    "EngagementSegment",
    "PostResult",
    "ProcessingJob",
    "SourceManager",
    "TwitchAdapter",
    "YouTubeAdapter",
    "KickAdapter",
    "detect_clips",
    "process_clip_candidate",
    "transcribe_video",
    "DestinationManager",
    "ClipAutomationOrchestrator",
    "Database",
]

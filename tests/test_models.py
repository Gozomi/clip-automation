"""Tests for data models."""

from pathlib import Path

import pytest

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


def test_streamer_creation():
    """Test Streamer model creation."""
    streamer = Streamer(
        platform=SourcePlatform.TWITCH,
        identifier="xqc",
        display_name="xQc",
        avatar_url="https://example.com/avatar.png",
        profile_url="https://twitch.tv/xqc",
        metadata={"twitch_id": "12345"},
    )

    assert streamer.platform == SourcePlatform.TWITCH
    assert streamer.identifier == "xqc"
    assert streamer.unique_key == "twitch:xqc"


def test_source_video_creation():
    """Test SourceVideo model creation."""
    streamer = Streamer(
        platform=SourcePlatform.YOUTUBE,
        identifier="UC123",
        display_name="Test Channel",
    )

    video = SourceVideo(
        platform=SourcePlatform.YOUTUBE,
        streamer=streamer,
        external_id="dQw4w9WgXcQ",
        title="Test Video",
        description="A test video",
        url="https://youtube.com/watch?v=dQw4w9WgXcQ",
        duration_seconds=300,
        view_count=100000,
        game_category="Gaming",
    )

    assert video.platform == SourcePlatform.YOUTUBE
    assert video.duration_seconds == 300
    assert video.streamer.display_name == "Test Channel"


def test_engagement_segment():
    """Test EngagementSegment model."""
    segment = EngagementSegment(
        start_seconds=100.0,
        end_seconds=130.0,
        score=0.85,
        triggers=["keyword:insane", "chat_peak"],
        peak_metric="chat_rate",
        peak_value=500.0,
    )

    assert segment.duration == 30.0
    assert segment.score == 0.85
    assert "keyword:insane" in segment.triggers


def test_clip_candidate():
    """Test ClipCandidate model."""
    candidate = ClipCandidate(
        source_video_id="video_123",
        start_seconds=100.0,
        end_seconds=130.0,
        title="Amazing Play!",
        description="Clip from streamer's amazing play",
        engagement_score=0.9,
        game_category="Valorant",
        streamer_name="TenZ",
        tags=["clutch", "ace"],
        status=JobStatus.PENDING,
    )

    assert candidate.duration == 30.0
    assert candidate.engagement_score == 0.9
    assert candidate.status == JobStatus.PENDING


def test_processed_clip():
    """Test ProcessedClip model."""
    clip = ProcessedClip(
        clip_candidate_id="candidate_123",
        file_path=Path("/tmp/clip.mp4"),
        file_size_bytes=50_000_000,
        duration_seconds=30.0,
        width=1080,
        height=1920,
        fps=30,
        codec="libx264",
        has_captions=True,
        has_watermark=True,
    )

    assert clip.width == 1080
    assert clip.height == 1920
    assert clip.has_captions is True


def test_post_result():
    """Test PostResult model."""
    result = PostResult(
        clip_id="clip_123",
        platform=DestinationPlatform.TIKTOK,
        success=True,
        external_id="tiktok_789",
        url="https://tiktok.com/@user/video/789",
    )

    assert result.success is True
    assert result.platform == DestinationPlatform.TIKTOK
    assert result.external_id == "tiktok_789"


def test_processing_job():
    """Test ProcessingJob model."""
    streamer = Streamer(
        platform=SourcePlatform.TWITCH,
        identifier="shroud",
        display_name="Shroud",
    )
    video = SourceVideo(
        platform=SourcePlatform.TWITCH,
        streamer=streamer,
        external_id="123456789",
        title="Shroud Valorant",
        duration_seconds=7200,
    )

    job = ProcessingJob(
        source_video=video,
        status=JobStatus.PROCESSING,
        current_stage="downloading",
        retry_count=0,
    )

    assert job.source_video.streamer.display_name == "Shroud"
    assert job.status == JobStatus.PROCESSING
    assert job.retry_count == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

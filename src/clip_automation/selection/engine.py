"""Clip selection engine - detects engaging moments in videos."""

import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from clip_automation.config import get_settings
from clip_automation.models import EngagementSegment, SourceVideo
from clip_automation.processing.transcription import transcribe_video, Transcript


@dataclass
class AnalysisResult:
    """Result of video analysis."""
    segments: list[EngagementSegment]
    metadata: dict[str, Any]
    transcript: str | None = None
    chat_data: list[dict] | None = None


class BaseAnalyzer(ABC):
    """Base class for engagement analyzers."""

    @abstractmethod
    async def analyze(self, video: SourceVideo, video_path: Path) -> AnalysisResult:
        """Analyze video and return engagement segments."""
        pass


class ChatPeakAnalyzer(BaseAnalyzer):
    """Analyzes chat message rate for peaks (Twitch)."""

    def __init__(self, window_seconds: int = 30, threshold_multiplier: float = 2.0):
        self.window_seconds = window_seconds
        self.threshold_multiplier = threshold_multiplier

    async def analyze(self, video: SourceVideo, video_path: Path) -> AnalysisResult:
        # For Twitch, we'd fetch chat logs/replay
        # This is a placeholder - real implementation would:
        # 1. Fetch chat replay from Twitch API
        # 2. Calculate message rate per time window
        # 3. Detect peaks above threshold

        # For now, return empty - would need Twitch chat API integration
        return AnalysisResult(
            segments=[],
            metadata={"analyzer": "chat_peaks", "note": "Requires Twitch chat replay API"},
        )


class ViewerSpikeAnalyzer(BaseAnalyzer):
    """Analyzes concurrent viewer count for spikes."""

    def __init__(self, window_seconds: int = 60, threshold_multiplier: float = 1.5):
        self.window_seconds = window_seconds
        self.threshold_multiplier = threshold_multiplier

    async def analyze(self, video: SourceVideo, video_path: Path) -> AnalysisResult:
        # Would need viewer count data over time
        # Twitch provides this in VOD metadata sometimes
        return AnalysisResult(
            segments=[],
            metadata={"analyzer": "viewer_spikes", "note": "Requires viewer timeline data"},
        )


class KeywordAnalyzer(BaseAnalyzer):
    """Analyzes transcript for trigger keywords using timestamped Whisper output."""

    def __init__(self, keywords: list[str], window_seconds: int = 15, model: str = "base", language: str = "en"):
        self.keywords = [k.lower() for k in keywords]
        self.window_seconds = window_seconds
        self.model = model
        self.language = language

    async def analyze(self, video: SourceVideo, video_path: Path) -> AnalysisResult:
        # Get timestamped transcript using faster-whisper
        transcript = await transcribe_video(video_path, model=self.model, language=self.language, use_faster=True)
        if not transcript or not transcript.segments:
            return AnalysisResult(
                segments=[],
                metadata={"analyzer": "keywords", "error": "No transcript available"},
            )

        segments = self._find_keyword_segments(transcript)
        return AnalysisResult(
            segments=segments,
            metadata={"analyzer": "keywords", "keywords_found": len(segments)},
            transcript=transcript.full_text,
        )

    def _find_keyword_segments(self, transcript: Transcript) -> list[EngagementSegment]:
        """Find segments around keyword mentions using timestamped transcript."""
        segments = []
        keyword_hits = []

        # Find all keyword occurrences with timestamps
        for seg in transcript.segments:
            text_lower = seg.text.lower()
            for kw in self.keywords:
                if kw in text_lower:
                    keyword_hits.append({
                        "keyword": kw,
                        "start": seg.start,
                        "end": seg.end,
                        "text": seg.text,
                        "confidence": seg.confidence,
                    })

        if not keyword_hits:
            return segments

        # Group nearby hits into segments (within window_seconds of each other)
        keyword_hits.sort(key=lambda h: h["start"])

        current_group = [keyword_hits[0]]
        for hit in keyword_hits[1:]:
            if hit["start"] - current_group[-1]["end"] <= self.window_seconds:
                current_group.append(hit)
            else:
                # Finalize current group
                segment = self._create_segment_from_group(current_group)
                if segment:
                    segments.append(segment)
                current_group = [hit]

        # Don't forget the last group
        segment = self._create_segment_from_group(current_group)
        if segment:
            segments.append(segment)

        return segments

    def _create_segment_from_group(self, hits: list[dict]) -> EngagementSegment | None:
        """Create an engagement segment from a group of keyword hits."""
        if not hits:
            return None

        start = hits[0]["start"]
        end = hits[-1]["end"]
        keywords_found = list(set(h["keyword"] for h in hits))
        avg_confidence = sum(h["confidence"] for h in hits) / len(hits)

        # Score based on number of unique keywords and confidence
        score = min(0.5 + (len(keywords_found) * 0.1) + (avg_confidence * 0.3), 1.0)

        return EngagementSegment(
            start_seconds=start,
            end_seconds=end,
            score=score,
            triggers=[f"keyword:{kw}" for kw in keywords_found],
            peak_metric="keyword_density",
            peak_value=len(keywords_found),
            metadata={"keyword_hits": len(hits), "avg_confidence": avg_confidence},
        )


class AudioEnergyAnalyzer(BaseAnalyzer):
    """Analyzes audio energy/loudness for exciting moments."""

    def __init__(self, window_seconds: float = 5.0, percentile: float = 90):
        self.window_seconds = window_seconds
        self.percentile = percentile

    async def analyze(self, video: SourceVideo, video_path: Path) -> AnalysisResult:
        """Use ffmpeg to analyze audio energy over time."""
        try:
            # Use ffmpeg to get volume levels over time
            cmd = [
                "ffmpeg", "-i", str(video_path), "-af",
                f"astats=metadata=1:reset={self.window_seconds},ametadata=print:key=lavfi.astats.Overall.RMS_level",
                "-f", "null", "-"
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

            # Parse output to find high-energy segments
            segments = self._parse_audio_stats(result.stderr, video.duration_seconds)
            return AnalysisResult(
                segments=segments,
                metadata={"analyzer": "audio_energy", "segments_found": len(segments)},
            )
        except Exception as e:
            return AnalysisResult(
                segments=[],
                metadata={"analyzer": "audio_energy", "error": str(e)},
            )

    def _parse_audio_stats(self, stderr: str, video_duration: int) -> list[EngagementSegment]:
        """Parse ffmpeg astats output for RMS levels."""
        segments = []
        # This is a simplified parser - real implementation would be more robust
        lines = stderr.split('\n')
        rms_values = []
        for line in lines:
            if "RMS_level" in line:
                try:
                    # Extract RMS value (negative dB, higher = louder)
                    parts = line.split("=")
                    if len(parts) > 1:
                        rms = float(parts[-1].strip())
                        rms_values.append(rms)
                except ValueError:
                    pass

        if not rms_values:
            return segments

        # Find segments above percentile
        import numpy as np
        threshold = np.percentile(rms_values, self.percentile)

        # Group consecutive high-energy windows
        in_segment = False
        start_idx = 0
        for i, rms in enumerate(rms_values):
            if rms >= threshold and not in_segment:
                in_segment = True
                start_idx = i
            elif rms < threshold and in_segment:
                in_segment = False
                start_time = start_idx * self.window_seconds
                end_time = i * self.window_seconds
                if end_time - start_time >= 10:  # Min 10 seconds
                    segments.append(EngagementSegment(
                        start_seconds=start_time,
                        end_seconds=end_time,
                        score=0.7,
                        triggers=["high_audio_energy"],
                        peak_metric="audio_rms",
                        peak_value=float(np.max(rms_values[start_idx:i])),
                    ))

        return segments


class CompositeAnalyzer:
    """Combines multiple analyzers for comprehensive engagement detection."""

    def __init__(self):
        self.settings = get_settings()
        self.analyzers: list[BaseAnalyzer] = []
        self._setup_analyzers()

    def _setup_analyzers(self):
        """Initialize analyzers based on config."""
        methods = self.settings.selection.methods

        if methods.get("keywords", False):
            self.analyzers.append(KeywordAnalyzer(
                keywords=self.settings.selection.trigger_keywords,
                window_seconds=15,
                model=self.settings.processing.captions.model,
                language=self.settings.processing.captions.language,
            ))

        if methods.get("chat_peaks", False):
            self.analyzers.append(ChatPeakAnalyzer())

        if methods.get("viewer_spikes", False):
            self.analyzers.append(ViewerSpikeAnalyzer())

        if methods.get("sentiment_shifts", False):
            # Would need sentiment analysis on transcript
            pass

        # Always include audio energy as fallback
        self.analyzers.append(AudioEnergyAnalyzer())

    async def analyze(self, video: SourceVideo, video_path: Path) -> list[EngagementSegment]:
        """Run all analyzers and combine results."""
        all_segments: list[EngagementSegment] = []

        for analyzer in self.analyzers:
            try:
                result = await analyzer.analyze(video, video_path)
                all_segments.extend(result.segments)
            except Exception as e:
                # Log error but continue with other analyzers
                print(f"Analyzer {analyzer.__class__.__name__} failed: {e}")

        # Merge overlapping segments and score them
        merged = self._merge_segments(all_segments)

        # Filter by minimum score
        min_score = self.settings.selection.min_engagement_score
        filtered = [s for s in merged if s.score >= min_score]

        # Sort by score descending
        filtered.sort(key=lambda s: s.score, reverse=True)

        # Limit clips per video
        max_clips = self.settings.selection.max_clips_per_video
        return filtered[:max_clips]

    def _merge_segments(self, segments: list[EngagementSegment]) -> list[EngagementSegment]:
        """Merge overlapping/adjacent segments and combine scores."""
        if not segments:
            return []

        # Sort by start time
        segments.sort(key=lambda s: s.start_seconds)

        merged = []
        current = segments[0]

        for next_seg in segments[1:]:
            # If overlapping or close (within 10 seconds), merge
            if next_seg.start_seconds <= current.end_seconds + 10:
                # Merge: extend end, combine triggers, average score
                current.end_seconds = max(current.end_seconds, next_seg.end_seconds)
                current.triggers = list(set(current.triggers + next_seg.triggers))
                current.score = max(current.score, next_seg.score)  # Take max score
                current.peak_value = max(current.peak_value, next_seg.peak_value)
            else:
                merged.append(current)
                current = next_seg

        merged.append(current)

        # Apply buffer
        buffer_pre = self.settings.selection.pre_buffer_seconds
        buffer_post = self.settings.selection.post_buffer_seconds
        min_dur = self.settings.selection.min_duration_seconds
        max_dur = self.settings.selection.max_duration_seconds

        final = []
        for seg in merged:
            seg.start_seconds = max(0, seg.start_seconds - buffer_pre)
            seg.end_seconds = min(seg.end_seconds + buffer_post, seg.end_seconds + buffer_post)

            # Enforce duration limits
            if seg.duration < min_dur:
                # Extend to minimum
                center = (seg.start_seconds + seg.end_seconds) / 2
                seg.start_seconds = max(0, center - min_dur / 2)
                seg.end_seconds = seg.start_seconds + min_dur
            elif seg.duration > max_dur:
                # Trim to maximum, centered on peak
                center = (seg.start_seconds + seg.end_seconds) / 2
                seg.start_seconds = max(0, center - max_dur / 2)
                seg.end_seconds = seg.start_seconds + max_dur

            final.append(seg)

        return final


async def detect_clips(video: SourceVideo, video_path: Path) -> list[EngagementSegment]:
    """Main entry point for clip detection."""
    analyzer = CompositeAnalyzer()
    return await analyzer.analyze(video, video_path)

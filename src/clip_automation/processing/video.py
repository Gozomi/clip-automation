"""Video processing with ffmpeg - cropping, captions, watermarks, formatting."""

import asyncio
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from clip_automation.config import get_settings
from clip_automation.models import ClipCandidate, ProcessedClip
from clip_automation.processing.transcription import TranscriptSegment


@dataclass
class VideoInfo:
    """Video metadata from ffprobe."""
    width: int
    height: int
    duration: float
    fps: float
    codec: str
    audio_codec: str | None
    has_audio: bool


class VideoProcessor:
    """Handles all video processing operations."""

    def __init__(self):
        self.settings = get_settings()
        self.output_config = self.settings.processing.output
        self.branding_config = self.settings.processing.branding
        self.captions_config = self.settings.processing.captions

    async def get_video_info(self, path: Path) -> VideoInfo:
        """Extract video metadata using ffprobe."""
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,codec_name",
            "-of", "json", str(path)
        ]
        result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)
        import json
        data = json.loads(result.stdout)
        stream = data["streams"][0]

        # Get duration
        cmd_dur = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
        result_dur = await asyncio.to_thread(subprocess.run, cmd_dur, capture_output=True, text=True)
        duration = float(result_dur.stdout.strip())

        # Get audio info
        cmd_audio = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "json", str(path)]
        result_audio = await asyncio.to_thread(subprocess.run, cmd_audio, capture_output=True, text=True)
        audio_data = json.loads(result_audio.stdout)
        audio_codec = audio_data["streams"][0]["codec_name"] if audio_data["streams"] else None

        # Parse fps
        fps_parts = stream["r_frame_rate"].split("/")
        fps = float(fps_parts[0]) / float(fps_parts[1]) if len(fps_parts) == 2 else 30.0

        return VideoInfo(
            width=stream["width"],
            height=stream["height"],
            duration=duration,
            fps=fps,
            codec=stream["codec_name"],
            audio_codec=audio_codec,
            has_audio=audio_codec is not None,
        )

    async def process_clip(
        self,
        candidate: ClipCandidate,
        source_path: Path,
        transcript_segments: list[TranscriptSegment] | None = None
    ) -> ProcessedClip:
        """Process a clip candidate into final vertical format.

        Args:
            candidate: Clip candidate with timing info
            source_path: Path to source video
            transcript_segments: Optional timestamped transcript for caption burning
        """
        output_dir = source_path.parent / "processed"
        output_dir.mkdir(parents=True, exist_ok=True)

        output_path = output_dir / f"{candidate.id}.mp4"
        thumbnail_path = output_dir / f"{candidate.id}_thumb.jpg"

        # Build filter graph
        filter_parts = []

        # 1. Crop to vertical 9:16 (smart crop - center on action)
        filter_parts.append(self._build_crop_filter(source_path))

        # 2. Scale to target resolution
        filter_parts.append(
            f"scale={self.output_config.width}:{self.output_config.height}:force_original_aspect_ratio=decrease,"
            f"pad={self.output_config.width}:{self.output_config.height}:(ow-iw)/2:(oh-ih)/2:color=black"
        )

        # 3. Add watermark if enabled
        has_watermark = False
        if self.branding_config.enabled and self.branding_config.watermark_path:
            watermark_path = Path(self.branding_config.watermark_path)
            if watermark_path.exists():
                filter_parts.append(self._build_watermark_filter(watermark_path))
                has_watermark = True

        # 4. Add streamer name overlay
        if self.branding_config.enabled and self.branding_config.show_streamer_name:
            filter_parts.append(self._build_streamer_name_filter(candidate.streamer_name))

        filter_complex = ",".join(filter_parts)

        # Build ffmpeg command
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(candidate.start_seconds),
            "-t", str(candidate.duration),
            "-i", str(source_path),
            "-vf", filter_complex,
            "-c:v", self.output_config.codec,
            "-preset", self.output_config.preset,
            "-crf", str(self.output_config.crf),
            "-r", str(self.output_config.fps),
            "-c:a", self.output_config.audio_codec,
            "-b:a", self.output_config.audio_bitrate,
            "-movflags", "+faststart",
            str(output_path),
        ]

        # Run ffmpeg
        await self._run_ffmpeg(cmd)

        # Generate thumbnail
        await self._generate_thumbnail(output_path, thumbnail_path, candidate.start_seconds + candidate.duration / 2)

        # Get file info
        stat = output_path.stat()
        video_info = await self.get_video_info(output_path)

        processed = ProcessedClip(
            clip_candidate_id=candidate.id,
            file_path=output_path,
            file_size_bytes=stat.st_size,
            duration_seconds=candidate.duration,
            width=video_info.width,
            height=video_info.height,
            fps=int(video_info.fps),
            codec=video_info.codec,
            has_captions=False,
            has_watermark=has_watermark,
            thumbnail_path=thumbnail_path if thumbnail_path.exists() else None,
        )

        # Burn captions if enabled and transcript provided
        if self.captions_config.enabled and transcript_segments:
            processed = await self.add_captions(processed, transcript_segments)

        return processed

    def _build_crop_filter(self, source_path: Path) -> str:
        """Build smart crop filter for vertical format."""
        # For now, use center crop. Smart crop would use face/action detection.
        return "crop=ih*9/16:ih:(iw-ih*9/16)/2:0"

    def _build_watermark_filter(self, watermark_path: Path) -> str:
        """Build watermark overlay filter."""
        pos = self.branding_config.watermark_position
        opacity = self.branding_config.watermark_opacity
        scale = self.branding_config.watermark_scale

        # Position mapping
        positions = {
            "top-left": "10:10",
            "top-right": "main_w-overlay_w-10:10",
            "bottom-left": "10:main_h-overlay_h-10",
            "bottom-right": "main_w-overlay_w-10:main_h-overlay_h-10",
            "center": "(main_w-overlay_w)/2:(main_h-overlay_h)/2",
        }
        pos_coords = positions.get(pos, positions["bottom-right"])

        return (
            f"movie={shlex.quote(str(watermark_path))} [wm];"
            f"[wm] format=argb,colorchannelmixer=aa={opacity},scale=iw*{scale}:ih*{scale} [wm_scaled];"
            f"[0:v][wm_scaled] overlay={pos_coords}"
        )

    def _build_streamer_name_filter(self, streamer_name: str) -> str:
        """Build streamer name text overlay filter."""
        pos = self.branding_config.streamer_name_position
        font_size = self.branding_config.streamer_name_font_size
        color = self.branding_config.streamer_name_color
        bg_color = self.branding_config.streamer_name_bg_color

        positions = {
            "top-left": "x=10:y=10",
            "top-center": "x=(w-text_w)/2:y=10",
            "top-right": "x=w-text_w-10:y=10",
            "bottom-left": "x=10:y=h-text_h-10",
            "bottom-center": "x=(w-text_w)/2:y=h-text_h-10",
            "bottom-right": "x=w-text_w-10:y=h-text_h-10",
        }
        pos_expr = positions.get(pos, positions["top-center"])

        # Escape text for drawtext
        escaped_name = streamer_name.replace(":", "\\:").replace("'", "\\'").replace("%", "\\%")

        return (
            f"drawtext=text='{escaped_name}':fontsize={font_size}:fontcolor={color}:"
            f"box=1:boxcolor={bg_color}:boxborderw=10:{pos_expr}"
        )

    async def _generate_thumbnail(self, video_path: Path, thumb_path: Path, timestamp: float):
        """Generate thumbnail at specific timestamp."""
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(timestamp),
            "-i", str(video_path),
            "-vframes", "1",
            "-vf", f"scale={self.output_config.width}:{self.output_config.height}:force_original_aspect_ratio=decrease,pad={self.output_config.width}:{self.output_config.height}:(ow-iw)/2:(oh-ih)/2:color=black",
            str(thumb_path),
        ]
        await self._run_ffmpeg(cmd)

    async def _run_ffmpeg(self, cmd: list[str]):
        """Run ffmpeg command asynchronously."""
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {stderr.decode()}")

    def _color_to_ass(self, color: str) -> str:
        """Convert color string to ASS format (&HAABBGGRR)."""
        # Named colors
        named_colors = {
            "white": "00FFFFFF",
            "black": "00000000",
            "red": "000000FF",
            "green": "0000FF00",
            "blue": "00FF0000",
            "yellow": "0000FFFF",
            "cyan": "00FFFF00",
            "magenta": "00FF00FF",
        }

        color_lower = color.lower().strip()
        if color_lower in named_colors:
            return f"&H{named_colors[color_lower]}"

        # Hex color (#RRGGBB or #RGB)
        if color_lower.startswith("#"):
            hex_color = color_lower[1:]
            if len(hex_color) == 3:
                hex_color = "".join(c * 2 for c in hex_color)
            if len(hex_color) == 6:
                # Convert RRGGBB to BBGGRR with alpha=00
                r = hex_color[0:2]
                g = hex_color[2:4]
                b = hex_color[4:6]
                return f"&H00{b}{g}{r}"

        # Default to white
        return "&H00FFFFFF"

    def _generate_ass_subtitles(self, segments: list[TranscriptSegment], video_width: int, video_height: int) -> Path:
        """Generate ASS subtitle file from transcript segments."""
        captions_config = self.captions_config

        # ASS header with style definition
        primary_color = self._color_to_ass(captions_config.font_color)
        outline_color = self._color_to_ass(captions_config.outline_color)

        style = (
            f"Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            f"BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            f"BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,Arial,{captions_config.font_size},"
            f"{primary_color},"
            f"{outline_color},"
            f"{outline_color},"
            f"&H80000000,0,0,0,0,100,100,0,0,1,{captions_config.outline_width},0,2,"
            f"10,10,{int(video_height * 0.15)},1\n"
        )

        # ASS events
        events = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"

        for seg in segments:
            # Escape text for ASS
            text = seg.text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")

            # Convert seconds to ASS time format (H:MM:SS.cc)
            start_time = self._seconds_to_ass_time(seg.start)
            end_time = self._seconds_to_ass_time(seg.end)

            events += f"Dialogue: 0,{start_time},{end_time},Default,,0,0,0,,{text}\n"

        ass_content = (
            f"[Script Info]\nTitle: Clip Captions\nScriptType: v4.00+\nPlayResX: {video_width}\n"
            f"PlayResY: {video_height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n"
            f"[V4+ Styles]\n{style}[Events]\n{events}"
        )

        # Write to temp file
        with tempfile.NamedTemporaryFile(mode="w", suffix=".ass", delete=False, encoding="utf-8") as f:
            f.write(ass_content)
            return Path(f.name)

    def _seconds_to_ass_time(self, seconds: float) -> str:
        """Convert seconds to ASS time format H:MM:SS.cc"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        centiseconds = int((seconds - int(seconds)) * 100)
        return f"{hours}:{minutes:02d}:{secs:02d}.{centiseconds:02d}"

    async def _burn_captions(self, input_path: Path, output_path: Path, ass_path: Path) -> None:
        """Burn ASS subtitles into video using ffmpeg."""
        cmd = [
            "ffmpeg", "-y",
            "-i", str(input_path),
            "-vf", f"ass={shlex.quote(str(ass_path))}",
            "-c:v", self.output_config.codec,
            "-preset", self.output_config.preset,
            "-crf", str(self.output_config.crf),
            "-c:a", "copy",
            str(output_path),
        ]
        await self._run_ffmpeg(cmd)

    async def add_captions(self, clip: ProcessedClip, transcript_segments: list[TranscriptSegment]) -> ProcessedClip:
        """Add burned-in captions from transcript segments using ASS subtitles."""
        if not transcript_segments or not self.captions_config.enabled:
            return clip

        # Generate ASS subtitle file
        ass_path = self._generate_ass_subtitles(transcript_segments, clip.width, clip.height)

        try:
            # Create output path for captioned version
            captioned_path = clip.file_path.parent / f"{clip.file_path.stem}_captioned.mp4"

            # Burn captions
            await self._burn_captions(clip.file_path, captioned_path, ass_path)

            # Update clip with captioned version
            stat = captioned_path.stat()
            video_info = await self.get_video_info(captioned_path)

            return ProcessedClip(
                clip_candidate_id=clip.clip_candidate_id,
                file_path=captioned_path,
                file_size_bytes=stat.st_size,
                duration_seconds=clip.duration_seconds,
                width=video_info.width,
                height=video_info.height,
                fps=int(video_info.fps),
                codec=video_info.codec,
                has_captions=True,
                has_watermark=clip.has_watermark,
                thumbnail_path=clip.thumbnail_path,
            )
        finally:
            # Clean up ASS file
            if ass_path.exists():
                ass_path.unlink()


async def process_clip_candidate(
    candidate: ClipCandidate,
    source_path: Path,
    transcript_segments: list[TranscriptSegment] | None = None
) -> ProcessedClip:
    """Main entry point for processing a clip.

    Args:
        candidate: Clip candidate with timing info
        source_path: Path to source video
        transcript_segments: Optional timestamped transcript for caption burning
    """
    processor = VideoProcessor()
    return await processor.process_clip(candidate, source_path, transcript_segments)

"""Audio transcription using Whisper."""

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TranscriptSegment:
    """A single transcript segment with timing."""
    start: float
    end: float
    text: str
    confidence: float = 1.0


@dataclass
class Transcript:
    """Full transcript with segments."""
    language: str
    segments: list[TranscriptSegment]
    full_text: str
    duration: float


class WhisperTranscriber:
    """Whisper-based transcription."""

    def __init__(self, model: str = "base", language: str = "en"):
        self.model = model
        self.language = language
        self._model = None

    def _load_model(self):
        """Lazy load Whisper model."""
        if self._model is None:
            import whisper
            self._model = whisper.load_model(self.model)

    async def transcribe(self, video_path: Path) -> Transcript:
        """Transcribe video audio to text with timestamps."""
        # Extract audio first
        audio_path = await self._extract_audio(video_path)

        try:
            # Run transcription in thread pool (Whisper is CPU-intensive)
            result = await asyncio.to_thread(self._transcribe_audio, audio_path)
            return result
        finally:
            # Clean up temp audio
            if audio_path.exists():
                audio_path.unlink()

    def _transcribe_audio(self, audio_path: Path) -> Transcript:
        """Run Whisper transcription (blocking)."""
        self._load_model()

        # Transcribe with word-level timestamps
        result = self._model.transcribe(
            str(audio_path),
            language=self.language if self.language != "auto" else None,
            word_timestamps=True,
            verbose=False,
        )

        segments = []
        for seg in result.get("segments", []):
            segments.append(TranscriptSegment(
                start=seg["start"],
                end=seg["end"],
                text=seg["text"].strip(),
                confidence=seg.get("avg_logprob", 0.0),
            ))

        return Transcript(
            language=result.get("language", self.language),
            segments=segments,
            full_text=result.get("text", "").strip(),
            duration=segments[-1].end if segments else 0.0,
        )

    async def _extract_audio(self, video_path: Path) -> Path:
        """Extract audio as 16kHz mono WAV for Whisper."""
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            audio_path = Path(f.name)

        cmd = [
            "ffmpeg", "-y",
            "-i", str(video_path),
            "-vn",  # No video
            "-acodec", "pcm_s16le",
            "-ar", "16000",  # 16kHz sample rate
            "-ac", "1",  # Mono
            str(audio_path),
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

        if proc.returncode != 0 or not audio_path.exists():
            raise RuntimeError("Failed to extract audio for transcription")

        return audio_path


class FasterWhisperTranscriber:
    """Faster-Whisper transcription (CTranslate2 backend, much faster)."""

    def __init__(self, model: str = "base", language: str = "en", device: str = "auto"):
        self.model_name = model
        self.language = language
        self.device = device
        self._model = None

    def _load_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            # Auto-detect device
            if self.device == "auto":
                import torch
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self._model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type="float16" if self.device == "cuda" else "int8",
            )

    async def transcribe(self, video_path: Path) -> Transcript:
        audio_path = await self._extract_audio(video_path)
        try:
            result = await asyncio.to_thread(self._transcribe_audio, audio_path)
            return result
        finally:
            if audio_path.exists():
                audio_path.unlink()

    def _transcribe_audio(self, audio_path: Path) -> Transcript:
        self._load_model()

        segments, info = self._model.transcribe(
            str(audio_path),
            language=self.language if self.language != "auto" else None,
            word_timestamps=True,
            vad_filter=True,  # Voice activity detection
        )

        transcript_segments = []
        for seg in segments:
            transcript_segments.append(TranscriptSegment(
                start=seg.start,
                end=seg.end,
                text=seg.text.strip(),
                confidence=seg.avg_logprob if hasattr(seg, 'avg_logprob') else 1.0,
            ))

        return Transcript(
            language=info.language,
            segments=transcript_segments,
            full_text=" ".join(s.text for s in transcript_segments),
            duration=transcript_segments[-1].end if transcript_segments else 0.0,
        )

    async def _extract_audio(self, video_path: Path) -> Path:
        """Extract audio for transcription."""
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            audio_path = Path(f.name)

        cmd = [
            "ffmpeg", "-y",
            "-i", str(video_path),
            "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
            str(audio_path),
        ]

        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError("Failed to extract audio")

        return audio_path


async def transcribe_video(video_path: Path, model: str = "base", language: str = "en", use_faster: bool = True) -> Transcript:
    """Main entry point for transcription."""
    if use_faster:
        transcriber = FasterWhisperTranscriber(model=model, language=language)
    else:
        transcriber = WhisperTranscriber(model=model, language=language)
    return await transcriber.transcribe(video_path)
